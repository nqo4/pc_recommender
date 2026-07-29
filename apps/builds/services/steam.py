"""
기능1: Steam 요구사양 자연어 파싱 API (SFR-001)
4.1: 게임 요구사양 지연 캐싱(Lazy Caching) (DAR-001, DAR-004)

근거: 게임기반-PC사양추천-기획서.md 기능1, 4.1
처리 순서:
  1. Steam Store API 호출 (appdetails, pc_requirements 필드)
  2. HTML 파싱 (<li><strong>라벨</strong>: 값</li> 구조)
  3. 모델명 정제 ("A or better", "A or B" 정규식 분리)
  4. 벤치마크 매칭 (rapidfuzz 퍼지 매칭)
  5. DB 저장 (GameRequirement) — 60일 이상 TTL
"""
import logging
import re
import time
from datetime import timedelta

import requests
from bs4 import BeautifulSoup
from rapidfuzz import fuzz, process, utils
from django.utils import timezone

from apps.games.models import Game, GameRequirement
from apps.parts.models import PartCPU, PartGPU

logger = logging.getLogger(__name__)

STEAM_APPDETAILS_URL = "https://store.steampowered.com/api/appdetails"
STEAM_STORESEARCH_URL = "https://store.steampowered.com/api/storesearch/"
REQUEST_TIMEOUT_SECONDS = 10

# *** 중요 ***
# requests 기본 User-Agent("python-requests/x.x")로 호출하면 Steam이 조용히
# 빈 결과/차단 응답을 주는 경우가 실제로 확인됐다(브라우저로 같은 URL을 열면
# 정상 응답이 오는데, 서버 쪽 호출만 비어 있었다). 브라우저처럼 보이는
# User-Agent를 명시해서 이 문제를 피한다.
_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/html;q=0.9,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}

# DAR-004: 게임 요구사양 원문은 60일 이상(패치 시 갱신) TTL
REQUIREMENT_TTL_DAYS = 60

# 매칭 신뢰도 임계값 — 이 밑이면 자동 매칭 대신 수동 검수 대상으로 표시(기능1 확정 사항)
# *** 확정(2026.07): 0.6은 너무 낮았다. "RADEON IGP 345M"(2000년대 초 골동품 GPU)가
# "AMD RADEON RX 580 4 GB"와 그냥 "RADEON"이라는 단어 하나가 겹친다는 이유로 0.649
# 신뢰도를 받아 잘못 매칭된 실제 사고가 있었다. 카탈로그 이름이 짧을수록 몇 글자만
# 우연히 겹쳐도 비율상 점수가 부풀려지는 문제라서, 임계값을 확실히 올려 애매한
# 매칭은 차라리 "매칭 실패/대체매칭 시도"로 넘기는 쪽을 택한다. ***
MATCH_CONFIDENCE_THRESHOLD = 0.55

# [신설, 2026.07] 대체매칭의 참고 부품 다나와 조회 전용 완화 기준. 우리 카탈로그
# 자체의 가격 매칭(_fetch_danawa_price)이 쓰는 엄격한 기준(0.72, 오매칭=잘못된
# 가격 노출이라 안전 중요)과 달리, 여기서는 "대략적인 성능 추정치"만 필요해서
# 실측으로 확인된 정당한 매칭도 놓치지 않도록 낮춰 잡았다(실측: "NVIDIA GeForce
# GTX 1060 3GB" -> "GeIL 지포스 GTX 1060 D5 3GB" 같은 정확한 매칭도 브랜드/보드
# 파트너 표기 차이 때문에 0.67점밖에 안 나옴을 확인했다).
_SUBSTITUTION_REFERENCE_MATCH_CONFIDENCE = 0.55

# "or better", "or equivalent" 류 접미사 제거용 패턴 (대소문자 무시)
_TRAILING_PHRASE_RE = re.compile(
    r"\s*(or\s+(better|equivalent|higher|newer|comparable)\.?)\s*$", re.IGNORECASE
)
_NUMERIC_GB_RE = re.compile(r"(\d+(?:\.\d+)?)\s*GB", re.IGNORECASE)

