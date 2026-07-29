"""
외부 API 연동 어댑터 (가격 소스 체인, Gemini)
근거: API명세서.md, 3장/3.1(Gemini 호출 설계), 기능4

*** 확정(2026.07, 다나와 단일소스 전환): 가격 소스는 다나와 스크래핑 단일 소스다.
    네이버쇼핑은 폴백에서 제외했다(PRICE_SOURCE_PRIORITY=["danawa"]). 다나와 단독으로는
    매칭 실패율이 꽤 높다는 게 실제로 확인됐으므로(예: RAM 22개 중 네이버 보완 없이는
    훨씬 적게 성공), 실패율이 계속 높게 나오면 컴퓨존 스크래퍼를 대체/보완 소스로
    추가하는 게 다음 순서다(기획서 9장 리스크). 네이버쇼핑 관련 함수(_fetch_naver_shopping,
    _search_naver_shopping 등)는 코드는 남겨두되 가격 조회 체인(_PRICE_FETCHERS)에서는
    제외해 더 이상 호출되지 않는다. ***
*** 쿠팡파트너스·11번가·G마켓은 입점 판매자 전용 API라 일반 조회 용도로 쓸 수 없어 제외했다. ***
*** BuildCores도 공식 API가 없어 OpenDB(GitHub) 미러링 방식으로만 접근 가능하다(services/buildcores.py). ***

*** 주의: 다나와 스크래핑은 이 개발 환경에 인터넷이 없어 여전히 스텁(mock)이다.        ***
*** Gemini는 이번에 실제 호출 코드로 교체했다(services/gemini_client.py 통해서),      ***
*** 다만 이 개발 환경에는 GEMINI_API_KEY가 없어 실제 응답을 직접 확인하지는 못했다.   ***
*** get_client()가 None이면(키 없음/패키지 미설치/연결 실패) 전부 기존 폴백으로 동작한다. ***

*** 기능1(Steam 요구사양 파싱)과 네이버쇼핑 가격 조회는 실제로 구현되어 있다 ***
"""
import html
import json
import logging
import re
import time

import requests
from bs4 import BeautifulSoup
from rapidfuzz import fuzz
from django.conf import settings

from . import gemini_client

logger = logging.getLogger(__name__)
REQUEST_TIMEOUT_SECONDS = 10

# Steam 때와 같은 이유로, 기본 User-Agent("python-requests/x.x")가 차단될 수 있어
# 브라우저처럼 보이는 헤더를 명시한다(다나와 스크래핑에 사용).
_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}


# ---------------------------------------------------------------------------
# 기능4: 가격 조회 체인 (SFR-004, 6차 개정)
# 다나와(스크래핑) 단일 소스로 확정 — 네이버쇼핑 폴백 제거(2026.07)
# ---------------------------------------------------------------------------
def fetch_price_with_fallback(part_name: str) -> tuple[int | None, str | None]:
    """
    가격 소스 우선순위 체인을 순회하며 첫 성공 결과를 반환한다.
    반환값: (price_krw, price_source) — 전부 실패하면 (None, None)

    *** 확정(2026.07): 색상("Black"/"White"), RGB, 모듈러 방식("Fully Modular"),
    80+ 인증등급("80+ Gold Certified") 같은 세부 표기가 붙어있으면 정확히 그
    조합으로 파는 국내 판매처가 없어서 매칭 실패율이 높았다(RAM/PSU에서 특히
    심함). 1차 시도가 전부 실패하면, 이런 부가 설명을 떼어낸 더 단순한
    이름으로 한 번 더 전체 체인을 시도한다(사람이 검색할 때 하는 것처럼). ***
    """
    for source in settings.PRICE_SOURCE_PRIORITY:
        fetcher = _PRICE_FETCHERS.get(source)
        if not fetcher:
            continue
        price = fetcher(part_name)
        if price is not None:
            return price, source

    simplified = _simplify_part_name(part_name)
    if simplified and simplified != part_name:
        logger.info("전체 이름으로 못 찾아 단순화해서 재시도: %r -> %r", part_name, simplified)
        for source in settings.PRICE_SOURCE_PRIORITY:
            fetcher = _PRICE_FETCHERS.get(source)
            if not fetcher:
                continue
            price = fetcher(simplified)
            if price is not None:
                return price, source

    return None, None


# 부가 설명(색상/RGB/모듈러 방식/인증등급) 제거용 패턴. 괄호 안 표기("(1x16GB)" 등)와
# 함께 제거해서 "브랜드 + 핵심 모델명/용량/속도"만 남긴 단순화된 검색어를 만든다.
_PART_NAME_PAREN_RE = re.compile(r"\([^)]*\)")
_PART_NAME_NOISE_RE = re.compile(
    r"\b(Black|White|Gray|Grey|Silver|Gold|Pink|Brown|Blue|Red|RGB|"
    r"Fully\s+Modular|Non-Modular|Semi-Modular|Certified|"
    r"80\+\s*(Gold|Bronze|Platinum|Titanium|White)?)\b",
    re.IGNORECASE,
)


def _simplify_part_name(name: str) -> str:
    simplified = _PART_NAME_PAREN_RE.sub("", name)
    simplified = _PART_NAME_NOISE_RE.sub("", simplified)
    simplified = re.sub(r"\s+", " ", simplified).strip()
    return simplified


# --- 네이버쇼핑 검색 API 실제 구현 ---------------------------------------------
NAVER_SHOPPING_SEARCH_URL = "https://openapi.naver.com/v1/search/shop.json"

# 검색 결과 제목과 우리 부품명의 유사도가 이 값 미만이면 "매칭 안 됨"으로 처리한다.
# (여기서 타협하면 "비슷한 이름끼리 같은 가격이 들어가는" 문제가 다시 생긴다.)
# *** 확정(2026.07): 0.55는 너무 낮았다 — GPU를 검색했는데 브라켓/쿨링팬/케이블
# 같은 액세서리가 제목 유사도만으로 통과해서, GPU인데 1~2만원대 가격이 들어가는
# 사고가 실제로 있었다. 임계값을 올려서 이런 "이름은 비슷한데 전혀 다른 상품"이
# 통과하기 더 어렵게 만든다. ***
NAVER_MATCH_CONFIDENCE_THRESHOLD = 0.72

_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _clean_naver_title(raw_title: str) -> str:
    """네이버 응답의 title에는 <b>매칭어</b> 같은 하이라이트 태그가 섞여 있어 제거한다."""
    return html.unescape(_HTML_TAG_RE.sub("", raw_title)).strip()


def _build_query_variants(part_name: str) -> list[str]:
    """
    긴 부품명을 그대로 검색하면 결과가 0건인 경우가 많아서(증상 2번),
    점점 짧아지는 검색어 후보를 순서대로 만든다.
    예: "GIGABYTE B650M AORUS ELITE WIFI (M-ATX/AM5)"
        → ["GIGABYTE B650M AORUS ELITE WIFI (M-ATX/AM5)",
           "GIGABYTE B650M AORUS ELITE WIFI",
           "GIGABYTE B650M AORUS ELITE"]
    """
    original = part_name.strip()
    variants = [original]

    no_paren = re.sub(r"\s*[\(（][^)\)）]*[\)）]", "", original).strip()
    if no_paren and no_paren not in variants:
        variants.append(no_paren)

    tokens = no_paren.split()
    for n in (5, 3):
        if len(tokens) > n:
            candidate = " ".join(tokens[:n])
            if candidate not in variants:
                variants.append(candidate)
    return variants


# 너무 빠르게 연속 호출하면 네이버가 429(Too Many Requests)로 차단한다.
# 요청 사이에 최소 간격을 강제하고, 429가 뜨면 잠깐 쉬었다가 재시도한다.
NAVER_REQUEST_INTERVAL_SECONDS = 0.3
NAVER_MAX_RETRIES_ON_429 = 2
NAVER_RETRY_BACKOFF_SECONDS = 2.0

_last_naver_call_at = 0.0  # 모듈 전역: 마지막 호출 시각을 기억해 최소 간격을 보장한다


def _throttle_naver_call() -> None:
    global _last_naver_call_at
    elapsed = time.monotonic() - _last_naver_call_at
    if elapsed < NAVER_REQUEST_INTERVAL_SECONDS:
        time.sleep(NAVER_REQUEST_INTERVAL_SECONDS - elapsed)
    _last_naver_call_at = time.monotonic()


def _search_naver_shopping(query: str, display: int = 10) -> list[dict]:
    client_id = getattr(settings, "NAVER_SHOPPING_CLIENT_ID", "")
    client_secret = getattr(settings, "NAVER_SHOPPING_CLIENT_SECRET", "")
    if not client_id or not client_secret:
        logger.warning("NAVER_SHOPPING_CLIENT_ID/SECRET이 설정되지 않았습니다(.env 확인).")
        return []

    headers = {"X-Naver-Client-Id": client_id, "X-Naver-Client-Secret": client_secret}
    params = {"query": query, "display": display, "sort": "sim"}

    for attempt in range(NAVER_MAX_RETRIES_ON_429 + 1):
        _throttle_naver_call()
        try:
            resp = requests.get(
                NAVER_SHOPPING_SEARCH_URL, headers=headers, params=params, timeout=REQUEST_TIMEOUT_SECONDS
            )
            if resp.status_code == 429:
                logger.warning(
                    "네이버쇼핑 429(요청 과다) — %.1f초 대기 후 재시도(%d/%d): %r",
                    NAVER_RETRY_BACKOFF_SECONDS, attempt + 1, NAVER_MAX_RETRIES_ON_429, query,
                )
                time.sleep(NAVER_RETRY_BACKOFF_SECONDS)
                continue
            resp.raise_for_status()
            return resp.json().get("items", [])
        except (requests.RequestException, ValueError) as exc:
            logger.warning("네이버쇼핑 검색 실패(query=%r): %s", query, exc)
            return []

    logger.warning("네이버쇼핑 429 재시도 초과, 이번 검색어는 건너뜀: %r", query)
    return []


# *** 확정(2026.07): 네이버쇼핑에서 액세서리 판매자가 검색노출을 위해 제목에
# 정확한 부품명을 그대로 넣는 경우가 흔하다(예: "RTX 5070 Ti 그래픽카드 지지대
# 브라켓"). 이러면 진짜 부품명과 텍스트 유사도가 매우 높게 나와서, 신뢰도
# 임계값만으로는 걸러지지 않는다(텍스트 자체는 진짜로 비슷하기 때문). 제목에
# 이런 액세서리 표시 단어가 있으면 유사도와 무관하게 후보에서 아예 제외한다. ***
# *** 확정(2026.07): "EVGA XC ULTRA GAMING GeForce RTX 2070 SUPER 8 GB" 같은
# 정확한 상품명인데도 16,730원 같은 비정상적으로 싼 가격이 나온 사고가 있었다 —
# 원인은 "중고"/"리퍼"/"파손" 같은 중고·하자품 표시가 다나와 필터(_DANAWA_EXCLUDE_RE)
# 에만 있고 네이버쇼핑 쪽에는 없어서, 중고 매물이 신품가처럼 그대로 들어갔던 것이다.
# 두 소스가 공통으로 쓰는 이 목록에 합쳐서 양쪽 다 걸러지게 한다. ***
_ACCESSORY_KEYWORDS = [
    "브라켓", "거치대", "지지대", "받침대", "서포트", "홀더",
    "백플레이트", "커버", "스티커", "케이블", "쿨링 패드", "쿨링패드",
    "장식", "라디에이터 마운트", "마운트", "테스트", "샘플", "미니어처",
    "피규어", "키링", "스탠드", "파우치", "케이스만", "포장",
    "중고", "리퍼", "파손", "고장", "부품용", "as불가", "하자", "해외구매", "전시상품", "단종",
    # *** 확정(2026.07): "그래픽카드 팬수리 Zotac GeForce RTX 2070 슈퍼 미니"처럼
    # GPU 자체가 아니라 냉각팬/수리용 부품인데도, 브랜드+모델명이 그대로 들어있어서
    # 유사도 점수가 진짜 GPU와 거의 똑같이 나오는(심지어 더 높게 나오는) 사고가
    # 있었다. "팬 관련" 표현이 들어간 상품은 통째로 제외한다. ***
    "팬수리", "팬용", "냉각팬", "냉각 팬", "쿨링팬", "쿨링 팬", "교체용", "수리용",
    # *** 확정(2026.07, 실사용자가 발견한 심각한 버그): "EVERCOOL COOLMARKER M.2
    # NVMe 방열판"처럼 SSD용 방열판이 "쿨러" 카테고리 수집에 섞여 들어와서,
    # 실제로 CPU를 전혀 못 식히는 높이 3~4mm짜리 부품이 견적의 "쿨러"로 뽑히는
    # 사고가 있었다(실제 견적에 두 번이나 나왔는데 그때는 놓쳤다). 다만 "방열판"만
    # 단독으로 걸면, RAM/메인보드처럼 "방열판 포함"이 제품 특징으로 언급된 정상
    # 상품까지 잘못 걸러질 위험이 있어서, 실제로 문제가 됐던 조합(M.2/SSD용
    # 방열판)만 구체적으로 제외한다. ***
    "M.2 방열판", "M.2 NVMe 방열판", "SSD 방열판", "M.2 SSD 방열판", "NVMe 방열판",
]
_ACCESSORY_KEYWORDS_RE = re.compile("|".join(re.escape(k) for k in _ACCESSORY_KEYWORDS), re.IGNORECASE)


