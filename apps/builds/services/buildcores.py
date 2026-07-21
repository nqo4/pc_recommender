"""
BuildCores OpenDB 연동 — 단종 부품 스펙 조회
근거: 기획서 5.3(물리 치수 주 소스), 10.2(BuildCores 실제 검증 필요)

*** 2026.07.09 2차 정정 ***
https://buildcores.github.io/buildcores-render-client/ 문서를 확인한 결과, 이건
"buildcores-render-client"라는 별개 제품 — **부품 조합을 3D로 렌더링(영상/스프라이트
생성)해주는 API**였다. GET /available-parts, POST /parts 등의 응답에는 id/name/image만
있고 물리 치수도 벤치마크 점수도 없다. 즉 이 API는 우리 용도(호환성 검증, 벤치마크
매칭)와 무관하다.

지금까지 확인된 BuildCores 관련 세 갈래를 정리하면:
  1. buildcores-open-db(GitHub, /open-db/*.json) — 물리/기술 스펙 제공(코어·클럭·TDP·치수 등).
     ★ 우리가 실제로 쓸 수 있는 건 이것뿐이다. 이름 검색 API가 없어 저장소를 직접
       클론/미러링해 UUID 기반 JSON을 읽는 방식으로 접근해야 한다.
  2. buildcores.com 앱 자체(Cinebench/3DMark 벤치마크 보유 언급) — 공개 API 문서를
     아직 찾지 못했다. 접근 가능한지 자체가 불확실.
  3. buildcores-render-client — 3D 렌더링 전용 API. 우리 용도와 무관(제외).

benchmark_score는 (1)에도 없으므로, 아래 estimate_relative_performance()의
코어×스레드×클럭 근사식이 지금 시점의 유일한 폴백이다(정확도 낮음, 세대차 미반영).
"""
import logging

logger = logging.getLogger(__name__)

BUILDCORES_OPENDB_RAW_BASE = "https://raw.githubusercontent.com/buildcores/buildcores-open-db/main"
REQUEST_TIMEOUT_SECONDS = 10


def fetch_buildcores_part(model_name: str, category: str) -> dict | None:
    """
    BuildCores OpenDB에서 부품명으로 검색해 스펙을 가져온다.
    category: "CPU" 또는 "GPU" (open-db/{category}/ 폴더명과 동일)

    TODO(10.2): OpenDB는 부품명이 아니라 UUID 파일명으로 저장되어 있어(예:
    open-db/CPU/e0230286-....json), "이름으로 검색"하려면 아래 둘 중 하나가 필요하다.
      (1) 저장소 전체를 정기적으로 클론/미러링해 이름→UUID 로컬 인덱스를 만들어두는 방식
      (2) buildcores.com의 검색 기능을 대신 호출하는 방식(엔드포인트 미확인)
    실제 배포 전 반드시 검증이 필요하다(10.2).
    """
    logger.warning(
        "fetch_buildcores_part()는 목업입니다(model=%s, category=%s). 실제 연동 방식 확정 필요.",
        model_name, category,
    )
    return None


def estimate_relative_performance(cores: int | None, threads: int | None, boost_clock_ghz: float | None) -> int | None:
    """
    (A) 방식: OpenDB 스펙(코어/스레드/클럭)만으로 만드는 자체 근사 성능 점수.

    *** 주의: 이건 실제 벤치마크가 아니라 아주 단순한 근사치다. ***
    코어당 클럭이 성능에 선형으로 비례한다고 가정한 단순 곱셈 공식이며,
    아키텍처 세대 차이(예: 8세대 i5 vs 최신 세대 i5)는 전혀 반영하지 못한다.
    "완전히 틀린 것보다는 대략의 순위라도 있는 게 낫다"는 수준의 폴백용으로만 써야 한다.
    """
    if not cores or not boost_clock_ghz:
        return None
    effective_threads = threads or cores
    return round(cores * effective_threads * boost_clock_ghz)


def fetch_buildcores_benchmark_score(model_name: str, category: str) -> int | None:
    """
    자체 카탈로그에 없는(주로 단종) 부품의 참고용 점수가 필요할 때 사용한다.

    TODO(10.2): 지금은 fetch_buildcores_part()가 항상 None을 반환하므로 이 함수도
    항상 None이다. (A) 방식으로 완성하려면 fetch_buildcores_part()가 반환하는 dict에서
    cores/threads/boost_clock_ghz를 꺼내 estimate_relative_performance()에 넘기고,
    우리 카탈로그의 benchmark_score와 같은 스케일로 보정하는 작업이 추가로 필요하다
    (지금 코어수×클럭 공식과 기존 benchmark_score는 단위가 다르다).
    """
    data = fetch_buildcores_part(model_name, category)
    if not data:
        return None
    return estimate_relative_performance(
        data.get("cores"), data.get("threads"), data.get("boost_clock_ghz")
    )