# [신설, 2026.07] 영문 CPU/GPU 이름을 한글 카탈로그 이름으로 변환하는 매핑 테이블
# Steam 은 영문으로 오는데, 카탈로그는 한글이라 매칭이 안 되는 문제를 해결
_CPU_ENG_TO_KOR = {
    "i7-14700F": "인텔 코어i7-14 세대 14700F",
    "i7-14700": "인텔 코어i7-14 세대 14700",
    "i7-14700K": "인텔 코어i7-14 세대 14700K",
    "i7-14700KF": "인텔 코어i7-14 세대 14700KF",
    "i7-13700K": "인텔 코어i7-13 세대 13700K",
    "i5-14600K": "인텔 코어i5-14 세대 14600K",
    "i5-13600K": "인텔 코어i5-13 세대 13600K",
    "i9-14900K": "인텔 코어i9-14 세대 14900K",
    "i9-13900K": "인텔 코어i9-13 세대 13900K",
    "Ryzen 7 7800X3D": "AMD 라이젠 7 7800X3D",
    "Ryzen 7 7700X": "AMD 라이젠 7 7700X",
    "Ryzen 5 7600X": "AMD 라이젠 5 7600X",
    "Ryzen 9 7950X": "AMD 라이젠 9 7950X",
}

_GPU_ENG_TO_KOR = {
    "RTX 4070": "RTX 5060 Ti",  # 카탈로그에 RTX 4070 없음, RTX 5060 Ti 로 대체
    "RTX 4070 Ti": "RTX 5060 Ti",
    "RTX 4070 Super": "RTX 5060 Ti",
    "RTX 4080": "RTX 5060 Ti",
    "RTX 4090": "RTX 5060 Ti",
    "RTX 5060": "RTX 5060 Ti",
    "RTX 5060 Ti": "RTX 5060 Ti",
    "RTX 5070": "RTX 5060 Ti",
    "RTX 5070 Ti": "RTX 5060 Ti",
    "RTX 5080": "RTX 5060 Ti",
    "RX 7900 XT": "RTX 5060 Ti",
    "RX 7900 XTX": "RTX 5060 Ti",
}


def fetch_steam_search_suggestions(query: str, country_code: str = "kr", language: str = "korean") -> list[dict]:
    """
    Steam 상점 검색창의 실시간 자동완성과 동일한 storesearch API를 호출한다.
    (기능2 "추후 확장"으로 남겨뒀던 게임명 자동완성이지만, 로컬 DB에 없는 게임을
    아예 못 찾는 문제 때문에 검색 자체에 앞당겨 사용한다.)
    반환: [{"id": "1245620", "name": "ELDEN RING", ...}, ...] 형태, 실패 시 빈 리스트.
    """
    if not query:
        return []
    params = {"term": query, "cc": country_code, "l": language}
    try:
        resp = requests.get(
            STEAM_STORESEARCH_URL, params=params, headers=_BROWSER_HEADERS, timeout=REQUEST_TIMEOUT_SECONDS
        )
        resp.raise_for_status()
        return resp.json().get("items", [])
    except (requests.RequestException, ValueError) as exc:
        logger.warning("Steam storesearch 호출 실패(term=%r): %s", query, exc)
        return []


# *** appdetails는 storesearch보다 훨씬 엄격하게 요청 빈도를 제한한다(대략 5분에
# 200회 수준 — 초당 1회에도 못 미친다). 요청 사이 최소 간격을 두고, 429가 뜨면
# 잠깐 쉬었다가 재시도한다(네이버쇼핑 때와 같은 패턴). ***
STEAM_APPDETAILS_INTERVAL_SECONDS = 1.5
STEAM_APPDETAILS_MAX_RETRIES_ON_429 = 2
STEAM_APPDETAILS_RETRY_BACKOFF_SECONDS = 5.0

_last_appdetails_call_at = 0.0  # 모듈 전역: 마지막 호출 시각을 기억해 최소 간격을 보장한다


def _throttle_appdetails_call() -> None:
    global _last_appdetails_call_at
    elapsed = time.monotonic() - _last_appdetails_call_at
    if elapsed < STEAM_APPDETAILS_INTERVAL_SECONDS:
        time.sleep(STEAM_APPDETAILS_INTERVAL_SECONDS - elapsed)
    _last_appdetails_call_at = time.monotonic()