def _select_best_naver_match(part_name: str, items: list[dict]) -> dict | None:
    """
    검색 결과 중 우리 부품명과 제목이 가장 비슷한 항목 하나만 고른다.
    임계값을 못 넘으면 "그나마 1등"을 쓰지 않고 None을 반환한다 — 이게 증상 1번
    (비슷한 이름끼리 같은 가격이 들어가는 문제)을 막는 핵심이다.
    액세서리로 의심되는 제목(브라켓/거치대/백플레이트 등)은 유사도와 무관하게
    아예 후보에서 제외한다(증상: GPU인데 1~2만원대로 나오는 문제의 주 원인).
    """
    best_item, best_score = None, 0.0
    for item in items:
        title = _clean_naver_title(item.get("title", ""))
        if _ACCESSORY_KEYWORDS_RE.search(title):
            continue
        score = fuzz.token_set_ratio(part_name, title) / 100
        if score > best_score:
            best_score, best_item = score, item

    if best_item and best_score >= NAVER_MATCH_CONFIDENCE_THRESHOLD:
        return best_item
    if best_item:
        logger.info(
            "네이버쇼핑 최고 매칭 신뢰도가 임계값 미달(%.2f < %.2f): '%s' → 가격 미채택",
            best_score, NAVER_MATCH_CONFIDENCE_THRESHOLD, part_name,
        )
    return None


def _fetch_naver_shopping(part_name: str) -> int | None:
    """
    네이버쇼핑 검색 API 연동(주 소스, SFR-004).
    1. 부품명을 그대로, 안 되면 점점 짧게(_build_query_variants) 검색을 시도한다.
    2. 각 검색 결과에서 우리 부품명과 제목이 가장 비슷한 것 하나만 고른다(_select_best_naver_match).
    3. 임계값을 넘는 매칭이 하나도 없으면 None을 반환한다(엉뚱한 가격을 넣는 것보다 안전).
    """
    for query in _build_query_variants(part_name):
        items = _search_naver_shopping(query)
        if not items:
            continue
        best = _select_best_naver_match(part_name, items)
        if not best:
            continue
        try:
            return int(best["lprice"])
        except (KeyError, ValueError, TypeError):
            continue

    logger.info("네이버쇼핑에서 '%s'에 해당하는 신뢰할 만한 가격을 찾지 못했습니다.", part_name)
    return None


DANAWA_SEARCH_URL = "https://search.danawa.com/dsearch.php"
DANAWA_MATCH_CONFIDENCE_THRESHOLD = 0.72  # 네이버쇼핑과 동일한 기준 적용

# *** 확정(2026.07): "RTX5080"(붙여씀)과 "RTX 5080"(띄어씀)은 사람 눈엔 같지만
# 토큰 기반 유사도 계산에서는 완전히 다른 문자열로 취급되어 점수가 0.23까지
# 떨어지는 실제 사고가 있었다(원래는 1.0이어야 정상). 한국 쇼핑몰 상품명은
# 브랜드/모델을 붙여쓰는 경우가 흔해서, 비교 전에 문자↔숫자↔한글 경계에
# 공백을 끼워 넣어 정규화한다("RTX5080뱅가드" -> "RTX 5080 뱅가드"). ***
_WORD_BOUNDARY_RE = re.compile(
    r"(?<=[A-Za-z])(?=[0-9])|(?<=[0-9])(?=[A-Za-z가-힣])|"
    r"(?<=[가-힣])(?=[A-Za-z])|(?<=[가-힣])(?=[0-9])"
)


def _normalize_for_matching(text: str) -> str:
    return _WORD_BOUNDARY_RE.sub(" ", text)


# *** 확정(2026.07): "Samsung"(영어, 우리 카탈로그 표기)과 "삼성전자"(한글, 다나와
# 표기)는 모델명("990 PRO")이 정확히 일치해도 브랜드명이 아예 다른 문자라서
# 전체 유사도 점수가 낮게 나오는 문제가 있었다. 자주 나오는 제조사만 매핑해서
# 비교 직전에 한글 표기로 바꿔치기한다(완전한 표는 아니지만 흔한 것부터). ***
_BRAND_KO_MAP = {
    "samsung": "삼성전자",
    "sk hynix": "SK하이닉스",
    "hynix": "SK하이닉스",
    "western digital": "WD",
    "lg": "LG전자",
}
_BRAND_KO_RE = re.compile(
    "|".join(re.escape(k) for k in sorted(_BRAND_KO_MAP, key=len, reverse=True)), re.IGNORECASE
)


def _apply_brand_ko_alias(text: str) -> str:
    return _BRAND_KO_RE.sub(lambda m: _BRAND_KO_MAP[m.group().lower()], text)


# 다나와 검색 결과 제목에 이 단어가 있으면 통째로 후보에서 제외한다.
# "해외구매"는 국내 실제 유통가가 아니라서(배송비/관세 등으로 실제 체감가와 다름),
# "중고"/"단종"은 신품 시세를 왜곡하므로 제외한다.
_DANAWA_EXCLUDE_KEYWORDS = ["해외구매", "중고", "단종", "리퍼", "전시상품"]
_DANAWA_EXCLUDE_RE = re.compile("|".join(_DANAWA_EXCLUDE_KEYWORDS))

_DANAWA_PRICE_DIGITS_RE = re.compile(r"[\d,]+")


def _fetch_danawa(part_name: str) -> int | None:
    """
    다나와는 판매자 전용이 아닌 일반 조회용 공식 API가 없어 스크래핑으로만 접근 가능하다(최후 폴백).
    쿠팡파트너스·11번가·G마켓은 입점 판매자 전용 API라 일반 가격 조회 용도로 쓸 수 없어
    소스 목록에서 제외했다(확정).

    *** 확정(2026.07) 실제 구현 — 개발자도구+직접 응답 HTML 분석으로 검증된 구조 ***
    - 검색 URL: https://search.danawa.com/dsearch.php?query={검색어}
    - 상품 하나당 컨테이너: div.prod_main_info
      (li[id^="productInfoDetail_"]는 가격만 담긴 하위 요소였고, 상품명 링크는
      그 li 밖의 형제 위치에 있어서 못 찾았다 — 실제로 상품명+가격을 동시에
      포함하는 공통 조상은 prod_main_info였다. 여러 단계 직접 검증 후 확정.)
    - 상품명: 그 안의 a.click_log_product_standard_title_
    - 가격: 그 안의 a.click_log_product_standard_price_ (텍스트가 "2,214,910원" 형태)
    - "해외구매"/"중고"/"단종" 태그가 붙은 상품은 국내 신품 실거래가가 아니므로 제외.
    - 액세서리 오매칭 방지 필터(_ACCESSORY_KEYWORDS_RE)는 네이버쇼핑과 공유해서 재사용한다.
    """
    params = {"query": part_name}
    try:
        resp = requests.get(
            DANAWA_SEARCH_URL, params=params, headers=_BROWSER_HEADERS, timeout=REQUEST_TIMEOUT_SECONDS
        )
        resp.raise_for_status()
    except requests.RequestException as exc:
        logger.warning("다나와 검색 실패(query=%r): %s", part_name, exc)
        return None

    soup = BeautifulSoup(resp.text, "html.parser")
    containers = soup.select("div.prod_main_info")
    if not containers:
        logger.info("다나와에서 '%s' 검색 결과 목록을 찾지 못했습니다(페이지 구조가 바뀌었을 수 있음).", part_name)
        return None

    best_price, best_score = None, 0.0
    for container in containers:
        name_el = container.select_one("a.click_log_product_standard_title_")
        price_el = container.select_one("a.click_log_product_standard_price_")
        if not name_el or not price_el:
            continue

        title = name_el.get_text(separator=" ", strip=True)
        if not title or _DANAWA_EXCLUDE_RE.search(title) or _ACCESSORY_KEYWORDS_RE.search(title):
            continue

        price_digits = _DANAWA_PRICE_DIGITS_RE.search(price_el.get_text(strip=True))
        if not price_digits:
            continue
        try:
            price = int(price_digits.group().replace(",", ""))
        except ValueError:
            continue
        if price <= 0:
            continue

        query_normalized = _normalize_for_matching(_apply_brand_ko_alias(part_name))
        score = fuzz.token_set_ratio(query_normalized, _normalize_for_matching(title)) / 100
        if score > best_score:
            best_score, best_price = score, price

    if best_price and best_score >= DANAWA_MATCH_CONFIDENCE_THRESHOLD:
        return best_price

    logger.info(
        "다나와에서 '%s'에 해당하는 신뢰할 만한 가격을 찾지 못했습니다(최고 신뢰도 %.2f).",
        part_name, best_score,
    )
    return None


# *** 확정(2026.07, 다나와 단일소스 전환): 네이버쇼핑은 가격 조회 체인에서 제외한다.
# _fetch_naver_shopping/_search_naver_shopping 함수 자체는 남겨뒀지만(향후 컴퓨존
# 전환 검토 전까지 참고용), 여기 등록하지 않으면 fetch_price_with_fallback이 절대
# 호출하지 않는다. PRICE_SOURCE_PRIORITY(config/settings.py)도 ["danawa"]로 맞춰뒀다. ***
_PRICE_FETCHERS = {
    "danawa": _fetch_danawa,
}


# ---------------------------------------------------------------------------
# 기능5.3 스펙/치수: BuildCores(주 소스, 배치 명령 sync_buildcores_opendb로 이미
# 별도 구현됨) → 다나와(보완) → MediaWiki(최후 보조)
#
# *** 검증 현황(2026.07, 실제 사용자 dry-run/HTML로 확인) ***
#   - GPU: 검증됨 (length_mm, recommended_psu_w) — RTX 5060/5070 Ti 실측 확인
#   - PSU: 검증됨 (wattage_w, length_mm) — 쿨러마스터 MWE/마이크로닉스/시소닉 실측 확인
#   - CASE: 검증됨 (max_gpu_length_mm, max_cooler_height_mm, max_psu_length_mm) — NZXT H7/H5 Flow 실측 확인
#   - COOLER: 수랭 radiator_size_mm 검증됨(마이크로닉스 ICEROCK CL-360 실제 HTML로
#     확인 — "라디에이터"(열 수) × "팬 크기"로 계산해야 케이스의 240/280/360 관용
#     표기와 단위가 맞는다는 것까지 확인됨. 공랭 height_mm은 "상세 스펙" 한 줄
#     방식으로 검증됨(RC1050/ARCTIC Freezer 34). "상품정보" 표의 "높이" 라벨
#     자체는 실제 공랭 표본으로 아직 확인 못함 — 있으면 그쪽을 우선 쓰고, 없으면
#     기존 검증된 방식으로 폴백하게 만들어뒀다.
# ***
# ---------------------------------------------------------------------------

def _parse_mm(text: str) -> int | None:
    m = re.search(r"[\d.]+", text)
    return int(float(m.group())) if m else None


def _parse_watt(text: str) -> int | None:
    m = re.search(r"[\d,]+", text)
    return int(m.group().replace(",", "")) if m else None


# 카테고리별로 "다나와 상세페이지의 '상세 스펙' 한 줄(슬래시로 이어붙은 토큰들)에서
# 뽑아낼 항목 -> (모델 필드명, 추출 함수)". 검증 현황은 위 모듈 상단 주석 참고.
def _extract_labeled_token(tokens: list[str], label_keyword: str, parser) -> "int | None":
    for token in tokens:
        if ":" not in token:
            continue
        label, _, value = token.partition(":")
        value = value.strip()  # *** 확정(2026.07): "부스트클럭 : 1759MHz"처럼 콜론에 공백이
        # 붙은 토큰에서 값 앞 공백을 안 지우면, re.match 기반 파서가 맨 앞 공백 때문에
        # 매칭에 실패하는 버그가 있었다(GTX 1060 참고점수 계산 실패로 실사용자가 발견).
        if label_keyword in label:
            parsed = parser(value)
            if parsed is not None:
                return parsed
    return None


def _extract_unlabeled_token(tokens: list[str], pattern: "re.Pattern") -> "int | None":
    """콜론 없이 그냥 박혀 있는 토큰(예: "550W 이상")에서 정규식으로 값을 뽑는다."""
    for token in tokens:
        if ":" in token:
            continue
        m = pattern.search(token)
        if m:
            return int(m.group(1))
    return None


