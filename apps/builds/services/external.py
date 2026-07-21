"""
외부 API 연동 어댑터 (가격 소스 체인, Gemini)
근거: API명세서.md, 3장/3.1(Gemini 호출 설계), 기능4

*** 확정(2026.07): 가격 소스는 네이버쇼핑(주 소스) → 다나와(스크래핑, 최후 폴백) 2단계뿐이다. ***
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
# 기능4: 가격 조회 체인 (SFR-004, 10.1 확정 순서, 5차 개정)
# 네이버쇼핑(주 소스) → 다나와(스크래핑, 최후 폴백) — 2단계로 확정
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


_PRICE_FETCHERS = {
    "naver_shopping": _fetch_naver_shopping,
    "danawa": _fetch_danawa,
}


# ---------------------------------------------------------------------------
# 기능5.3 스펙/치수: BuildCores → 네이버쇼핑/다나와/MediaWiki
# ---------------------------------------------------------------------------
def fetch_spec_with_fallback(part_name: str) -> tuple[dict | None, str | None]:
    """TODO(SIR-004): BuildCores OpenDB 우선, 없으면 네이버쇼핑 또는 다나와/MediaWiki로 보완"""
    logger.debug("스펙 조회는 아직 미구현: %s", part_name)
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
    # *** 확정(2026.07): 예전 공식(combined_score // 100)은 점수가 100~210이던
    # 초기 seed 데이터 기준으로 짜여 있었다. 지금은 실제 PassMark 점수(수만 단위)를
    # 쓰다 보니 이 공식이 거의 항상 상한선(240)에 붙어버려서, 업그레이드 전후
    # FPS가 둘 다 240으로 나와 "개선폭 0%"로 계산되는 사고가 있었다(그래서
    # 모니터 주사율을 뭘 골라도 매번 "개선폭 10% 미만"이라 GPU 업그레이드가
    # 전혀 안 됐다). GPU 비중을 높이고 실제 PassMark 스케일에 맞게 나눗수를
    # 다시 잡았다(게이밍 FPS는 GPU 의존도가 훨씬 크므로 GPU 가중치를 더 둔다). ***
    combined_score = round((gpu.benchmark_score or 0) / 150 + (cpu.benchmark_score or 0) / 3000)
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


def generate_build_explanation(parts_dict: dict, budget_krw: int, fps_summary: list[dict]) -> str:
    """3.1 ③ 견적 해설 생성 설계를 따른다. (temperature 0.7, 300 tokens, 실패 시 생략)"""
    parts_desc = ", ".join(
        f"{key}: {part.name}" for key, part in (parts_dict or {}).items() if part and hasattr(part, "name")
    )
    fps_desc = ", ".join(
        f"{f.get('game')} {f.get('estimated_fps')}fps" for f in (fps_summary or []) if f.get("game")
    )
    prompt = (
        "당신은 초보자에게 PC 견적을 설명하는 어시스턴트입니다. "
        "아래 견적을 150자 내외로 친근하게 설명하세요.\n\n"
        f"예산: {budget_krw:,}원\n부품: {parts_desc}\n예상 성능: {fps_desc}"
    )
    text = gemini_client.generate(prompt, temperature=0.7, max_output_tokens=300)
    if text:
        return text.strip()

    logger.warning("Gemini 견적 해설 생성 실패, 생략(필수 기능이 아니므로 재시도 없이 기본 문구 사용)")
    return "이 조합은 입력하신 예산과 게임 요구사양을 기준으로 자동 구성된 견적입니다."


def generate_upgrade_explanation(step_type: str, changes: list[dict]) -> str:
    """
    기능6 확정 사항: 4.2(예산 타협)·5.1/5.2(사양 업/다운그레이드) 결과를
    자연어 문장으로 설명한다.

    step_type: "negotiate" | "frame" | "capacity" 등 (BuildSnapshot.StepType 참고)
    changes: [{"changed_part": "cpu", "from": "...", "to": "..."}, ...] 형태
    """
    if not changes:
        return "이번 단계에서는 변경된 부품이 없습니다."

    parts_desc = ", ".join(f"{c.get('changed_part')}: {c.get('from')} → {c.get('to')}" for c in changes)
    prompt = (
        "당신은 PC 견적 변경 사항을 사용자에게 설명하는 어시스턴트입니다. "
        "아래 변경 내역을 자연스러운 한국어 한두 문장으로 설명하세요.\n\n"
        f"단계: {step_type}\n변경 내역: {parts_desc}"
    )
    text = gemini_client.generate(prompt, temperature=0.7, max_output_tokens=300)
    if text:
        return text.strip()

    logger.warning("Gemini 업그레이드 해설 생성 실패, 기본 문구로 폴백")
    return f"[{step_type}] 다음과 같이 조정했습니다: {parts_desc}"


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