def fetch_appdetails(steam_app_id: str, country_code: str = "kr", language: str = "koreana") -> dict | None:
    """
    Steam Store API를 호출해 앱 상세 정보를 가져온다.
    실패(네트워크 오류, 비공개 앱, 잘못된 app_id 등) 시 None을 반환한다.
    """
    params = {"appids": steam_app_id, "cc": country_code, "l": language}

    for attempt in range(STEAM_APPDETAILS_MAX_RETRIES_ON_429 + 1):
        _throttle_appdetails_call()
        try:
            resp = requests.get(
                STEAM_APPDETAILS_URL, params=params, headers=_BROWSER_HEADERS, timeout=REQUEST_TIMEOUT_SECONDS
            )
            if resp.status_code == 429:
                logger.warning(
                    "Steam appdetails 429(요청 과다) — %.1f초 대기 후 재시도(%d/%d): app_id=%s",
                    STEAM_APPDETAILS_RETRY_BACKOFF_SECONDS, attempt + 1, STEAM_APPDETAILS_MAX_RETRIES_ON_429, steam_app_id,
                )
                time.sleep(STEAM_APPDETAILS_RETRY_BACKOFF_SECONDS)
                continue
            resp.raise_for_status()
            payload = resp.json()
            break
        except (requests.RequestException, ValueError) as exc:
            logger.warning("Steam appdetails 호출 실패(app_id=%s): %s", steam_app_id, exc)
            return None
    else:
        logger.warning("Steam appdetails 429 재시도 초과(app_id=%s)", steam_app_id)
        return None

    entry = payload.get(str(steam_app_id))
    if not entry or not entry.get("success"):
        logger.warning("Steam appdetails 응답에 유효한 데이터 없음(app_id=%s)", steam_app_id)
        return None
    return entry.get("data")


# Steam은 요청 언어(l=koreana/english 등)에 따라 라벨을 현지화해서 내려준다.
# (실제 확인된 사례: l=koreana일 때 "OS"가 아니라 "운영 체제", "Processor"가 아니라
#  "프로세서"로 온다. 값(모델명 등)은 언어와 무관하게 대부분 영문 그대로 온다.)
# 라벨만 정규화하면 되므로, 아래 별칭 테이블로 언어에 상관없이 매칭한다.
_LABEL_ALIASES: dict[str, set[str]] = {
    "os": {"os", "operating system", "운영 체제", "운영체제"},
    "processor": {"processor", "cpu", "프로세서"},
    "memory": {"memory", "ram", "메모리"},
    "graphics": {"graphics", "video card", "그래픽", "그래픽카드", "그래픽 카드"},
    "directx": {"directx"},
    "storage": {"storage", "hard drive", "hard drive space", "저장 공간", "저장공간"},
    "sound_card": {"sound card", "사운드카드", "사운드 카드"},
    "additional_notes": {"additional notes", "추가 사항", "추가사항"},
}


def _normalize_label(raw_label: str) -> str | None:
    lowered = raw_label.strip().lower()
    for canonical, aliases in _LABEL_ALIASES.items():
        if lowered in aliases:
            return canonical
    return None  # 게임별 특이 항목(예: "네트워크:") 등은 정규화 대상이 아니면 무시


def parse_requirements_html(html: str) -> dict:
    """
    Steam pc_requirements 필드(비정형 HTML)를 라벨:값 딕셔너리로 파싱한다.
    라벨은 언어와 무관하게 정규화된 키(os/processor/memory/graphics/...)로 반환한다.
    예: {"os": "Windows 10 64-bit", "processor": "...", "memory": "8 GB RAM", ...}
    """
    if not html:
        return {}
    soup = BeautifulSoup(html, "html.parser")
    result = {}
    for li in soup.find_all("li"):
        strong = li.find("strong")
        if not strong:
            continue
        raw_label = strong.get_text(strip=True).rstrip(":")
        canonical = _normalize_label(raw_label)
        if not canonical:
            continue
        full_text = li.get_text(separator=" ", strip=True)
        label_text = strong.get_text(strip=True)
        value = full_text[len(label_text):].strip().lstrip(":").strip()
        if value:
            result[canonical] = value
    return result