_PSU_REQUIRED_RE = re.compile(r"(\d+)\s*W\s*이상")
_BARE_WATTAGE_RE = re.compile(r"^(\d+)\s*W$")  # PSU 자체 용량 표기: "550W"처럼 라벨 없이 단독 토큰

# *** 확정(2026.07, 실사용자가 실제 상세페이지 캡처로 확인): 일부 GPU(특히 신제품/
# 소규모 보드파트너 상품)는 "정격파워 XXXW 이상" 항목 자체가 다나와 등록 정보에
# 없다 — 스크래핑 실패가 아니라 원래 그 항목이 비어있는 상품이다. 이런 경우
# "사용전력"(실측 소비전력, 예: RTX 5070 Nebula = 250W)이 있으면 그걸로 대신
# 추정한다. GPU 실사용전력만으론 CPU 등 나머지 시스템 전력 여유를 못 담으므로
# 안전마진을 크게(×2.2) 잡는다 — 250W×2.2=550W로, 실제 RTX 5070 권장치(약
# 550~650W)와 실측 사례로 맞아떨어짐을 확인했다. ***
_ACTUAL_POWER_TO_RECOMMENDED_PSU_MULTIPLIER = 2.2


def _estimate_psu_from_actual_power(tokens: list[str]) -> int | None:
    actual_power = _extract_labeled_token(tokens, "사용전력", _parse_watt)
    if actual_power is None:
        return None
    return round(actual_power * _ACTUAL_POWER_TO_RECOMMENDED_PSU_MULTIPLIER)

# (모델 필드명, 추출 함수) — 추출 함수는 tokens 리스트를 받아 int|None을 반환한다.
_DANAWA_SPEC_EXTRACTORS: dict[str, list[tuple[str, "callable"]]] = {
    # *** 검증됨(2026.07, RTX 5060/5070 Ti 실측): "... / 550W 이상 / ... / 가로(길이) : 197mm / ..." ***
    "gpu": [
        ("length_mm", lambda tokens: _extract_labeled_token(tokens, "가로(길이)", _parse_mm)
                                       or _extract_labeled_token(tokens, "길이", _parse_mm)),
        ("recommended_psu_w", lambda tokens: _extract_unlabeled_token(tokens, _PSU_REQUIRED_RE)
                                               or _estimate_psu_from_actual_power(tokens)),
    ],
    # *** 검증됨(2026.07, NZXT H7/H5 Flow 실측) ***
    "case": [
        ("max_gpu_length_mm", lambda tokens: _extract_labeled_token(tokens, "그래픽카드", _parse_mm)
                                               or _extract_labeled_token(tokens, "VGA", _parse_mm)),
        ("max_cooler_height_mm", lambda tokens: _extract_labeled_token(tokens, "쿨러", _parse_mm)),
        ("max_psu_length_mm", lambda tokens: _extract_labeled_token(tokens, "파워", _parse_mm)),
    ],
    # *** 검증됨(2026.07, 쿨러마스터 MWE/마이크로닉스/시소닉 실측) ***
    #   예: "... / 550W / ... / 깊이 : 140mm / ..." — PSU는 "길이"가 아니라 "깊이"라는
    #   라벨을 쓰고(케이스 안에 들어가는 방향의 치수라 우리 모델의 length_mm과 대응),
    #   용량(W)도 라벨 없이 "550W"처럼 단독 토큰으로 나온다.
    "psu": [
        ("wattage_w", lambda tokens: _extract_unlabeled_token(tokens, _BARE_WATTAGE_RE)),
        ("length_mm", lambda tokens: _extract_labeled_token(tokens, "깊이", _parse_mm)),
    ],
    # *** height_mm(공랭)은 검증됨(2026.07, RC1050/ARCTIC Freezer 34 실측).
    # radiator_size_mm(수랭)은 dry-run에서 아직 수랭 제품이 매칭되지 않아 미검증 —
    # 실제 수랭 상품 "상세 스펙" 원문(HTML 또는 토큰)을 받으면 바로 확정 가능. ***
    "cooler": [
        ("height_mm", lambda tokens: _extract_labeled_token(tokens, "높이", _parse_mm)),
        ("radiator_size_mm", lambda tokens: _extract_labeled_token(tokens, "라디에이터", _parse_mm)),
    ],
}