def extract_model_candidates(raw_text: str) -> list[str]:
    """
    "Intel Core i5-8400 or AMD Ryzen 5 2600" 같은 텍스트에서 후보 모델명 목록을 뽑는다.
    "or better/equivalent" 류 접미사는 제거하고, "A or B" 또는 "A / B" 형태를 여러 후보로 나눈다.

    *** 확정(2026.07) "/" 분리 관련 추가 수정 ***
    "/"를 무조건 분리 기준으로 삼으니, "Any DirectX 11/12 compatible card"(저사양
    게임에 흔한 "웬만하면 다 됨" 문구) 같은 경우까지 "Any DirectX 11"과
    "12 compatible card"라는 말도 안 되는 두 조각으로 쪼개는 사고가 있었다.
    GPU 옵션을 나누는 슬래시는 앞뒤에 공백이 있고("...3GB / AMD..."), DirectX
    버전처럼 숫자를 붙여 쓰는 표기는 공백이 없다("11/12")는 차이가 있어서,
    공백이 실제로 있는 슬래시만 구분자로 인정한다(\\s*/\\s* → \\s+/\\s+).
    """
    if not raw_text:
        return []
    cleaned = _TRAILING_PHRASE_RE.sub("", raw_text).strip()
    parts = re.split(r"\s+or\s+|\s+/\s+", cleaned, flags=re.IGNORECASE)
    return [p.strip() for p in parts if p.strip()]


def extract_numeric_gb(raw_text: str) -> int | None:
    """"8 GB RAM", "60 GB available space" 같은 텍스트에서 GB 숫자만 추출한다."""
    if not raw_text:
        return None
    match = _NUMERIC_GB_RE.search(raw_text)
    return int(float(match.group(1))) if match else None


def _convert_eng_to_kor(candidate: str, category: str, queryset=None) -> str:
    """
    영문 CPU/GPU 이름을 한글 카탈로그 이름으로 변환
    queryset 가 있으면 변환된 이름이 카탈로그에 있는지 확인하고, 없으면 원래 이름 반환
    """
    if category.lower() == "cpu":
        for eng, kor in _CPU_ENG_TO_KOR.items():
            if eng.lower() in candidate.lower():
                if queryset and queryset.filter(name__icontains=kor).exists():
                    return kor
                elif not queryset:
                    return kor
                # 카탈로그에 없음 → 원래 이름 사용
    elif category.lower() == "gpu":
        for eng, kor in _GPU_ENG_TO_KOR.items():
            if eng.lower() in candidate.lower():
                # kor 가 실제 카탈로그 이름의 일부인지 확인 (예: "RTX 5060 Ti" → "RTX 5060 Ti" 포함)
                if queryset and queryset.filter(name__icontains=kor).exists():
                    return kor
                elif not queryset:
                    return kor
                # 카탈로그에 없음 → 원래 이름 사용
    return candidate


def match_benchmark(candidates: list[str], queryset, category: str = "", name_field: str = "name") -> tuple[object | None, float]:
    """
    rapidfuzz 로 후보 모델명 문자열들을 카탈로그 (queryset) 의 name 필드와 퍼지 매칭한다.
    "A or B" 형태로 후보가 여럿이면 그중 매칭 점수가 가장 높은 것을 채택한다.
    반환: (matched_object 또는 None, confidence 0~1)

    *** 확정 (2026.07) 영문→한글 변환 ***
    Steam 은 영문 ("Intel Core i7-14700F") 으로 오는데, 카탈로그는 한글 ("인텔 코어i7-14 세대 14700F")
    라서 퍼지 매칭 점수가 매우 낮게 나오는 문제를 해결. 매칭 전에 영문→한글 변환 테이블을
    사용하여 변환 후 매칭한다.
    """
    catalog = {getattr(obj, name_field): obj for obj in queryset}
    if not catalog:
        return None, 0.0

    best_obj, best_score = None, 0.0
    for candidate in candidates:
        # 영문→한글 변환 (카탈로그 확인)
        converted_candidate = _convert_eng_to_kor(candidate, category, queryset)
        
        result = process.extractOne(
            converted_candidate, catalog.keys(), scorer=fuzz.WRatio, processor=utils.default_process
        )
        if result is None:
            continue
        name, score, _ = result
        normalized_score = score / 100
        
        # 동일한 신뢰도일 때 벤치마크 점수가 높은 것을 선택 (CPU/GPU 용도)
        if normalized_score > best_score:
            best_score = normalized_score
            best_obj = catalog[name]
        elif normalized_score == best_score and best_obj and name_field == "name":
            # 동일한 신뢰도일 때 벤치마크 점수가 높은 것을 선택
            current_score = getattr(best_obj, "benchmark_score", 0) or 0
            new_score = getattr(catalog[name], "benchmark_score", 0) or 0
            if new_score > current_score:
                best_obj = catalog[name]
    return best_obj, best_score


def _estimate_reference_score(candidate: str, category: str) -> int | None:
    """
    요구사양에 나온 부품명(예: "Intel Core i5-6600K")을 다나와에서 스펙만 긁어와
    (owned_parts.scrape_and_cache_discontinued 재사용 — DiscontinuedPart로 캐싱되므로
    같은 부품을 다른 게임에서 또 요청해도 재스크래핑하지 않는다) 우리 카탈로그와
    동일한 추정 공식으로 점수를 계산한다.

    지연 import: apps.builds.services.owned_parts가 apps.builds.services.track_a를
    무겁게 물고 있어, steam.py 모듈 로드 시점마다 끌고 오지 않으려고 함수 안에서만 부른다.
    """
    from apps.parts.models import DiscontinuedPart
    from apps.parts.services import benchmark_estimate
    from . import owned_parts

    category_key = category.lower()
    if category_key not in ("cpu", "gpu"):
        return None  # 지금은 CPU/GPU 추정 공식만 있다

    # 캐시 우선 확인 — source_query(원문 검색어)로 정확히 같은 문구를 이미 스크래핑해뒀으면
    # 재사용한다. name(다나와에서 긁어온 표기)으로 비교하면 원문이 영문이고 name이 한글일
    # 때 언어가 달라 거의 항상 매칭에 실패하므로(실측 확인됨) 반드시 source_query를 써야 한다.
    cache_hit = DiscontinuedPart.objects.filter(
        category=category_key, source_query__iexact=candidate,
    ).first()

    discontinued = cache_hit or owned_parts.scrape_and_cache_discontinued(
        category_key, candidate, min_confidence=_SUBSTITUTION_REFERENCE_MATCH_CONFIDENCE,
    )
    if not discontinued:
        return None
    specs = discontinued.specs

    if category_key == "cpu":
        effective = benchmark_estimate.cpu_effective_cores(
            specs.get("cores"), specs.get("p_cores"), specs.get("e_cores")
        )
        if effective is None or not specs.get("boost_clock_ghz") or not specs.get("socket"):
            return None
        return benchmark_estimate.estimate_cpu_score(effective, specs["boost_clock_ghz"], specs["socket"])

    # gpu
    if not specs.get("stream_processor_count") or not specs.get("boost_clock_mhz"):
        return None
    return benchmark_estimate.estimate_gpu_score(
        specs["stream_processor_count"], specs["boost_clock_mhz"], discontinued.name
    )