def _danawa_detail_url(part_name: str, min_confidence: float = DANAWA_MATCH_CONFIDENCE_THRESHOLD) -> str | None:
    """
    다나와 검색 결과에서 가장 유사도 높은 상품의 상세페이지 링크를 찾는다.
    검색 컨테이너/제목 셀렉터는 _fetch_danawa()와 동일(이미 검증됨) — 여기서는
    href만 추가로 읽는다는 점만 다르다.

    *** 확정(2026.07): min_confidence를 파라미터화했다. 기본값은 가격 매칭과 동일한
    엄격한 기준(오매칭=잘못된 가격 노출이라 안전이 중요)이지만, 단종 부품 참고
    조회(estimate_reference_score용)처럼 "약간 틀려도 대략적인 성능 추정치만 내면
    되는" 용도는 더 낮은 기준을 넘겨서 쓴다 — 영문 Steam 표기 vs 한글 다나와 상품명
    간 문자열 유사도가 구조적으로 낮게 나오는 걸(브랜드 접두어, 보드파트너명 등)
    감안한 것이다. 가격 조회(_fetch_danawa_price)는 이 파라미터를 안 쓰므로 영향 없다. ***
    """
    try:
        resp = requests.get(
            DANAWA_SEARCH_URL, params={"query": part_name}, headers=_BROWSER_HEADERS,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
    except requests.RequestException as exc:
        logger.warning("다나와 스펙용 검색 실패(query=%r): %s", part_name, exc)
        return None

    soup = BeautifulSoup(resp.text, "html.parser")
    best_url, best_score, best_title = None, 0.0, None
    container_count = 0
    query_normalized = _normalize_for_matching(_apply_brand_ko_alias(part_name))
    for container in soup.select("div.prod_main_info"):
        container_count += 1
        name_el = container.select_one("a.click_log_product_standard_title_")
        if not name_el:
            continue
        title = name_el.get_text(separator=" ", strip=True)
        if not title or _DANAWA_EXCLUDE_RE.search(title) or _ACCESSORY_KEYWORDS_RE.search(title):
            continue
        score = fuzz.token_set_ratio(query_normalized, _normalize_for_matching(title)) / 100
        href = name_el.get("href")
        if score > best_score and href:
            best_score, best_url, best_title = score, href, title

    if best_url and best_score >= min_confidence:
        return best_url

    # *** 진단용 로그: 이전 버전은 여기서 그냥 조용히 None을 반환해서, "검색은 됐는데
    # 왜 스펙을 못 얻었는지" 전혀 알 수 없었다. 실제 라벨/구조 검증을 위해 반드시
    # 남긴다(라벨 매핑을 고칠 때 이 로그를 근거로 삼을 것). ***
    if container_count == 0:
        logger.warning(
            "다나와 검색 결과 컨테이너(div.prod_main_info)를 하나도 못 찾았습니다 — "
            "페이지 구조가 바뀌었거나 봇 차단(캡차 등) 페이지일 수 있습니다: query=%r", part_name,
        )
    elif best_title is None:
        logger.warning("다나와 검색 결과는 있지만 전부 제외 키워드(중고/액세서리 등)에 걸렸습니다: query=%r", part_name)
    else:
        logger.warning(
            "다나와에서 신뢰도 미달로 매칭 안 됨: query=%r 최고후보=%r 점수=%.2f(임계값 %.2f)",
            part_name, best_title, best_score, DANAWA_MATCH_CONFIDENCE_THRESHOLD,
        )
    return None


def _parse_danawa_info_table(soup: BeautifulSoup) -> dict[str, str]:
    """
    다나와 상품 상세페이지의 "상품정보" 표(예: 쿨러 페이지)를 파싱한다.
    실제 HTML(2026.07 사용자 제공, 마이크로닉스 ICEROCK CL-360)로 확인된 구조:
        <tr><th class="tit">라디에이터</th><td class="dsc">3열</td>
            <th class="tit">라디에이터 길이</th><td class="dsc">396mm</td></tr>
    한 행에 라벨:값 쌍이 두 개씩 있고, th.tit 바로 다음 형제가 항상 td.dsc다.
    "상세 스펙" 한 줄 방식과 달리 라벨이 완전히 분리돼 있어 "라디에이터"와
    "라디에이터 길이"처럼 서로 포함관계인 라벨도 정확히 구분된다(정확히 일치하는
    라벨만 찾으므로 부분 문자열 오매칭이 없다).
    """
    table: dict[str, str] = {}
    for th in soup.select("th.tit"):
        td = th.find_next_sibling("td", class_="dsc")
        if td is None:
            continue
        label = th.get_text(strip=True)
        value = td.get_text(strip=True)
        if label and value:
            table[label] = value
    return table


_RADIATOR_ROW_RE = re.compile(r"(\d+)\s*열")


def _extract_cooler_spec_from_table(info_table: dict[str, str]) -> dict:
    """
    [v3.0, 2026.07 실제 HTML로 검증] 쿨러 전용: "상품정보" 표에서 직접 뽑는다.

    - height_mm(공랭): "높이" 라벨. (아직 실제 공랭 쿨러 표본으로 라벨 확인 못함 —
      "상세 스펙" 한 줄 방식(_DANAWA_SPEC_EXTRACTORS["cooler"])이 이미 검증돼 있으므로
      실패 시 그쪽으로 폴백한다.)
    - radiator_size_mm(수랭): 케이스의 supported_radiator_sizes_mm이 BuildCores 기준
      240/280/360 같은 "관용 크기"(열 수 × 팬 크기)를 쓰기 때문에, 다나와의 실측
      "라디에이터 길이"(예: 396mm)를 그대로 쓰면 단위가 안 맞아 트랙A 조건9가 항상
      실패한다. "라디에이터"(열 수, 예: "3열") × "팬 크기"(예: "120mm")로 관용
      크기를 직접 계산한다. 실제 예: 3열 × 120mm = 360mm (상품명 "CL-360"과 일치 확인).
    """
    result = {}

    fin_count_text = info_table.get("라디에이터")
    fan_size_text = info_table.get("팬 크기")
    if fin_count_text and fan_size_text:
        fin_match = _RADIATOR_ROW_RE.search(fin_count_text)
        fan_size = _parse_mm(fan_size_text)
        if fin_match and fan_size:
            result["radiator_size_mm"] = int(fin_match.group(1)) * fan_size

    height_text = info_table.get("높이")
    if height_text:
        height = _parse_mm(height_text)
        if height:
            result["height_mm"] = height

    return result


_RADIATOR_POSITION_LABEL_RE = re.compile(r"^라디에이터\(")
_RADIATOR_MAX_MM_RE = re.compile(r"최대\s*(\d+)\s*mm", re.IGNORECASE)
_RADIATOR_MAX_ROW_RE = re.compile(r"최대\s*(\d+)\s*열")
_STANDARD_RADIATOR_SIZES_MM = (120, 240, 280, 360)


def _extract_case_spec_from_table(info_table: dict[str, str]) -> dict:
    """
    [신설, 2026.07 실제 상세페이지 캡처로 검증] 케이스 전용: "상품정보" 표의
    [호환성] 구획에서 supported_radiator_sizes_mm(조건9)을 뽑는다.

    실측 표기(사용자 제공 캡처):
        라디에이터(상단): 최대360mm | 라디에이터(후면): 최대120mm
        라디에이터(측면): 최대240mm | 수랭쿨러 규격: 최대3열 지원
    "라디에이터(위치)" 라벨이 위치별 최대 크기를 알려준다. 이 중 가장 큰 값을
    "이 케이스가 어딘가에는 수용 가능한 최대 크기"로 보고, 거기서부터 작은 관용
    크기(120/240/280/360mm)까지는 전부 장착 가능하다고 간주한다(다른 위치의
    작은 라디에이터는 큰 자리에도 대체로 들어가는 게 일반적인 케이스 설계라서).
    위치별 표기가 전혀 없으면 "수랭쿨러 규격:최대N열 지원"에서 N×120mm로
    유추한다(폴백, 정확도는 위치별 표기보다 낮음).
    """
    max_values = []
    for label, value in info_table.items():
        if _RADIATOR_POSITION_LABEL_RE.match(label):
            m = _RADIATOR_MAX_MM_RE.search(value)
            if m:
                max_values.append(int(m.group(1)))

    if not max_values:
        overall = info_table.get("수랭쿨러 규격", "")
        m = _RADIATOR_MAX_ROW_RE.search(overall)
        if m:
            max_values.append(int(m.group(1)) * 120)

    if max_values:
        overall_max = max(max_values)
        return {"supported_radiator_sizes_mm": sorted(s for s in _STANDARD_RADIATOR_SIZES_MM if s <= overall_max)}
    return {}


def debug_fetch_raw_spec_tokens(part_name: str, min_confidence: float = 0.55) -> dict:
    """
    [신설, 진단용] _fetch_danawa_spec과 똑같이 검색→상세페이지 조회까지 하되,
    파싱하지 않고 "상세 스펙" 원본 토큰 그대로 반환한다. 파서가 특정 라벨을
    놓치고 있는지 눈으로 직접 확인할 때 쓴다(예: debug_game_match 커맨드).
    반환: {"detail_url": str|None, "raw_spec_line": str|None, "tokens": list[str]}
    """
    detail_url = _danawa_detail_url(part_name, min_confidence=min_confidence)
    if not detail_url:
        return {"detail_url": None, "raw_spec_line": None, "tokens": []}

    try:
        resp = requests.get(detail_url, headers=_BROWSER_HEADERS, timeout=REQUEST_TIMEOUT_SECONDS)
        resp.raise_for_status()
    except requests.RequestException as exc:
        logger.warning("다나와 상세페이지 조회 실패(url=%r): %s", detail_url, exc)
        return {"detail_url": detail_url, "raw_spec_line": None, "tokens": []}

    soup = BeautifulSoup(resp.text, "html.parser")
    spec_value = None
    for row in soup.select("table tr"):
        th, td = row.select_one("th"), row.select_one("td")
        if th and td and "스펙" in th.get_text(strip=True):
            spec_value = td.get_text(" ", strip=True)
            break
    if spec_value is None:
        for dt in soup.select("dt"):
            if "스펙" in dt.get_text(strip=True):
                dd = dt.find_next_sibling("dd")
                if dd:
                    spec_value = dd.get_text(" ", strip=True)
                break

    tokens = [t.strip() for t in spec_value.split(" / ") if t.strip()] if spec_value else []
    return {"detail_url": detail_url, "raw_spec_line": spec_value, "tokens": tokens}


def _fetch_danawa_spec(part_name: str, category: str, min_confidence: float = DANAWA_MATCH_CONFIDENCE_THRESHOLD) -> dict | None:
    """
    다나와 상품 상세페이지의 "상세 스펙" 한 줄(예: "RTX 5060 / 550W 이상 / ... /
    가로(길이) : 197mm / ...")을 "/"로 토큰화해서 필요한 항목을 뽑는다.
    gpu/case/psu는 2026.07 실제 dry-run으로 검증됨. cooler는 하단 "상품정보" 표
    (th.tit/td.dsc)를 우선 사용하고, 거기서 못 찾은 필드만 "상세 스펙" 한 줄
    방식으로 보완한다 — 검증 현황은 위 _DANAWA_SPEC_EXTRACTORS 주석 참고.

    *** 확장(2026.07, 보유 부품 기반 견적 기능용): cpu/ram/motherboard는
    카테고리 목록 페이지(대량 수집용) 파서(parse_cpu_spec_tokens 등)를 그대로
    재사용한다 — 목록 페이지의 "|" 구분 토큰과 상세페이지 "/" 구분 토큰이
    "AMD(소켓AM5)" 같은 개별 토큰 표기 자체는 동일하다는 걸 이미 확인했으므로,
    토큰화 구분자만 다를 뿐 파서는 그대로 통한다. ***
    """
    extractors = _DANAWA_SPEC_EXTRACTORS.get(category)
    token_parser = _DANAWA_SINGLE_ITEM_TOKEN_PARSERS.get(category)
    if not extractors and not token_parser and category not in ("case", "cooler"):
        return None

    detail_url = _danawa_detail_url(part_name, min_confidence=min_confidence)
    if not detail_url:
        return None

    try:
        resp = requests.get(detail_url, headers=_BROWSER_HEADERS, timeout=REQUEST_TIMEOUT_SECONDS)
        resp.raise_for_status()
    except requests.RequestException as exc:
        logger.warning("다나와 상세페이지 조회 실패(url=%r): %s", detail_url, exc)
        return None

    soup = BeautifulSoup(resp.text, "html.parser")

    result = {}
    missing_fields = []

    if category == "cooler":
        info_table = _parse_danawa_info_table(soup)
        result.update(_extract_cooler_spec_from_table(info_table))
    elif category == "case":
        info_table = _parse_danawa_info_table(soup)
        result.update(_extract_case_spec_from_table(info_table))

    # "상세 스펙" 라벨을 가진 행을 찾는다(표/정의목록 둘 다 대응).
    spec_value = None
    for row in soup.select("table tr"):
        th, td = row.select_one("th"), row.select_one("td")
        if th and td and "스펙" in th.get_text(strip=True):
            spec_value = td.get_text(" ", strip=True)
            break
    if spec_value is None:
        for dt in soup.select("dt"):
            if "스펙" in dt.get_text(strip=True):
                dd = dt.find_next_sibling("dd")
                if dd:
                    spec_value = dd.get_text(" ", strip=True)
                break

    tokens = [t.strip() for t in spec_value.split(" / ") if t.strip()] if spec_value else []

    if token_parser and tokens:
        for field_name, value in token_parser(tokens).items():
            result.setdefault(field_name, value)
        if category == "storage":
            capacity = parse_storage_capacity_gb(part_name)
            if capacity is not None:
                result.setdefault("capacity_gb", capacity)

    for field_name, extractor in (extractors or []):
        if field_name in result:  # cooler/case에서 이미 표로 채운 필드는 건너뛴다
            continue
        value = extractor(tokens) if tokens else None
        if value is not None:
            result[field_name] = value
        else:
            missing_fields.append(field_name)

    if missing_fields:
        # *** 진단용 로그: 이전 버전은 "전부 다 실패"할 때만 로그를 남겨서, CASE처럼
        # 일부 필드만 부분적으로 실패하는 경우(예: max_gpu_length_mm만 못 찾음)를
        # 놓쳤다. 이제 하나라도 못 찾으면 항상 전체 토큰과 함께 남긴다. ***
        logger.warning(
            "다나와 '상세 스펙'에서 일부 항목을 못 찾았습니다: 카테고리=%s 못찾은필드=%s url=%s 토큰=%s",
            category, missing_fields, detail_url, tokens,
        )

    return result or None


MEDIAWIKI_API_URL = "https://ko.wikipedia.org/w/api.php"
# 위키미디어 API 정책상 설명이 없는 User-Agent(예: 기본 python-requests UA)는 403으로
# 차단될 수 있다. 연락처 없이도 통과하는 최소한의 설명형 UA를 명시한다.
_MEDIAWIKI_HEADERS = {"User-Agent": "CLpc-recommender-spec-fallback/1.0 (educational project)"}


def _fetch_mediawiki_reference(part_name: str) -> dict | None:
    """
    최후 보조(SIR-005): 표준 MediaWiki Action API(action=query, prop=extracts)로
    문서 요약을 가져온다. 이건 구조화된 수치가 아니라 참고용 텍스트이므로,
    자동으로 필드에 채워 넣지 않고 "수동 검수용 참고자료"로만 반환한다
    (match_status=manual_review로 표시하는 흐름과 동일한 취지).
    """
    params = {
        "action": "query", "format": "json", "prop": "extracts",
        "exintro": True, "explaintext": True, "redirects": 1, "titles": part_name,
    }
    try:
        resp = requests.get(
            MEDIAWIKI_API_URL, params=params, headers=_MEDIAWIKI_HEADERS, timeout=REQUEST_TIMEOUT_SECONDS
        )
        resp.raise_for_status()
        pages = resp.json().get("query", {}).get("pages", {})
    except (requests.RequestException, ValueError) as exc:
        logger.warning("MediaWiki 조회 실패(title=%r): %s", part_name, exc)
        return None

    for page in pages.values():
        extract = (page.get("extract") or "").strip()
        if extract and "may refer to" not in extract.lower():
            return {"reference_text": extract[:500], "reference_source": "mediawiki"}
    return None


def fetch_spec_with_fallback(
    part_name: str, category: str, min_confidence: float = DANAWA_MATCH_CONFIDENCE_THRESHOLD,
) -> tuple[dict | None, str | None]:
    """
    SIR-004/SFR-004: BuildCores OpenDB가 주 소스이지만, 이름 검색이 안 되는
    구조(UUID 파일명)라 배치 미러링 명령(sync_buildcores_opendb)으로 별도
    처리한다 — 이 함수는 그 배치가 못 채운 부품을 개별 보완하는 용도다.
    1) 다나와 상세페이지 스펙(gpu/case/psu 검증됨, cooler는 공랭만 검증됨)
    2) MediaWiki 참고 텍스트(최후 보조).
    반환값: (스펙 dict 또는 참고자료 dict, 소스 이름) — 전부 실패하면 (None, None).
    """
    spec = _fetch_danawa_spec(part_name, category, min_confidence=min_confidence)
    if spec:
        return spec, "danawa"

    reference = _fetch_mediawiki_reference(part_name)
    if reference:
        return reference, "mediawiki"

    return None, None


# ---------------------------------------------------------------------------
# 기능2 확정: 자연어/약어 기반 게임 검색
# ("데바데" -> "Dead by Daylight" 처럼 한글 줄임말로 입력해도 찾을 수 있어야 한다)
# ---------------------------------------------------------------------------

# Gemini 연동 전까지 최소한의 자연어 검색을 지원하기 위한 수동 별칭 테이블(0차 캐시).
# Gemini가 실제로 연결되면, 여기 없는 검색어만 Gemini로 넘기면 된다.
_KNOWN_GAME_ALIASES = {
    "데바데": "Dead by Daylight",
    "옵치": "Overwatch 2",
    "롤": "League of Legends",
    "배그": "PUBG: BATTLEGROUNDS",
    "배틀그라운드": "PUBG: BATTLEGROUNDS",
    "스타2": "StarCraft II",
}


def resolve_game_alias(query: str) -> str | None:
    """수동 별칭 테이블에서 먼저 찾아본다(Gemini 호출 없이 즉시 처리)."""
    return _KNOWN_GAME_ALIASES.get(query.strip())


def resolve_natural_language_game_query(query: str) -> str | None:
    """
    별칭 테이블에 없는 검색어를 Gemini에게 해석시켜, 실제 Steam 검색에 넣을
    정식 영문 타이틀(또는 더 나은 검색 키워드)을 받아온다.

    3.1 설계에 맞춰 낮은 temperature로 결정론적에 가깝게 호출하고, 실패하거나
    Gemini가 모르겠다고 답하면 None을 반환해 기존 로컬DB+Steam 검색 결과만으로
    조용히 폴백한다(검색이 아예 죽지 않도록).
    """
    prompt = (
        "다음은 한국 게이머들이 쓰는 게임 이름의 줄임말이나 은어일 수 있습니다. "
        "정식 Steam 영문 타이틀을 정확히 한 줄로만 답하세요. "
        "확신이 없으면 다른 말 없이 정확히 UNKNOWN이라고만 답하세요.\n\n"
        f"입력: {query}"
    )
    text = gemini_client.generate(prompt, temperature=0.2, max_output_tokens=50)
    if not text:
        return None
    resolved = text.strip()
    if not resolved or resolved.upper() == "UNKNOWN":
        return None
    return resolved


# ---------------------------------------------------------------------------
# 3.1 Gemini 2.5 Flash Lite 호출 (SIR-006) — FPS 계산 / 텍스트 파싱 / 해설 생성
# ---------------------------------------------------------------------------
def estimate_fps_with_gemini(cpu, gpu, games: list, resolution: str = "QHD") -> list[dict]:
    """
    3.1 ① FPS 계산 설계를 따른다.
      - temperature 0.2, 응답 500 tokens
      - 실패 시 최대 1회 재요청 → 재실패 시 벤치마크 점수 기반 근사치로 폴백
    """
    game_names = [g.title if hasattr(g, "title") else str(g) for g in games]
    prompt = (
        "당신은 PC 하드웨어 성능 추정 엔진입니다. 주어진 벤치마크 점수와 게임 목록만 근거로 "
        "예상 프레임(FPS)을 추정하세요. 확실한 근거가 없으면 보수적으로 추정하세요.\n\n"
        f"CPU: {cpu.name} (벤치마크 점수: {cpu.benchmark_score})\n"
        f"GPU: {gpu.name} (벤치마크 점수: {gpu.benchmark_score})\n"
        f"해상도: {resolution}\n"
        f"게임 목록: {', '.join(game_names)}\n\n"
        '다음 JSON 배열 형식으로만 응답하세요(다른 텍스트 없이):\n'
        '[{"game": "게임명", "estimated_fps": 정수, "tier": "최소"|"추천"|"최고", "note": "간단한 설명"}]'
    )

    for _attempt in range(2):  # 최초 시도 + 재시도 1회
        raw = gemini_client.generate(prompt, temperature=0.2, max_output_tokens=500, json_output=True)
        if raw:
            try:
                data = json.loads(raw)
                if isinstance(data, list) and data:
                    return data
            except (json.JSONDecodeError, TypeError):
                logger.warning("Gemini FPS 응답 JSON 파싱 실패, 재시도")
                continue
        break

    logger.warning("Gemini FPS 계산 실패, 벤치마크 점수 기반 근사치로 폴백합니다.")
    return _fallback_fps_from_benchmarks(cpu, gpu, games, resolution)


def _fallback_fps_from_benchmarks(cpu, gpu, games: list, resolution: str = "QHD") -> list[dict]:
    """
    estimate_fps_with_gemini의 결정론적 폴백 공식을 분리해뒀다 — Gemini 실패 시
    내부적으로 쓰이는 것 외에도, apps/builds/views.py의 GPU 업그레이드(5.1)에서
    "벤치마크 점수가 더 높은 GPU인데 Gemini 추정치가 더 낮게 나오는"(호출 두 번이
    서로 다른 시점의 독립 API 호출이라 완전히 결정적이지 않아서 생기는) 모순을
    바로잡는 안전장치로도 재사용한다 — 이 공식은 순수 계산이라 같은 입력엔 항상
    같은 결과를 주므로, "더 나은 GPU면 절대 FPS가 안 줄어든다"는 최소한의 보장이
    된다.

    *** 확정(2026.07): 예전 공식(combined_score // 100)은 점수가 100~210이던
    초기 seed 데이터 기준으로 짜여 있었다. 지금은 실제 PassMark 점수(수만 단위)를
    쓰다 보니 이 공식이 거의 항상 상한선(240)에 붙어버려서, 업그레이드 전후
    FPS가 둘 다 240으로 나와 "개선폭 0%"로 계산되는 사고가 있었다(그래서
    모니터 주사율을 뭘 골라도 매번 "개선폭 10% 미만"이라 GPU 업그레이드가
    전혀 안 됐다). GPU 비중을 높이고 실제 PassMark 스케일에 맞게 나눗수를
    다시 잡았다(게이밍 FPS는 GPU 의존도가 훨씬 크므로 GPU 가중치를 더 둔다).

    *** 재확정(2026.07, 실사용자가 재발견): apps/parts/services/benchmark_estimate.py
    척도 통일 작업에서 GPU 추정 점수에 _GPU_SCALE_FACTOR(1.25배)를 곱하도록
    바꿨는데, 이 FPS 공식의 나눗수(150)는 그 전 척도에 맞춰진 값이라 다시
    안 맞게 됐다 — 고사양 GPU가 다시 240 상한에 자주 걸려서 "업그레이드해도
    개선폭 10% 미만" 문제가 재발했다. 나눗수를 GPU 척도 배율만큼(150×1.25≈190)
    같이 올려서 맞췄다. ***
    """
    combined_score = round((gpu.benchmark_score or 0) / 190 + (cpu.benchmark_score or 0) / 3000)
    results = []
    for game in games:
        fps = max(30, min(240, combined_score))  # 매우 단순화된 폴백 공식
        results.append({
            "game": game.title if hasattr(game, "title") else str(game),
            "resolution": resolution,
            "estimated_fps": fps,
            "tier": "추천",
            "note": "추정치(폴백)",
        })
    return results


_REVIEW_CATEGORIES = ["cpu", "gpu", "motherboard", "ram", "storage", "psu", "cooler", "case"]


def review_build_with_gemini(parts_dict: dict, games: list, usage_profiles: list) -> list[dict] | None:
    """
    [신설, 2026.07 실사용자 요청] 개별 호환성 검사(트랙A, 소켓/길이/파워 등 물리적
    조건)로는 못 잡는 "가격 대비 성능 불균형"을 종합 검수한다 — 예: 고가 CPU에
    저가 쿨러, 메인보드/RAM 등급이 서로 안 맞음, 필요 이상으로 비싼 케이스,
    특정 게임의 L3 캐시 민감도 같은 사람이 아는 도메인 지식.

    *** 확정: Gemini에게 "실제로 어떤 부품으로 바꿔라"까지는 안 시킨다 — 우리
    카탈로그에 없는 부품을 지어낼 위험(환각)이 있다. Gemini는 "이 카테고리가
    등급 대비 문제가 있다/없다"는 판단과 "용도 대비 지나치게 과한지(excessive)"만
    주고, 실제 대체 부품은 호출부(apps/builds/views.py)가 카탈로그에서 직접 찾는다.

    *** 재확정(2026.07, 실사용자 요청): 예전엔 "direction"(upgrade/downgrade) 하나만
    받아서 옵션을 하나만 보여줬는데, 이제 원칙이 바뀌었다 — 케이스는 성능에
    영향이 없으니 "가격을 낮추는 옵션"만 의미가 있고(고급 케이스로 올리자는
    제안은 만들지 않음), 케이스 외 부품은 기본적으로 "상향평준화"(성능 우선)가
    원칙이고, "용도 대비 지나치게 과한 경우"에만 예외적으로 하향(가성비 우선)
    옵션도 같이 준다. 그래서 Gemini에게는 "excessive"(지나치게 과한지 여부)만
    받고, 실제로 몇 개의 선택지를 보여줄지는 호출부가 카테고리별 규칙으로
    정한다. ***

    *** 신설(2026.07, 실사용자 요청): "severity"(critical/advisory)를 추가로
    받는다 — critical은 "이 조합을 그대로 쓰면 주요 부품 성능을 실제로 못 뽑아내는"
    수준(예: 고성능 CPU에 전원부가 부실한 메인보드, TDP를 감당 못 하는 쿨러)이고,
    advisory는 "더 좋게 만들 수는 있지만 지금 그대로 써도 문제없는" 수준(예: RAM
    속도가 이상적이진 않지만 구동엔 지장 없음)이다. critical 이슈는 최초 견적
    생성 단계에서 자동으로 반영되고(사용자가 처음 보는 견적 자체가 이미 그
    문제를 해결한 상태), advisory 이슈만 "성능 우선/가성비 우선" 선택지로 남는다
    — "이 견적 그대로 써도 되나?"에 대한 답이 항상 "그렇다"이도록 하기 위함이다.

    반환: [{"category": "cooler", "excessive": false, "severity": "critical", "description": "..."}] 형태,
    또는 실패/문제없음이면 빈 리스트. Gemini 자체가 실패하면 None(호출부가
    "검수 시도는 했으나 실패" 상태로 처리하도록).
    """
    parts_desc = "\n".join(
        f"- {cat}: {part.name if part else '(없음)'}"
        + (f", {part.price_krw:,}원" if part and part.price_krw else "")
        # *** 신설(2026.07, 실사용자 제공 OpenDB 연동): CPU에 L3 캐시 실측 데이터가
        # 있으면 같이 알려준다 — "L3 캐시 민감 게임" 판단을 Gemini의 짐작이 아니라
        # 실제 수치 기반으로 할 수 있게 됐다(enrich_cpu_from_opendb 커맨드로 채워짐,
        # 매칭 안 된 CPU는 이 정보 없이 이름/가격만으로 판단). ***
        + (f", L3 캐시 {part.l3_cache_mb}MB" if cat == "cpu" and part and getattr(part, "l3_cache_mb", None) else "")
        for cat, part in parts_dict.items() if cat in _REVIEW_CATEGORIES
    )
    game_titles = ", ".join(g.title for g in games) if games else "(특정 게임 미지정)"
    usage_titles = ", ".join(p.display_name for p in usage_profiles) if usage_profiles else "(특정 용도 미지정)"

    prompt = (
        "당신은 PC 견적을 종합적으로 검수하는 전문가입니다. 아래 견적을 보고, "
        "개별 부품의 소켓/전력/크기 호환성이 아니라 \"가격 대비 등급 불균형\"이나 "
        "\"용도에 맞지 않는 선택\"을 찾아주세요. 예: 고가 CPU에 지나치게 저렴한 "
        "쿨러, 메인보드/RAM 등급이 서로 안 맞음, 나머지 부품 대비 필요 이상으로 "
        "비싼 케이스, 특정 게임이 L3 캐시나 코어 수에 민감해서 그 CPU/메인보드 "
        "선택이 아쉬운 경우 등. 명백한 문제만 지적하고, 애매하면 지적하지 마세요.\n\n"
        "각 지적마다 \"excessive\"(이 부품이 실제 필요한 용도/사양 대비 지나치게 "
        "과한 상태인가)를 true/false로 표시하세요 — 예를 들어 문서작업용 PC에 "
        "최상위 CPU를 쓴 경우는 excessive=true, 단순히 등급이 서로 안 맞아서 "
        "한쪽을 올리면 좋은 경우는 excessive=false입니다.\n\n"
        "각 지적마다 \"severity\"도 critical 또는 advisory로 표시하세요:\n"
        "- critical: 이 조합을 그대로 쓰면 주요 부품(CPU/GPU)의 성능을 실제로 "
        "못 뽑아내거나 안정성에 문제가 생기는 수준(예: 고성능 CPU에 전원부가 "
        "부실한 보급형 메인보드, CPU 발열을 감당 못 하는 저가 쿨러)\n"
        "- advisory: 더 좋게 만들 수는 있지만 지금 그대로 써도 구동에는 지장 "
        "없는 수준(예: RAM 속도가 이상적이진 않음, GPU를 한 단계 더 올리면 좋음)\n\n"
        f"[견적]\n{parts_desc}\n\n[구동 게임] {game_titles}\n[PC 용도] {usage_titles}\n\n"
        "반드시 아래 JSON 형식으로만 답하세요(설명 문장 없이):\n"
        '{"issues": [{"category": "cpu|gpu|motherboard|ram|storage|psu|cooler|case", '
        '"excessive": true|false, "severity": "critical|advisory", "description": "한국어 한 문장 설명"}]}\n'
        "문제가 없으면 issues를 빈 배열로 주세요."
    )
    text = gemini_client.generate(prompt, temperature=0.3, max_output_tokens=800, json_output=True)
    if not text:
        return None

    try:
        parsed = json.loads(text)
        issues = parsed.get("issues", [])
        return [
            {**issue, "excessive": bool(issue.get("excessive", False)),
             "severity": issue.get("severity") if issue.get("severity") in ("critical", "advisory") else "advisory"}
            for issue in issues
            if issue.get("category") in _REVIEW_CATEGORIES
        ]
    except (json.JSONDecodeError, AttributeError) as exc:
        logger.warning("Gemini 검수 응답 파싱 실패: %s / 원문: %s", exc, text[:200])
        return None


def generate_build_explanation(parts_dict: dict, budget_krw: int, fps_summary: list[dict]) -> str:
    """
    [신설, 2026.07 — 그동안 빠져있던 함수] 3.1 ③/기능6: 최종 확정된 견적 전체를
    한두 문장으로 요약 설명한다. BuildFinalizeView(최종 확정)가 이 함수를 호출하고
    있었는데 실제로는 구현이 없어서 "최종 확정"을 누르면 항상 500 에러가 났다
    (AI 종합 검수 기능을 테스트하다가 우연히 발견 — 이번 세션과는 별개의 오래된
    버그). generate_upgrade_explanation(업그레이드 "단계" 하나를 설명)과는 다르게,
    이건 "완성된 견적 전체"를 설명하는 함수다.
    """
    parts_desc = ", ".join(
        f"{cat}: {part.name}" for cat, part in parts_dict.items() if part is not None
    )
    total_price = sum((p.price_krw or 0) for p in parts_dict.values() if p is not None)
    fps_desc = ""
    if fps_summary:
        fps_lines = ", ".join(f"{f['game']} {f['estimated_fps']}fps" for f in fps_summary if f.get("game"))
        if fps_lines:
            fps_desc = f"\n예상 프레임: {fps_lines}"

    prompt = (
        "당신은 완성된 PC 견적을 사용자에게 자연스러운 한국어 두세 문장으로 "
        "요약 설명하는 어시스턴트입니다. 예산 대비 구성이 어떤지, 어떤 용도에 "
        "적합한지 위주로 설명하세요.\n\n"
        f"[견적] {parts_desc}\n[총액] {total_price:,}원 / [예산] {budget_krw:,}원{fps_desc}"
    )
    text = gemini_client.generate(prompt, temperature=0.7, max_output_tokens=300)
    if text:
        return text.strip()

    logger.warning("Gemini 최종 견적 해설 생성 실패, 기본 문구로 폴백")
    return f"총 {total_price:,}원(예산 {budget_krw:,}원)으로 구성된 견적입니다: {parts_desc}"


def generate_upgrade_explanation(step_type: str, changes: list[dict], fps_context: dict | None = None) -> str:
    """
    기능6 확정 사항: 4.2(예산 타협)·5.1/5.2(사양 업/다운그레이드) 결과를
    자연어 문장으로 설명한다.

    step_type: "negotiate" | "frame" | "capacity" 등 (BuildSnapshot.StepType 참고)
    changes: [{"changed_part": "cpu", "from": "...", "to": "..."}, ...] 형태

    fps_context: [신설, 2026.07 실사용자 요청] GPU 업그레이드(5.1)처럼 실제 FPS
    개선폭 수치가 있는 경우, {"fps_before": int, "fps_after": int, "improvement_pct": float,
    "monitor_refresh_rate_hz": int} 형태로 넘기면 해설에 구체적인 수치가 반영된다.
    예전엔 "gpu: A → B"라는 부품명 변경 사실만 프롬프트에 들어가서, AI 해설도
    "GPU를 업그레이드했습니다"처럼 일반적인 문구만 나왔다.
    """
    if not changes:
        return "이번 단계에서는 변경된 부품이 없습니다."

    parts_desc = ", ".join(f"{c.get('changed_part')}: {c.get('from')} → {c.get('to')}" for c in changes)
    fps_desc = ""
    if fps_context:
        fps_desc = (
            f"\n예상 프레임(FPS) 변화: {fps_context.get('fps_before')} → {fps_context.get('fps_after')} "
            f"(개선폭 {fps_context.get('improvement_pct')}%)"
        )
        if fps_context.get("monitor_refresh_rate_hz"):
            fps_desc += f"\n선택한 모니터 주사율: {fps_context['monitor_refresh_rate_hz']}Hz"
    prompt = (
        "당신은 PC 견적 변경 사항을 사용자에게 설명하는 어시스턴트입니다. "
        "아래 변경 내역을 자연스러운 한국어 한두 문장으로 설명하세요. "
        "FPS 변화 수치가 주어졌다면 그 구체적인 수치(before→after, 개선폭 %)를 반드시 언급하세요.\n\n"
        f"단계: {step_type}\n변경 내역: {parts_desc}{fps_desc}"
    )
    text = gemini_client.generate(prompt, temperature=0.7, max_output_tokens=300)
    if text:
        return text.strip()

    logger.warning("Gemini 업그레이드 해설 생성 실패, 기본 문구로 폴백")
    if fps_context:
        return (
            f"[{step_type}] {parts_desc} — 예상 FPS가 {fps_context.get('fps_before')}에서 "
            f"{fps_context.get('fps_after')}로(개선폭 {fps_context.get('improvement_pct')}%) 향상됩니다."
        )
    return f"[{step_type}] 다음과 같이 조정했습니다: {parts_desc}"


def advise_ram_cooler_clearance(ram, cooler) -> str | None:
    """
    트랙A 조건10(RAM 히트싱크 ↔ 공랭 쿨러 하단 간섭) 보조 판단(기획서 v3.0 확정).

    *** 중요: RAM 히트싱크 높이/쿨러 RAM 클리어런스는 BuildCores 스키마에 아예
    없는 필드라서, track_a.check_ram_cooler_clearance는 데이터가 없으면 "통과"로
    관대하게 처리한다(apps/builds/services/track_a.py 참고, 확정 사항). 이 함수는
    그 데이터 공백을 메우려는 게 아니라, 그런 경우에 한해 Gemini로 참고용 경고
    문구 하나만 만든다 — 실제 호환성 판정(트랙A)에는 전혀 관여하지 않으며, 트랙A
    모듈은 여전히 AI를 쓰지 않는 결정론적 필터로 남는다. ***

    실패(클라이언트 없음/API 오류) 시 None을 반환하며, 호출부는 경고 문구 없이
    그대로 진행한다(참고 정보일 뿐 필수 기능이 아니므로 재시도하지 않는다).
    """
    prompt = (
        "당신은 PC 조립 호환성을 참고 조언해주는 어시스턴트입니다. 정확한 치수 데이터가 "
        "없는 상태에서, 아래 공랭 쿨러와 RAM 제품의 일반적으로 알려진 특성을 근거로 "
        "RAM 히트싱크가 쿨러 하단부와 물리적으로 부딪힐 가능성이 있는지 한두 문장으로만 "
        "참고 의견을 주세요. 확정 판정이 아니라 참고용 경고임을 분명히 하고, 확실하지 "
        "않으면 '실제 장착 전 직접 확인을 권장합니다' 수준으로 보수적으로 답하세요.\n\n"
        f"쿨러: {cooler.name}(공랭"
        + (f", 높이 {cooler.height_mm}mm" if cooler.height_mm is not None else "")
        + f")\nRAM: {ram.name}\n\n"
        "한국어로, 한두 문장으로만 답하세요."
    )
    text = gemini_client.generate(prompt, temperature=0.3, max_output_tokens=200)
    if text:
        return text.strip()

    logger.info("Gemini RAM/쿨러 간섭 보조 판단 실패 — 경고 문구 없이 진행(참고 정보이므로 무시 가능)")
    return None


def parse_text_to_build(raw_text: str) -> dict:
    """
    기능7(SFR-007, 후순위): 비정형 텍스트 → 부품 엔티티 파싱
    3.1 ② 설계를 따른다. (temperature 0, 800 tokens, 결정론적 출력)
    """
    prompt = (
        "다음은 사용자가 커뮤니티 등에서 붙여넣은 비정형 PC 견적 텍스트입니다. "
        "CPU, 메인보드, GPU, RAM, PSU, 케이스, SSD 각각의 제품명을 추출하세요. "
        "확신이 없는 항목은 null로 응답하세요.\n\n"
        f"텍스트:\n{raw_text}\n\n"
        '다음 JSON 형식으로만 응답하세요:\n'
        '{"cpu": "...", "motherboard": "...", "gpu": "...", "ram": "...", "psu": "...", "case": "...", "ssd": "..."}'
    )
    raw = gemini_client.generate(prompt, temperature=0, max_output_tokens=800, json_output=True)
    if not raw:
        logger.warning("Gemini 텍스트 파싱 실패(연결 안 됨 또는 오류)")
        return {"parsed": {}, "requires_confirmation": []}

    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        logger.warning("Gemini 텍스트 파싱 응답 JSON 파싱 실패")
        return {"parsed": {}, "requires_confirmation": []}

    requires_confirmation = [key for key, value in parsed.items() if not value]
    return {"parsed": parsed, "requires_confirmation": requires_confirmation}


# ---------------------------------------------------------------------------
# [신설] 다나와 카테고리 목록 페이지 수집 — 카탈로그를 처음부터 새로 구축할 때 사용.
#
# 배경: BuildCores OpenDB는 해외 부품이 많이 섞여 있어 "국내에서 정상 판매되는
# 부품만" 채우려는 목적에 안 맞는다. 다나와 카테고리 목록(예: "PC 주요구성 >
# CPU")은 국내 유통 상품만 나오므로, 이름을 몰라도 카테고리 하나로 그 안의
# 모든 상품을 순회할 수 있다.
#
# *** 검증 현황(2026.07, 실사용자가 Network 탭 캡처로 확인) ***
#   - 요청 방식: POST https://shop.danawa.com/main/?controller=goods&methods=getBillingInternalProductList
#   - 페이지네이션은 URL 파라미터가 아니라 폼 데이터의 page 값(자바스크립트 AJAX)
#   - CPU 카테고리는 실제 응답 HTML로 구조까지 확인됨(상품 li, 스펙 li, 가격, 상품ID)
#   - GPU/RAM/메인보드 등 다른 카테고리는 파라미터 값(categorySeq 등)은 페이지
#     소스의 카테고리 메뉴 JSON에서 확인했지만, 실제 응답의 스펙 표기 형식은
#     아직 실측하지 못했다 — 카테고리별 스펙 파서(_parse_cpu_spec_tokens 등)는
#     CPU만 구현하고 나머지는 TODO로 남겨둔다.
# ***
# ---------------------------------------------------------------------------

DANAWA_CATEGORY_LIST_URL = "https://shop.danawa.com/main/?controller=goods&methods=getBillingInternalProductList"

# 카테고리 -> (category1/category2/categorySeq1/categorySeq2/serviceSectionSeq)
# 값 출처: 카테고리 목록 페이지에 내장된 settingCategory(...) JSON(2026.07 실측).
DANAWA_CATEGORY_PARAMS = {
    "cpu": {"category1": 100, "category2": 594, "categorySeq1": 861, "categorySeq2": 873, "serviceSectionSeq": 594},
    "motherboard": {"category1": 100, "category2": 595, "categorySeq1": 861, "categorySeq2": 875, "serviceSectionSeq": 595},
    "ram": {"category1": 100, "category2": 596, "categorySeq1": 861, "categorySeq2": 874, "serviceSectionSeq": 596},
    "gpu": {"category1": 100, "category2": 597, "categorySeq1": 861, "categorySeq2": 876, "serviceSectionSeq": 597},
    "ssd": {"category1": 100, "category2": 604, "categorySeq1": 861, "categorySeq2": 32617, "serviceSectionSeq": 604},
    "hdd": {"category1": 100, "category2": 598, "categorySeq1": 861, "categorySeq2": 877, "serviceSectionSeq": 598},
    "case": {"category1": 100, "category2": 600, "categorySeq1": 861, "categorySeq2": 879, "serviceSectionSeq": 600},
    "psu": {"category1": 100, "category2": 601, "categorySeq1": 861, "categorySeq2": 880, "serviceSectionSeq": 601},
    # *** 확정(2026.07, 실사용자가 브라우저 개발자도구로 직접 찾아준 값): 다나와
    # "쿨러" 카테고리는 CPU쿨러/VGA쿨러/써멀컴파운드/방열판/시스템쿨러/M.2 SSD쿨러
    # 등 17종을 다 묶어서 보여준다 — 그동안 이걸 전부 긁어와서 사후에 키워드·높이로
    # 걸러내고 있었는데(케이스팬·써멀그리스가 대량으로 "냉각방식 파싱 실패"로
    # 잡히던 이유), "제품 종류" 체크박스에서 "CPU 쿨러"만 선택했을 때의 실제 요청
    # 파라미터(attribute[]=887|687|4015|S)를 그대로 넣어서 처음부터 CPU 쿨러만
    # 요청하도록 바꿨다. 사후 필터링(키워드/높이 검사)은 그래도 안전망으로 남겨둔다. ***
    "cooler": {
        "category1": 100, "category2": 609, "categorySeq1": 862, "categorySeq2": 887, "serviceSectionSeq": 609,
        "extra_form_data": {"attribute[]": "887|687|4015|S"},
    },
}


def fetch_danawa_category_page(category: str, page: int = 1, limit: int = 90) -> dict | None:
    """
    카테고리 목록 페이지 한 쪽을 가져온다. 실패 시 None.

    *** 확정(2026.07, 실사용자 콘솔 캡처로 검증): 이 엔드포인트는 HTML이 아니라
    JSON을 반환한다. 핵심 구조:
        {"goodsData": {"count": N, "totalCount": M, "searchList": [ {상품...}, ... ]}}
    한 상품 항목의 필드(전부 실측 확인됨):
        productSeq(다나와 고유 상품ID), goodsName(상품명), goodsPrice("290,940"
        형태의 콤마 포함 문자열), makerName("AMD"/"인텔" 등 제조사 — 직접 제공됨),
        simpleDescription("AMD(소켓AM5)|6코어|12스레드|..." 처럼 파이프(|)로
        구분된 스펙 토큰 — HTML 목록 페이지의 spec_item과 내용이 동일하다).
    응답에 goodsSearchData/provideThemeGoods 같은 부가 섹션도 있지만, 요청한
    개수·순서와 정확히 일치하는 건 goodsData.searchList뿐이라 그것만 쓴다.
    ***
    """
    params = DANAWA_CATEGORY_PARAMS.get(category)
    if not params:
        raise ValueError(f"지원하지 않는 카테고리: {category} (지원: {list(DANAWA_CATEGORY_PARAMS)})")

    form_data = {
        "marketPlaceSeq": 29,
        "page": page,
        "productListType": "LIST",
        "cartDisplayYN": "Y",
        "compareList": "",
        "registerSectionSeq": 142,
        "serviceSectionSeq": params["serviceSectionSeq"],
        "categorySeq1": params["categorySeq1"],
        "categorySeq2": params["categorySeq2"],
        "category1": params["category1"],
        "category2": params["category2"],
        "order": "1|2,2|2",  # 인기상품순
        "limit": limit,
        "searchText": "", "includeKeyword": "", "excludeKeyword": "",
        "minPrice": "", "maxPrice": "",
    }
    # *** 신설(2026.07): "cooler"처럼 카테고리 안에 이질적인 하위 제품군이 섞여있는
    # 경우, 다나와의 "제품 종류" 속성 필터를 그대로 요청에 실어서 애초에 원하는
    # 하위 종류만 받아온다(DANAWA_CATEGORY_PARAMS의 extra_form_data 참고). ***
    form_data.update(params.get("extra_form_data", {}))
    headers = {
        **_BROWSER_HEADERS,
        "X-Requested-With": "XMLHttpRequest",
        "Referer": (
            f"https://shop.danawa.com/main/?controller=goods&methods=index"
            f"&productRegisterAreaGroupSeq={params['category1']}&serviceSectionSeq={params['serviceSectionSeq']}"
        ),
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    }
    try:
        resp = requests.post(
            DANAWA_CATEGORY_LIST_URL, data=form_data, headers=headers, timeout=REQUEST_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        payload = resp.json()
    except requests.RequestException as exc:
        logger.warning("다나와 카테고리 목록 조회 실패(category=%r, page=%d): %s", category, page, exc)
        return None
    except ValueError:
        logger.warning(
            "다나와 카테고리 응답이 JSON이 아닙니다(category=%r, page=%d). 앞부분 500자: %s",
            category, page, resp.text[:500],
        )
        return None

    search_list = payload.get("goodsData", {}).get("searchList", [])
    total_count = payload.get("goodsData", {}).get("totalCount")
    logger.warning(
        "다나와 카테고리 응답 수신: category=%r page=%d 이번상품수=%d 전체=%s",
        category, page, len(search_list), total_count,
    )
    return payload


def parse_danawa_category_products(payload: dict) -> list[dict]:
    """
    fetch_danawa_category_page()가 반환한 JSON에서 상품별
    {danawa_product_seq, name, price_krw, maker_name, brand_name, spec_tokens} 목록을 뽑는다.

    maker_name(makerName)은 모기업/제조사(예: "ESSENCORE", "마이크론"), brand_name
    (brandName)은 소비자 대상 서브 브랜드(예: "KLEVV", "Crucial")다. RAM처럼 둘이
    다른 카테고리가 있어 실측으로 확인된 뒤 둘 다 뽑아두고, 카테고리별 defaults
    빌더에서 어느 쪽을 우선할지 정하게 한다.
    """
    products = []
    for item in payload.get("goodsData", {}).get("searchList", []):
        product_seq_raw = item.get("productSeq")
        if not product_seq_raw:
            continue
        try:
            product_seq = int(product_seq_raw)
        except ValueError:
            continue

        name = item.get("goodsName", "").strip()
        if not name:
            continue

        price_krw = _parse_watt(item.get("goodsPrice", "")) if item.get("goodsPrice") else None
        maker_name = item.get("makerName", "").strip()
        brand_name = item.get("brandName", "").strip()
        spec_tokens = [t for t in item.get("simpleDescription", "").split("|") if t]

        products.append({
            "danawa_product_seq": product_seq, "name": name,
            "price_krw": price_krw, "maker_name": maker_name, "brand_name": brand_name,
            "spec_tokens": spec_tokens,
        })
    return products


# --- 카테고리별 스펙 토큰 해석 ---

_SOCKET_RE = re.compile(r"^(AMD|인텔|Intel)\s*\(소켓([\w.\-]+)\)")
_CLOCK_RE = re.compile(r"([\d.]+)\s*GHz")
_TDP_RE = re.compile(r"(\d+)\s*W")


def _sum_digits(text: str) -> int | None:
    """'P6+E8코어' -> 14, '12스레드' -> 12 처럼 숫자 그룹을 전부 더한다."""
    digits = re.findall(r"\d+", text)
    return sum(int(d) for d in digits) if digits else None


# [신설, 2026.07] "P8+E16코어" 같은 인텔 하이브리드 표기에서 P코어/E코어 수를 각각 뽑는다.
# estimate_cpu_benchmark_scores가 P/E를 다른 가중치로 계산해야 해서 필요하다(_sum_digits은
# 둘을 그냥 더해버려서 "코어 수" 필드용으로는 맞지만 성능 추정용으로는 부정확함).
_PE_CORE_RE = re.compile(r"P(\d+)\+E(\d+)코어")


def parse_cpu_spec_tokens(tokens: list[str]) -> dict:
    """
    *** 검증됨(2026.07 실측: AMD 라이젠5-6세대 9600X, 인텔 코어 울트라5 시리즈2 245K 등) ***
    카테고리 목록의 spec_item 토큰에서 PartCPU 필드를 뽑는다.
    """
    result: dict = {}
    for token in tokens:
        m = _SOCKET_RE.match(token)
        if m:
            brand_raw, socket_raw = m.group(1), m.group(2)
            result["brand_name"] = "AMD" if brand_raw == "AMD" else "Intel"
            result["socket"] = socket_raw if brand_raw == "AMD" else f"LGA {socket_raw}"
            continue
        if token.endswith("코어") and "brand_name" in result and "cores" not in result:
            # 소켓 다음에 오는 코어 토큰만 취급(그 뒤에도 "코어"가 들어간 다른 토큰이 없어 안전)
            result["cores"] = _sum_digits(token)
            pe_match = _PE_CORE_RE.match(token)
            if pe_match:
                result["p_cores"] = int(pe_match.group(1))
                result["e_cores"] = int(pe_match.group(2))
        elif token.endswith("스레드"):
            result["threads"] = _sum_digits(token)
        elif token.startswith("기본 클럭"):
            c = _CLOCK_RE.search(token)
            if c:
                result["base_clock_ghz"] = float(c.group(1))
        elif token.startswith("최대 클럭"):
            c = _CLOCK_RE.search(token)
            if c:
                result["boost_clock_ghz"] = float(c.group(1))
        elif token.startswith("TDP") or token.startswith("PBP-MTP"):
            # *** 확정(2026.07): "TDP:"처럼 콜론이 바로 붙어야만 매칭되는 조건은,
            # 상세페이지 형식이 "TDP : 200W"(공백 있음)일 때 놓친다(GPU 부스트클럭과
            # 같은 종류의 버그, GTX 1060 실측으로 발견됨). 라벨 접두어만 확인하고
            # 숫자는 _TDP_RE.search로 어차피 공백 무관하게 찾으므로 안전하다. ***
            t = _TDP_RE.search(token)
            if t:
                result["tdp_w"] = int(t.group(1))
        elif "시네벤치R23(멀티)" in token:
            v = re.search(r":\s*(\d+)", token)
            if v:
                result["benchmark_score"] = int(v.group(1))
        elif "시네벤치R23(싱글)" in token and "benchmark_score" not in result:
            # 멀티 점수가 없는 상품(드묾)에 한해 싱글 점수로 폴백
            v = re.search(r":\s*(\d+)", token)
            if v:
                result["benchmark_score"] = int(v.group(1))
    return result


# TODO: parse_ram_spec_tokens / parse_motherboard_spec_tokens /
# parse_psu_spec_tokens / parse_cooler_spec_tokens / parse_case_spec_tokens
# — 실제 목록 페이지 응답을 확인한 뒤 CPU와 같은 방식으로 추가할 것.
# GPU/케이스/PSU는 length_mm/max_gpu_length_mm 등 NOT NULL 필드가 있어,
# 목록 페이지에 해당 값이 없으면 상세페이지(_fetch_danawa_spec)와 조합해야 할 수 있다.


def parse_gpu_spec_tokens(tokens: list[str]) -> dict:
    """
    *** 검증됨(2026.07 실측: MSI RTX 5060 벤투스, PALIT RTX 5060 Ti, MSI RTX 5070) ***
    카테고리 목록의 simpleDescription 토큰(다나와 상세페이지 "상세 스펙"과 동일한
    표기 — 가로(길이):197mm, 550W 이상 등)에서 PartGPU 필드를 뽑는다.
    기존에 검증해둔 _DANAWA_SPEC_EXTRACTORS["gpu"]를 그대로 재사용한다
    (목록 페이지의 "|" 구분 토큰과 상세페이지 "/" 구분 토큰이 항목별 표기는 동일함).

    stream_processor_count/boost_clock_mhz는 GPU 목록에 벤치마크 점수가 아예
    없어서(2026.07 확인) estimate_gpu_benchmark_scores로 추정 점수를 계산할
    근거 데이터로 같이 뽑아둔다. 실측 토큰 예: "스트림 프로세서:3840",
    "부스트클럭:2527MHz".
    """
    result: dict = {}
    for field_name, extractor in _DANAWA_SPEC_EXTRACTORS["gpu"]:
        value = extractor(tokens)
        if value is not None:
            result[field_name] = value

    for token in tokens:
        if ":" not in token:
            continue
        label, _, value = token.partition(":")
        label = label.strip()
        value = value.strip()  # *** 확정(2026.07): 이게 바로 그 버그다 — "부스트클럭 : 1759MHz"처럼
        # 콜론에 공백이 붙으면 value가 " 1759MHz"(앞 공백 포함)가 되는데, re.match는 문자열
        # 맨 앞부터 매칭해서 공백 때문에 항상 실패했다(GTX 1060 실측으로 확인됨). ***
        # *** 확정(2026.07): AMD는 "스트림 프로세서"로 표기하지만, NVIDIA는 카드에 따라
        # "쿠다 코어"/"쿠다 프로세서"로만 표기하고 "스트림 프로세서"가 아예 없는 경우가
        # 있다(실사용자가 GTX 1060 참고점수 계산 실패로 발견) — 두 라벨 다 받는다. ***
        if "스트림 프로세서" in label or "쿠다 코어" in label or "쿠다 프로세서" in label:
            sp = _parse_mm(value)  # 순수 정수 파싱 재사용(단위 없는 개수도 처리됨)
            if sp is not None:
                result.setdefault("stream_processor_count", sp)
        elif "부스트" in label and "클럭" in label:
            # "부스트클럭"/"부스트 클럭" 둘 다 대응(붙여쓰기 차이)
            c = re.match(r"(\d+)\s*MHz?", value, re.IGNORECASE)
            if c:
                result["boost_clock_mhz"] = int(c.group(1))  # 부스트클럭은 코어클럭보다 항상 우선(덮어씀)
        elif "클럭" in label and "메모리" not in label and "boost_clock_mhz" not in result:
            # *** 확정(2026.07): GTX 1060/RX 580처럼 오래된 카드는 "부스트클럭" 라벨이
            # 아예 없이 "코어클럭"/"베이스클럭"만 있는 페이지가 있었다(실측 확인됨).
            # 부스트클럭이 없을 때만 폴백으로 쓴다(위에서 setdefault가 아니라 나중에
            # 진짜 부스트클럭 토큰이 나오면 그걸로 덮어써야 하므로 매번 조건을 다시 확인).
            c = re.match(r"(\d+)\s*MHz?", value, re.IGNORECASE)
            if c:
                result["boost_clock_mhz"] = int(c.group(1))
    return result


_VRAM_RE = re.compile(r"(\d+)\s*GB")
_NVIDIA_NAME_RE = re.compile(r"\bRTX\b|\bGTX\b|지포스|GeForce", re.IGNORECASE)
_AMD_GPU_NAME_RE = re.compile(r"\bRX\b|라데온|Radeon", re.IGNORECASE)


def infer_gpu_chipset_brand(name: str) -> str | None:
    """
    *** 검증됨: GPU는 makerName이 칩 제조사가 아니라 보드 파트너(MSI/PALIT 등)라서,
    칩 제조사(NVIDIA/AMD)는 상품명에서 별도로 추론해야 한다. ***
    """
    if _NVIDIA_NAME_RE.search(name):
        return "nvidia"
    if _AMD_GPU_NAME_RE.search(name):
        return "amd"
    return None


def parse_gpu_vram_gb(name: str) -> int | None:
    """VRAM 용량은 목록 페이지 스펙 토큰에 없고 상품명에만 있다(예: "... 8GB")."""
    m = _VRAM_RE.search(name)
    return int(m.group(1)) if m else None


# ---------------------------------------------------------------------------
# [신설] 제조사 이름(한글/영문 표기가 뒤섞임) -> Manufacturer.name_normalized 키.
# CPU(AMD/인텔)나 GPU(MSI 등)는 그냥 소문자 변환만으로 충분했지만, RAM에서
# "삼성전자"/"마이크론"처럼 정규화 키(samsung/micron)와 전혀 다른 한글 표기가
# 나오는 게 실측으로 확인돼 별도 별칭 테이블이 필요해졌다. 카테고리 상관없이
# 공용으로 쓴다 — 새 카테고리에서 처음 보는 표기가 나오면 이 테이블에 추가할 것.
# ---------------------------------------------------------------------------
_MANUFACTURER_ALIASES = {
    "amd": "amd", "인텔": "intel", "intel": "intel",
    "msi": "msi", "asus": "asus", "asrock": "asrock",
    "기가바이트": "gigabyte", "gigabyte": "gigabyte",
    "palit": "palit", "조텍": "zotac", "zotac": "zotac",
    "갤럭시": "galax", "galax": "galax", "이엠텍": "emtek",
    "삼성전자": "samsung", "samsung": "samsung",
    "sk하이닉스": "sk_hynix", "sk hynix": "sk_hynix",
    "마이크론": "micron", "micron": "micron", "crucial": "micron",  # Crucial은 Micron의 소비자용 브랜드
    "corsair": "corsair", "g.skill": "gskill", "gskill": "gskill",
    "kingston": "kingston", "teamgroup": "teamgroup", "team group": "teamgroup",
    "essencore": "essencore", "klevv": "klevv",  # KLEVV는 ESSENCORE의 리테일 브랜드라 별도로 시딩 권장
    "쿨러마스터": "coolermaster", "coolermaster": "coolermaster", "cooler master": "coolermaster",
    "마이크로닉스": "micronics", "micronics": "micronics",
    "darkflash": "darkflash", "앱코": "abko", "abko": "abko",
    "daven": "daven", "3rsys": "3rsys",
    "pccooler": "pccooler", "deepcool": "deepcool",
}


def resolve_manufacturer_key(raw_name: str) -> str | None:
    """다나와 makerName/brandName 원문(한글·영문 혼재)을 Manufacturer.name_normalized 키로 변환."""
    if not raw_name:
        return None
    return _MANUFACTURER_ALIASES.get(raw_name.strip().lower())


_RAM_CAPACITY_RE = re.compile(r"\((\d+)\s*GB")


def parse_ram_capacity_gb(name: str) -> int | None:
    """
    *** 검증됨(2026.07 실측) *** 용량은 목록 스펙 토큰에 없고 상품명 괄호 안에만
    있다. "(32GB(16Gx2))"처럼 키트 표기가 중첩된 경우도 바깥쪽 총 용량(32)만
    취한다(정규식이 여는 괄호 바로 뒤 숫자만 잡으므로 안쪽 "16Gx2"는 무시됨).
    """
    m = _RAM_CAPACITY_RE.search(name)
    return int(m.group(1)) if m else None


def parse_ram_spec_tokens(tokens: list[str]) -> dict:
    """
    *** 검증됨(2026.07 실측: Micron Crucial DDR4-3200, TeamGroup DDR5-5600,
    삼성전자 DDR4-3200, ESSENCORE KLEVV DDR5-5600/6000) ***
    예: "데스크탑용|DDR5|5600MHz (PC5-44800)|램타이밍:CL46-46-46-90|1.10V|
         램개수:1개|온다이ECC|히트싱크:미포함|높이:32mm"
    """
    result: dict = {}
    for token in tokens:
        if token in ("DDR4", "DDR5"):
            result["ddr_type"] = token
        elif token.endswith("MHz") or "MHz (" in token:
            m = re.match(r"(\d+)\s*MHz", token)
            if m:
                result["speed_mhz"] = int(m.group(1))
        elif token.startswith("높이:") or token.startswith("높이 "):
            h = _parse_mm(token)
            if h is not None:
                result["heatsink_height_mm"] = h
    return result


_FORM_FACTOR_TOKEN_RE = re.compile(r"^(E-ATX|M-ATX|Micro-ATX|Mini-ITX|ITX|ATX)\b")


def parse_motherboard_spec_tokens(tokens: list[str]) -> dict:
    """
    *** 검증됨(2026.07 실측: ASUS PRIME H610M-K D4, MSI A520M-A PRO,
    MSI MAG B850M/B860M 박격포, GIGABYTE B650M K) ***
    예: "인텔 H610|인텔(소켓1700)|DDR4|VGA 연결:PCIe4.0 x16|M-ATX (23.4x20.3cm)|..."
    소켓 파싱은 CPU와 동일한 _SOCKET_RE를 재사용한다(다나와가 카테고리 상관없이
    "AMD(소켓AM5)"/"인텔(소켓1700)" 표기를 그대로 쓰는 걸 실측으로 확인함).
    """
    result: dict = {}
    for token in tokens:
        m = _SOCKET_RE.match(token)
        if m:
            brand_raw, socket_raw = m.group(1), m.group(2)
            result["socket"] = socket_raw if brand_raw == "AMD" else f"LGA {socket_raw}"
            continue
        if token in ("DDR4", "DDR5") and "ram_type" not in result:
            result["ram_type"] = token
            continue
        fm = _FORM_FACTOR_TOKEN_RE.match(token)
        if fm and "form_factor" not in result:
            raw = fm.group(1)
            if raw == "ATX":
                result["form_factor"] = "ATX"
            elif raw in ("M-ATX", "Micro-ATX"):
                result["form_factor"] = "M-ATX"
            elif raw in ("Mini-ITX", "ITX"):
                result["form_factor"] = "ITX"
    return result


def parse_psu_spec_tokens(tokens: list[str]) -> dict:
    """
    *** 검증됨(2026.07 실측: 쿨러마스터 MWE GOLD 750 V3, 마이크로닉스 Classic II
    600/700/850W) *** 예: "ATX 파워|750W|80 PLUS 골드|...|깊이:140mm|..."
    상세페이지에서 이미 검증해둔 _DANAWA_SPEC_EXTRACTORS["psu"]를 그대로
    재사용한다(목록의 "|" 구분 토큰과 상세페이지 "/" 구분 토큰이 표기 동일).
    폼팩터("ATX 파워"/"SFX 파워")는 목록에서 새로 확인돼 추가한다.
    """
    result: dict = {}
    for field_name, extractor in _DANAWA_SPEC_EXTRACTORS["psu"]:
        value = extractor(tokens)
        if value is not None:
            result[field_name] = value
    for token in tokens:
        if "파워" in token:
            if token.startswith("ATX"):
                result["form_factor"] = "ATX"
            elif token.startswith("SFX"):
                result["form_factor"] = "SFX"
    return result


_CASE_FORM_FACTOR_ALIASES = {
    "ATX": "ATX", "M-ATX": "M-ATX", "Micro-ATX": "M-ATX",
    "M-ITX": "ITX", "Mini-ITX": "ITX", "ITX": "ITX", "E-ATX": "E-ATX",
}
_CASE_TOWER_SIZE_TOKENS = ("미니타워", "미들타워", "빅타워", "풀타워")


def parse_case_spec_tokens(tokens: list[str]) -> dict:
    """
    *** 검증됨(2026.07 실측: darkFlash DS900/DPF70, MSI MAG PANO M100R,
    앱코 U30 마린, DAVEN D7 Mesh, 3RSYS L600 Quiet) ***
    예: "ATX 케이스|지원보드규격:ATX,M-ATX,M-ITX|VGA 길이:425mm|CPU쿨러 높이:170mm|
         미들타워|...|파워 장착 길이:260mm|...|LED 색상:ARGB|..."
    supported_radiator_sizes_mm(조건9)은 목록 스펙에 라디에이터 지원 여부가 직접
    나오지 않아 여기서는 채우지 않는다(빈 리스트로 남음, NOT NULL 아니라 저장은 됨)
    — 필요하면 상세페이지나 BuildCores로 보완할 것.
    """
    result: dict = {}
    for token in tokens:
        if ":" not in token:
            if token in _CASE_TOWER_SIZE_TOKENS:
                result.setdefault("placement_tags", []).append(token)
            continue
        label, _, value = token.partition(":")
        value = value.strip()
        if "지원보드규격" in label:
            factors = []
            for raw in value.split(","):
                raw = raw.split(" (")[0].strip()
                mapped = _CASE_FORM_FACTOR_ALIASES.get(raw)
                if mapped and mapped not in factors:
                    factors.append(mapped)
            if factors:
                result["supported_form_factors"] = factors
        elif "VGA 길이" in label:
            v = _parse_mm(value)
            if v is not None:
                result["max_gpu_length_mm"] = v
        elif "CPU쿨러 높이" in label:
            v = _parse_mm(value)
            if v is not None:
                result["max_cooler_height_mm"] = v
        elif "파워 장착 길이" in label:
            v = _parse_mm(value)
            if v is not None:
                result["max_psu_length_mm"] = v
        elif "LED 색상" in label:
            result["has_rgb_panel"] = True
    return result


_LGA_SOCKET_RE = re.compile(r"^LGA(\d.*)$", re.IGNORECASE)


def _normalize_cooler_socket(raw: str) -> str:
    raw = raw.strip()
    m = _LGA_SOCKET_RE.match(raw)
    if m:
        return f"LGA {m.group(1)}"
    return raw


def parse_cooler_spec_tokens(tokens: list[str]) -> dict:
    """
    *** 검증됨(2026.07 실측: MSI MAG 코어리퀴드 A13 240, darkFlash NEBULA
    DN-360D, PCCOOLER PALADIN EX400S/CPS RT620 PRO, DEEPCOOL AG400/AG620 G2) ***
    수랭 radiator_size_mm은 "라디에이터"(열 수) × "팬 크기"로 계산한다(상세페이지
    검증 때와 동일 — 실제 상품명 "A13 **240**", "DN-**360**D"와 계산값이 정확히
    일치함을 확인했다). 공랭 height_mm은 "높이:157mm" 형태로 목록에 직접 있다
    (상세페이지에서는 미검증이었던 부분이 이번에 실측으로 확정됨).
    """
    result: dict = {}
    if "수랭" in tokens:
        result["cooling_type"] = "수랭"
    elif "공랭" in tokens:
        result["cooling_type"] = "공랭"

    sockets: list[str] = []
    fin_count = fan_size = None
    for token in tokens:
        if token == "RGB":
            result["has_rgb"] = True
        elif token == "non-LED":
            result["has_rgb"] = False
        elif ":" in token:
            label, _, value = token.partition(":")
            label = label.strip()
            value = value.strip()
            if "인텔 소켓" in label or "AMD 소켓" in label:
                sockets.extend(_normalize_cooler_socket(s) for s in value.split(","))
            elif label == "라디에이터":
                m = _RADIATOR_ROW_RE.search(value)
                if m:
                    fin_count = int(m.group(1))
            elif "팬 크기" in label:
                fs = _parse_mm(value)
                if fs is not None:
                    fan_size = fs
            elif label == "높이":
                h = _parse_mm(value)
                if h is not None:
                    result["height_mm"] = h

    if sockets:
        result["supported_sockets"] = sockets
    if fin_count and fan_size:
        result["radiator_size_mm"] = fin_count * fan_size
    return result


_STORAGE_CAPACITY_RE = re.compile(r"\((\d+)\s*(TB|GB)")


def parse_storage_capacity_gb(name: str) -> int | None:
    """
    *** 검증됨(2026.07 실측: SSD/HDD 둘 다) *** 용량은 스펙 토큰이 아니라
    상품명 괄호 안에 있다(예: "(1TB)", "(8TB, ST8000DM004)" — 괄호가 바로
    안 닫히고 모델명이 이어붙는 HDD 표기도 있어 정규식이 괄호 여는 부분만 본다).
    TB는 1024GB로 환산한다(코드베이스의 다른 용량 임계값들과 단위를 맞추기 위함).
    """
    m = _STORAGE_CAPACITY_RE.search(name)
    if not m:
        return None
    value, unit = int(m.group(1)), m.group(2)
    return value * 1024 if unit == "TB" else value


def parse_ssd_spec_tokens(tokens: list[str]) -> dict:
    """*** 검증됨(2026.07 실측: MSI SPATIUM M480 PRO, 삼성전자 990 EVO Plus/PRO,
    SK하이닉스 Platinum P41, ESSENCORE KLEVV CRAS C910G — 전부 M.2 NVMe) ***"""
    result: dict = {}
    if any(t.startswith("PCIe") or t.startswith("M.2") for t in tokens):
        result["interface"] = "NVMe"
    elif any("SATA" in t for t in tokens):
        result["interface"] = "SATA"
    return result


def parse_hdd_spec_tokens(tokens: list[str]) -> dict:
    """*** 검증됨(2026.07 실측: Seagate BarraCuda, Western Digital WD Blue) ***"""
    result: dict = {}
    if any("SATA" in t for t in tokens):
        result["interface"] = "SATA"
    return result


# [신설, 2026.07] 단건 다나와 상세페이지 검색(_fetch_danawa_spec)에서 재사용할
# 카테고리별 전체-딕셔너리 파서. 카테고리 목록 대량 수집용으로 만든 파서를
# 그대로 쓴다(토큰 표기 자체는 목록/상세 페이지가 동일함을 실측으로 확인함).
_DANAWA_SINGLE_ITEM_TOKEN_PARSERS = {
    "cpu": parse_cpu_spec_tokens,
    "ram": parse_ram_spec_tokens,
    "motherboard": parse_motherboard_spec_tokens,
    "storage": lambda tokens: {},  # capacity_gb는 _fetch_danawa_spec에서 상품명으로 별도 처리
    # [신설] 단건 GPU 검색(단종 부품 스크래핑, 게임 요구사양 대체매칭용)에서도
    # 스트림프로세서/부스트클럭을 뽑아야 estimate_gpu_score를 쓸 수 있다.
    # length_mm/recommended_psu_w는 이미 _DANAWA_SPEC_EXTRACTORS["gpu"]가 채우므로
    # 여기서는 겹치지 않는 필드만 추가한다(result.setdefault라 어차피 안 겹침).
    "gpu": parse_gpu_spec_tokens,
}