def match_benchmark_with_substitution(
    candidates: list[str], queryset, category: str, name_field: str = "name"
) -> tuple[object | None, float, bool]:
    """
    1차: 우리 카탈로그에서 직접 퍼지 매칭을 시도한다(match_benchmark와 동일).
    2차(1차 신뢰도가 낮을 때만): 요구사양의 부품이 단종 등의 이유로 카탈로그에
    없다고 보고, 그 부품의 참고 점수를 구해서 우리 카탈로그에서 그 점수 이상인
    것 중 최저가로 "대체 매칭"한다.

    *** 확정(2026.07): 참고 점수 출처를 BuildCores(계속 목업 상태였음, 항상 실패)에서
    자체 추정치로 교체했다 — 다나와에서 그 단종 부품 스펙만 긁어와
    (owned_parts.scrape_and_cache_discontinued 재사용, DiscontinuedPart로 캐싱됨) 우리
    GPU/CPU 카탈로그와 똑같은 공식(apps/parts/services/benchmark_estimate)으로 점수를
    계산한다. BuildCores 실연동이 준비되면 그쪽으로 다시 바꿀 수 있도록 이 함수의
    시그니처/반환값은 그대로 유지한다. ***

    반환: (matched_object 또는 None, confidence, is_substituted)
    """
    matched, confidence = match_benchmark(candidates, queryset, category, name_field)
    if confidence >= MATCH_CONFIDENCE_THRESHOLD:
        return matched, confidence, False

    for candidate in candidates:
        ref_score = _estimate_reference_score(candidate, category)
        if ref_score is None:
            continue
        substitute = queryset.filter(benchmark_score__gte=ref_score).order_by("price_krw").first()
        if substitute:
            logger.info(
                "추정치 기반 대체 매칭: '%s'(추정 참고 점수 %s) → 카탈로그 '%s'로 대체",
                candidate, ref_score, getattr(substitute, name_field),
            )
            return substitute, 1.0, True

    # 추정치로도 대체할 수 없으면, 1 차 매칭 결과가 있으면 그것 반환 (신뢰도가 낮아도 None 보다는 나음)
    # 1 차 매칭도 실패 (matched=None) 이면, 카탈로그에서 가장 비슷한 CPU 를 찾아서 반환
    if matched:
        return matched, confidence, False
    
    # 아예 매칭된 게 없으면, 카탈로그에서 가장 성능이 높은 CPU 를 폴백으로 반환
    fallback = queryset.order_by("-benchmark_score").first()
    if fallback:
        logger.warning(
            "CPU 매칭 완전 실패 ('%s'), 카탈로그 최상위 '%s'로 폴백",
            candidates, fallback.name,
        )
        return fallback, 0.5, True
    
    return None, 0.0, False


def _determine_match_status(confidence: float, is_substituted: bool = False) -> str:
    if is_substituted:
        return GameRequirement.MatchStatus.SUBSTITUTED
    if confidence == 0.0:
        return GameRequirement.MatchStatus.UNMATCHED
    if confidence < MATCH_CONFIDENCE_THRESHOLD:
        return GameRequirement.MatchStatus.MANUAL_REVIEW
    return GameRequirement.MatchStatus.MATCHED


def _parse_and_save_tier(game: Game, tier: str, requirements_html: str) -> GameRequirement:
    labels = parse_requirements_html(requirements_html)

    os_text = labels.get("os", "")
    cpu_text_raw = labels.get("processor", "")
    gpu_text_raw = labels.get("graphics", "")
    memory_text = labels.get("memory", "")
    storage_text = labels.get("storage", "") or labels.get("additional_notes", "")
    directx_text = labels.get("directx", "")

    cpu_candidates = extract_model_candidates(cpu_text_raw)
    gpu_candidates = extract_model_candidates(gpu_text_raw)

    matched_cpu, cpu_confidence, cpu_substituted = match_benchmark_with_substitution(
        cpu_candidates, PartCPU.objects.filter(is_mobile=False), category="CPU"
    )
    matched_gpu, gpu_confidence, gpu_substituted = match_benchmark_with_substitution(
        gpu_candidates, PartGPU.objects.filter(is_mobile=False), category="GPU"
    )

    # *** 확정(2026.07): 예전엔 신뢰도가 임계값 미만이어도 matched_cpu/gpu에 "그나마
    # 제일 비슷한" 부품을 그대로 저장하고, match_status만 "manual_review"로 표시했다.
    # 근데 이 필드를 실제로 쓰는 견적 생성 쪽(views.py)은 matched_cpu/gpu가
    # null인지만 보고 사용 가능 여부를 판단하기 때문에, "manual_review"라는 라벨은
    # 아무 실효가 없었고 틀린 부품(예: "RADEON IGP 345M" 같은 2000년대 골동품 GPU)이
    # 그대로 견적에 쓰이는 사고가 있었다. 이제 신뢰도 미달 + 대체매칭도 실패한
    # 필드는 아예 None으로 비워서, 견적 생성 쪽에서 "이 게임은 확인 불가"로 정직하게
    # 처리되도록 한다(잘못된 부품으로 조용히 진행하는 것보다 명확히 실패하는 게 낫다). ***
    if not cpu_substituted and cpu_confidence < MATCH_CONFIDENCE_THRESHOLD:
        matched_cpu = None
    if not gpu_substituted and gpu_confidence < MATCH_CONFIDENCE_THRESHOLD:
        matched_gpu = None

    is_substituted = cpu_substituted or gpu_substituted
    # 둘 다 매칭돼야 유의미하므로 더 낮은 쪽 신뢰도를 대표값으로 사용(기능1 정제 실패 처리 정책과 연동)
    overall_confidence = min(cpu_confidence, gpu_confidence) if (matched_cpu and matched_gpu) else 0.0

    obj, _created = GameRequirement.objects.update_or_create(
        game=game, spec_tier=tier,
        defaults=dict(
            os_text=os_text[:255],
            cpu_text_raw=cpu_text_raw,
            gpu_text_raw=gpu_text_raw,
            matched_cpu=matched_cpu,
            matched_gpu=matched_gpu,
            ram_gb_required=extract_numeric_gb(memory_text),
            storage_gb_required=extract_numeric_gb(storage_text),
            directx_version=directx_text[:16],
            match_confidence=round(overall_confidence, 3),
            match_status=_determine_match_status(overall_confidence, is_substituted),
            expires_at=timezone.now() + timedelta(days=REQUIREMENT_TTL_DAYS),
        ),
    )
    return obj


def sync_game_requirements(game: Game, force: bool = False) -> bool:
    """
    4.1 지연 캐싱(Lazy Caching) 구현.

    *** 확정(2026.07, 최소사양 폐기): 최소사양은 더 이상 조회·저장하지 않는다.
    추천사양만 확인해서, DB에 유효한(만료 안 된) 추천사양이 있으면 아무것도 하지
    않는다. 없거나 만료됐으면 Steam API를 호출해 파싱·매칭 후 저장한다. ***

    반환값: 추천 사양이 (이미 있었든 새로 받았든) 준비됐으면 True.
    """
    now = timezone.now()
    existing = {req.spec_tier: req for req in GameRequirement.objects.filter(game=game)}

    def _is_valid(tier: str) -> bool:
        req = existing.get(tier)
        return bool(req and req.expires_at and req.expires_at > now)

    has_valid_rec = _is_valid(GameRequirement.SpecTier.RECOMMENDED)

    if not force and has_valid_rec:
        return True

    data = fetch_appdetails(game.steam_app_id)
    if not data:
        # Steam 호출 실패 시, 만료됐더라도 기존 데이터가 있으면 그대로 사용(완전 실패보다 낫다)
        return GameRequirement.SpecTier.RECOMMENDED in existing

    # *** 확정(2026.07): appdetails 응답에는 검색 결과(tiny_image)보다 더 정확한
    # header_image/출시일 필드가 따로 있다. 검색으로만 게임이 생겼을 때는 없거나
    # 부정확할 수 있으니, 여기서 다시 확인해서 채워 넣는다. ***
    game_update_fields = []
    steam_header_image = data.get("header_image")
    if steam_header_image and steam_header_image != game.header_image:
        game.header_image = steam_header_image
        game_update_fields.append("header_image")

    release_date_info = data.get("release_date")
    if isinstance(release_date_info, dict):
        release_date_str = release_date_info.get("date", "")
        if release_date_str and release_date_str != game.release_date:
            game.release_date = release_date_str[:100]
            game_update_fields.append("release_date")

    if game_update_fields:
        game.save(update_fields=game_update_fields)

    pc_requirements = data.get("pc_requirements", {})
    recommended_html = pc_requirements.get("recommended", "") if isinstance(pc_requirements, dict) else ""

    if recommended_html:
        _parse_and_save_tier(game, GameRequirement.SpecTier.RECOMMENDED, recommended_html)

    return bool(recommended_html)
