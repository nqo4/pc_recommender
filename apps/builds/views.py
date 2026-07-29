"""
근거: API명세서.md 3장(상세 명세)
관련 요구사항: SFR-002, SFR-003, SFR-005, SFR-006

*** 참고 ***
게임 요구사양(GameRequirement)은 기능1(Steam 파싱)이 미리 채워둔다고 가정한다.
이 스캐폴드에는 파싱 자체가 아직 없으므로, 실제 사용 전 Django admin이나
management command로 GameRequirement.matched_cpu/matched_gpu 를 채운
샘플 데이터가 필요하다. (apps/builds/management/commands/seed_demo_data.py 참고)
"""
from dataclasses import replace as _replace_combo
import logging

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.exceptions import NotFound, ValidationError
from drf_spectacular.utils import extend_schema
from django.db.models import Q

from apps.games.models import Game, GameRequirement, UsageProfile
from apps.parts.models import PartCPU, PartGPU, PartMotherboard, PartRAM, PartStorage, PartPSU, PartCooler, PartCase
from apps.parts.serializers import BuildPartsSerializer

from .models import BuildSession, BuildSessionGame, BuildSnapshot
from .serializers import (
    BuildCreateRequestSerializer, FrameUpgradeRequestSerializer,
    CapacityUpgradeRequestSerializer, AddGameRequestSerializer, BuildResultSerializer,
    SelectQuoteRequestSerializer, NegotiateRequestSerializer, AIReviewApplyRequestSerializer,
    OwnedPartsResolveRequestSerializer, OwnedPartsConfirmRequestSerializer,
)
from .services.track_a import (
    find_compatible_combinations, PartCombination, check_ram_cooler_clearance, build_compatibility_report,
    check_gpu_length, check_power, check_psu_length, PSU_SAFETY_MARGIN_MULTIPLIER, PSU_CABLE_MARGIN_MM,
    check_cooler_height, check_radiator,
)
from .services.budget import (
    evaluate_budget, check_recommended_spec_floor, negotiate,
    evaluate_frame_upgrade, merge_game_requirements, has_upgrade_room,
)
from .services import external
from .services import owned_parts
from .services.steam import sync_game_requirements, fetch_appdetails

logger = logging.getLogger(__name__)


def _ok(data):
    return Response({"success": True, "data": data, "error": None})


def _candidate_querysets(target_cpu, target_gpu, rgb_option, ram_gb_required=0):
    """
    카테고리별 후보 쿼리셋(정렬은 안 된 상태)을 만든다. _best_combo_for(최소 견적)와
    _budget_max_combo_for(예산 내 최대 견적)가 이 함수를 공유하고, 각자 목적에 맞게
    가격 오름차순/내림차순 정렬만 다르게 적용해서 find_compatible_combinations에 넘긴다.

    SFR-005 반영: RGB 옵션에 따라 쿨러/케이스 후보를 필터링한다.
    - 없음: RGB 부품 완전 제외(엄격)
    - 화려: RGB 쿨러가 카탈로그에 있으면 그것만 우선 사용, 없으면 전체로 폴백
      (예전엔 조합을 다 찾은 뒤 결과에서 골라내는 post-filter 방식이었는데,
      2026.07부터 limit=1로 "첫 발견 즉시 반환"하는 방식으로 바뀌면서 그렇게 하면
      RGB 쿨러가 아닌 조합이 먼저 잡혀버릴 수 있다 — 그래서 쿼리셋 자체를 미리
      좁혀서 검색이 애초에 RGB 쿨러 안에서만 이뤄지게 한다.)
    - 보통: 필터 없음

    ram_gb_required: 게임 요구사양의 RAM 용량 하한.
    가격이 없는(price_krw is null) 부품은 전부 후보에서 제외한다.
    """
    cooler_qs = PartCooler.objects.filter(price_krw__isnull=False)
    case_qs = PartCase.objects.filter(price_krw__isnull=False)
    ram_qs = PartRAM.objects.filter(capacity_gb__gte=ram_gb_required, price_krw__isnull=False)

    if rgb_option == "없음":
        cooler_qs = cooler_qs.filter(has_rgb=False)
        case_qs = case_qs.filter(has_rgb_panel=False)
    elif rgb_option == "화려":
        rgb_cooler_qs = cooler_qs.filter(has_rgb=True)
        if rgb_cooler_qs.exists():
            cooler_qs = rgb_cooler_qs

    return dict(
        cpu_qs=PartCPU.objects.filter(
            benchmark_score__gte=(target_cpu.benchmark_score or 0), price_krw__isnull=False, is_mobile=False,
        ),
        # *** 확정(2026.07): GPU를 target_gpu.id 딱 하나로 고정하지 않고 "요구 벤치마크
        # 점수 이상" 범위로 넓혀서, 원래 목표 GPU가 케이스 등과 안 맞으면 동급 이상의
        # 다른 GPU로 자동으로 대체 시도하게 한다. ***
        gpu_qs=PartGPU.objects.filter(
            benchmark_score__gte=(target_gpu.benchmark_score or 0), price_krw__isnull=False, is_mobile=False,
        ),
        motherboard_qs=PartMotherboard.objects.filter(price_krw__isnull=False),
        ram_qs=ram_qs,
        psu_qs=PartPSU.objects.filter(price_krw__isnull=False),
        cooler_qs=cooler_qs,
        case_qs=case_qs,
    )


def _order_by_price(querysets: dict, descending: bool = False) -> dict:
    prefix = "-" if descending else ""
    return {key: qs.order_by(f"{prefix}price_krw") for key, qs in querysets.items()}


def _placement_filter_tags(placement_option):
    # "상관없음"(BuildSession.Placement.ANY)은 필터를 아예 안 거는 UI 옵션이지
    # 케이스 실제 태그가 아니다 — 그대로 넘기면 케이스 후보가 0개가 되는 버그가
    # 있었다(2026.07 확정, 실사용자 발견).
    return None if placement_option == BuildSession.Placement.ANY else [placement_option]


def _best_combo_for(target_cpu, target_gpu, cooling_option, placement_option, rgb_option, ram_gb_required=0):
    """
    "최소 견적"(추천 사양을 만족하는 최저가 조합) 탐색.

    *** 확정(2026.07, 실사용자가 발견한 버그로 재작성): 예전엔 find_compatible_combinations가
    정렬 안 된 쿼리셋을 임의 순서로 최대 50개까지 모은 뒤, 그중에서 최저가를 골랐다.
    후보가 가격순이 아니라 사실상 무작위 샘플이라, 예산 내 최대 견적을 이 50개 중에서
    고르면 카탈로그 전체 기준 최고가와 동떨어진 값이 나오는 문제가 있었다(예: 예산
    1000만원인데 최대 견적이 110만원대). 지금은 최소/최대를 완전히 독립적으로 탐색한다
    (최소는 이 함수, 최대는 _budget_max_combo_for) — 모든 후보를 가격 오름차순으로
    정렬해서 넘기고 처음 호환되는 조합 하나(limit=1)를 그대로 최저가로 쓴다. ***
    """
    querysets = _order_by_price(_candidate_querysets(target_cpu, target_gpu, rgb_option, ram_gb_required))
    combos, diagnostics = find_compatible_combinations(
        **querysets, cooling_option=cooling_option,
        placement_tags=_placement_filter_tags(placement_option), limit=1,
    )
    return (combos[0] if combos else None), diagnostics


def _budget_max_combo_for(
    target_cpu, target_gpu, cooling_option, placement_option, rgb_option,
    budget_krw: int, storage_price_krw: int, ram_gb_required=0,
):
    """
    "예산 내 최대 견적" — 2026.07 재설계(실사용자 요청).

    *** 확정: 예전엔 카테고리 구분 없이 "총액이 예산에 가장 가까운 조합"을 찾았다.
    그러다 보니 GPU/RAM 같은 성능 직결 부품은 그대로고 케이스/쿨러처럼 성능과 무관한
    부품만 비싸지는 결과가 나올 수 있었다(실사용자 지적, 확인해보니 실제로 그랬다).
    이제는 "예산은 다 쓰되, 성능에 직접 영향 주는 부품(GPU→CPU→RAM 속도)부터 먼저
    업그레이드하고, 그러고도 남는 예산만 케이스/쿨러/PSU/메인보드에 쓴다"는 우선순위를
    명시적으로 둔다. ***

    처리 순서:
      1) 최소 견적(_best_combo_for)을 베이스라인으로 시작
      2) 남는 예산 안에서 GPU를 벤치마크 최고인 것으로 업그레이드
         (필요하면 PSU도 같이 올림 — 강한 GPU는 전력 요구량이 다를 수 있어서)
      3) 그러고도 남는 예산으로 CPU를 벤치마크 최고인 것으로 업그레이드(같은 소켓 안에서)
      4) 그러고도 남는 예산으로 RAM을 속도 최고인 것으로 업그레이드(같은 규격 안에서)
      5) 마지막으로 남는 예산은 케이스/쿨러/PSU/메인보드 중 예산 한도까지 가장 비싼
         조합으로 채운다(기존 탐색 로직 재사용 — CPU/GPU/RAM은 위에서 이미 확정했으니
         1개짜리 후보 풀로 고정해서 넘긴다).
    """
    remaining_budget = max(budget_krw - storage_price_krw, 0)

    base_combo, diagnostics = _best_combo_for(
        target_cpu, target_gpu, cooling_option, placement_option, rgb_option, ram_gb_required,
    )
    if base_combo is None or base_combo.total_price_krw > remaining_budget:
        return None, diagnostics

    combo = base_combo

    # 2) GPU 업그레이드 — 벤치마크 내림차순으로 훑어서 예산 안에서 되는 첫 번째로 교체.
    gpu_candidates = PartGPU.objects.filter(
        benchmark_score__gt=(combo.gpu.benchmark_score or 0), price_krw__isnull=False, is_mobile=False,
    ).order_by("-benchmark_score")
    for candidate_gpu in gpu_candidates:
        if not check_gpu_length(candidate_gpu, combo.case):
            continue
        new_psu = combo.psu
        if not check_power(candidate_gpu, combo.psu):
            new_psu = PartPSU.objects.filter(
                wattage_w__gte=(candidate_gpu.recommended_psu_w or 0) * PSU_SAFETY_MARGIN_MULTIPLIER,
                price_krw__isnull=False,
            ).order_by("price_krw").first()
            if not new_psu or not check_psu_length(new_psu, combo.case):
                continue  # 지금 케이스로는 이 GPU를 감당할 PSU를 못 넣음 -> 다음 후보
        candidate_combo = _replace_combo(combo, gpu=candidate_gpu, psu=new_psu)
        if candidate_combo.total_price_krw > remaining_budget:
            continue
        combo = candidate_combo
        break  # 벤치마크 내림차순이니 첫 성공이 곧 예산 안에서 최고 성능

    # 3) CPU 업그레이드 — 같은 소켓 안에서 벤치마크 최고로.
    cpu_candidates = PartCPU.objects.filter(
        socket=combo.motherboard.socket, benchmark_score__gt=(combo.cpu.benchmark_score or 0),
        price_krw__isnull=False, is_mobile=False,
    ).order_by("-benchmark_score")
    for candidate_cpu in cpu_candidates:
        candidate_combo = _replace_combo(combo, cpu=candidate_cpu)
        if candidate_combo.total_price_krw > remaining_budget:
            continue
        combo = candidate_combo
        break

    # 4) RAM 업그레이드 — 같은 규격·용량 이상 안에서 속도 최고로.
    ram_candidates = PartRAM.objects.filter(
        ddr_type=combo.motherboard.ram_type, capacity_gb__gte=combo.ram.capacity_gb,
        speed_mhz__gt=(combo.ram.speed_mhz or 0), price_krw__isnull=False,
    ).order_by("-speed_mhz")
    for candidate_ram in ram_candidates:
        if not check_ram_cooler_clearance(candidate_ram, combo.cooler):
            continue
        candidate_combo = _replace_combo(combo, ram=candidate_ram)
        if candidate_combo.total_price_krw > remaining_budget:
            continue
        combo = candidate_combo
        break

    # 5) 남는 예산은 성능과 무관한 나머지(메인보드/케이스/쿨러/PSU)에 채운다.
    # CPU/GPU/RAM은 위에서 이미 확정했으니 1개짜리 후보 풀로 고정해서 기존
    # find_compatible_combinations를 그대로 재사용한다(호환성 검사·가지치기·
    # 탐색 상한·RGB 옵션 처리 전부 _candidate_querysets 그대로 적용됨).
    fill_querysets = _candidate_querysets(combo.cpu, combo.gpu, rgb_option, ram_gb_required)
    fill_querysets["cpu_qs"] = PartCPU.objects.filter(id=combo.cpu.id)
    fill_querysets["gpu_qs"] = PartGPU.objects.filter(id=combo.gpu.id)
    fill_querysets["ram_qs"] = PartRAM.objects.filter(id=combo.ram.id)
    fill_querysets = _order_by_price(fill_querysets, descending=True)
    fill_combos, fill_diagnostics = find_compatible_combinations(
        **fill_querysets, cooling_option=cooling_option,
        placement_tags=_placement_filter_tags(placement_option), limit=1,
        budget_krw=remaining_budget,
    )
    if fill_combos and fill_combos[0].total_price_krw > combo.total_price_krw:
        combo = fill_combos[0]

    return combo, diagnostics










_DIAGNOSTIC_LABELS_KO = {
    "motherboard_no_matching_cpu_or_ram": "소켓/RAM타입에 맞는 CPU 또는 RAM이 카탈로그에 없음",
    "gpu_length_exceeds_case": "GPU 길이가 케이스에 안 맞음(또는 치수 데이터 없음)",
    "cooler_height_exceeds_case": "공랭 쿨러 높이가 케이스에 안 맞음(또는 치수 데이터 없음)",
    "radiator_not_supported_by_case": "라디에이터 크기를 케이스가 지원 안 함(또는 데이터 없음)",
    "psu_length_exceeds_case": "PSU 길이가 케이스에 안 맞음(또는 치수 데이터 없음)",
    "psu_power_insufficient": "PSU 출력이 GPU 권장 파워(×1.3 안전마진) 미만",
    "ram_cooler_clearance_conflict": "RAM 히트싱크가 쿨러와 물리적으로 부딪힘",
    "no_case_matches_placement": "선택한 배치 위치를 지원하는 케이스가 카탈로그에 없음",
    "search_truncated": "후보가 너무 많아 일부만 탐색했습니다(결과가 최적이 아닐 수 있음)",
}


def _summarize_diagnostics(diagnostics: dict) -> list[dict]:
    """탈락 집계를 프론트엔드에 보여줄 수 있는 형태(0건 제외, 많은 순 정렬)로 정리한다."""
    items = [
        {"reason_code": key, "reason_label": _DIAGNOSTIC_LABELS_KO.get(key, key), "count": count}
        for key, count in diagnostics.items()
        if key != "total_evaluated" and count > 0
    ]
    return sorted(items, key=lambda x: x["count"], reverse=True)


# *** 확정(2026.07, 실사용자 지적): 게임 요구사양이 낮거나(또는 매칭 자체가
# 안 되거나) PC 용도를 아예 선택 안 하면, 요구 용량이 0/None이 되어 카탈로그 전체에서
# 가장 싼(예: 64GB 부팅용) 저장장치가 그대로 뽑히는 문제가 있었다. 기본 SSD를
# 1TB로 잡는다(실사용자 확정 — "기본 SSD 1TB"). "게임" 용도를 선택하면 여기서
# 2TB로 한 단계 더 올라간다(seed_usage_profiles.py의 GAMING 프로필 참고). ***
_DEFAULT_MINIMUM_SSD_GB = 1024


def _select_storage_combo(ssd_gb_required: int, hdd_gb_required: int):
    """
    DAR-002 기준 저장장치 선택 — 2026.07 SSD/HDD 분리로 재작성(실사용자 요청).

    SSD는 항상 하나 고른다(요구 용량 이상 중 최저가). 요구 용량이 0/None이면
    _DEFAULT_MINIMUM_SSD_GB를 대신 적용해서 극단적으로 작은 저장장치가 뽑히는
    문제를 근본적으로 막는다. HDD는 hdd_gb_required가 있을 때만(주로 영상편집/
    스트리밍처럼 대용량 아카이브가 필요한 PC 용도를 선택했을 때) 추가로 고른다 —
    없으면 견적에 HDD를 아예 안 넣는다(SSD 단일 구성).

    반환값: (ssd_part, hdd_part_또는_None)
    """
    effective_ssd_gb = ssd_gb_required if ssd_gb_required and ssd_gb_required > 0 else _DEFAULT_MINIMUM_SSD_GB
    ssd = PartStorage.objects.filter(
        type=PartStorage.StorageType.SSD, capacity_gb__gte=effective_ssd_gb, price_krw__isnull=False,
    ).order_by("price_krw").first()
    if not ssd:
        # 그 용량 이상 SSD가 카탈로그에 아예 없는 극단적 경우 — 용량 제한 없이
        # 가장 큰 SSD로라도 폴백한다(완전히 못 채우는 것보다는 낫다).
        ssd = PartStorage.objects.filter(
            type=PartStorage.StorageType.SSD, price_krw__isnull=False,
        ).order_by("-capacity_gb").first()

    hdd = None
    if hdd_gb_required and hdd_gb_required > 0:
        hdd = PartStorage.objects.filter(
            type=PartStorage.StorageType.HDD, capacity_gb__gte=hdd_gb_required, price_krw__isnull=False,
        ).order_by("price_krw").first()

    return ssd, hdd


def _snapshot_to_response(session: BuildSession, snapshot: BuildSnapshot, status: str, extra: dict | None = None):
    parts_serializer = BuildPartsSerializer({
        "cpu": snapshot.cpu, "gpu": snapshot.gpu, "motherboard": snapshot.motherboard,
        "ram": snapshot.ram, "storage": snapshot.storage, "storage_hdd": snapshot.storage_hdd,
        "psu": snapshot.psu, "cooler": snapshot.cooler, "case": snapshot.case,
    })
    data = {
        "build_session_id": session.id,
        "status": status,
        "budget_krw": session.budget_krw,
        "total_price_krw": snapshot.total_price_krw,
        "parts": parts_serializer.data,
    }
    # 기능6 확정: 부품별 호환성을 실제 수치와 함께 보여준다(예: "RAM DDR5 = 메인보드 DDR5").
    # 확정된 조합은 이미 트랙A를 통과했으므로 전부 compatible=True가 정상이지만,
    # "왜 맞는지"를 사용자가 직접 확인할 수 있도록 수치를 그대로 노출한다.
    if snapshot.cpu and snapshot.gpu and snapshot.motherboard and snapshot.ram and snapshot.psu and snapshot.cooler and snapshot.case:
        data["compatibility_report"] = build_compatibility_report(snapshot)
    if snapshot.ram_cooler_clearance_advisory:
        data["ram_cooler_clearance_advisory"] = snapshot.ram_cooler_clearance_advisory
    # [신설, 2026.07] AI 종합 검수 결과도 항상 응답에 포함한다.
    data["ai_review_status"] = snapshot.ai_review_status
    data["ai_review_feedback"] = snapshot.ai_review_feedback or []
    # [신설, 2026.07 실사용자 요청] 최초 견적/예산 내 최대 견적에서 반필수 이슈가
    # 자동으로 반영된 내역 — "왜 이 부품이 예상보다 좋은 게 들어있지?"에 대한 투명한 설명.
    data["ai_auto_applied_changes"] = snapshot.ai_auto_applied_changes or []
    if extra:
        data.update(extra)
    return data


def _ram_cooler_clearance_advisory(combo: PartCombination) -> str:
    """
    트랙A 조건10 보조 판단(기획서 v3.0 확정): RAM 히트싱크/쿨러 클리어런스 데이터가
    없어 트랙A가 관대하게 통과시킨 공랭 조합에 한해 Gemini 참고 경고 문구를 만든다.
    트랙A의 실제 판정에는 영향을 주지 않는, 순수 참고용 부가 정보다.
    """
    if combo.cooler.cooling_type != "공랭":
        return ""
    if combo.ram.heatsink_height_mm is not None and combo.cooler.ram_clearance_mm is not None:
        return ""
    return external.advise_ram_cooler_clearance(combo.ram, combo.cooler) or ""


def _create_snapshot(session, combo: PartCombination, step_type, mark_current=True, storage=None, storage_hdd=None):
    if mark_current:
        session.snapshots.filter(is_current=True).update(is_current=False)
    total_price = (
        combo.total_price_krw
        + ((storage.price_krw or 0) if storage else 0)
        + ((storage_hdd.price_krw or 0) if storage_hdd else 0)
    )
    new_snapshot = BuildSnapshot.objects.create(
        build_session=session, step_type=step_type,
        cpu=combo.cpu, gpu=combo.gpu, motherboard=combo.motherboard, ram=combo.ram,
        storage=storage, storage_hdd=storage_hdd, psu=combo.psu, cooler=combo.cooler, case=combo.case,
        total_price_krw=total_price, is_current=mark_current,
        ram_cooler_clearance_advisory=_ram_cooler_clearance_advisory(combo),
    )
    # *** 확정(2026.07, 실사용자 요청): 견적 생성/업그레이드마다 자동으로 AI 종합
    # 검수가 실행되도록, 스냅샷을 만드는 이 함수 한 곳에서 처리한다(개별 뷰마다
    # 따로 호출하지 않아도 전부 자동으로 적용됨). ***
    _run_ai_review(new_snapshot)
    return new_snapshot


def _find_review_alternative(category: str, direction: str, combo: PartCombination, target_requirements: dict = None, storage=None):
    """
    [수정, 2026.07] AI 검수 (review_build_with_gemini) 가 "이 카테고리는 등급을
    올리거나 (upgrade) 낮춰도 (downgrade) 된다"고 판단했을 때, 실제로 호환되는
    대체 부품을 카탈로그에서 찾는다. Gemini 는 판단만 하고 실제 후보 검색은
    항상 여기 (DB 쿼리) 가 맡는다 — Gemini 가 존재하지 않는 부품을 지어낼 위험을
    원천 차단한다.

    [신규 로직]
    - upgrade 면 "지금보다 비싸면서 가장 저렴한 것"(한 단계만 위로)
    - downgrade 면:
      * CPU/GPU: 현재 부품의 벤치마크 점수가 요구사항보다 "지나치게 높을 때만" 다운그레이드 제안
        (예: 요구 10000 점인데 30000 점이면 15000 점 대 제품 제안)
      * 기타 부품: 지금보다 싸면서 가장 비싼 것 (한 단계만 아래로)
    - 상향평준화 기준: 요구사항을 충족하는 범위 내에서 성능을 우선시 (현재 부품 유지 또는 업그레이드)
    호환성 조건은 카테고리별로 이미 있는 check_* 함수를 그대로 재사용한다.

    *** 확정(2026.07, 실사용자가 발견한 크래시): storage(저장장치)는 PartCombination에
    포함돼 있지 않다(SSD+HDD 두 슬롯이라 단일 필드로 안 맞음, snapshot.storage로
    별도 관리됨) — getattr(combo, "storage")를 그대로 하면 AttributeError로
    죽는다. storage 인자로 따로 받는다. ***
    """
    current = storage if category == "storage" else getattr(combo, category)
    if current is None or current.price_krw is None:
        return None

    # 벤치마크 점수 비교를 위한 현재 성능 지표
    current_benchmark = None
    if category == "cpu":
        current_benchmark = current.benchmark_score
    elif category == "gpu":
        current_benchmark = current.benchmark_score

    # 다운그레이드 시 요구사항 대비 지나치게 높은 성능인지 확인
    if direction == "downgrade" and current_benchmark and target_requirements:
        required_benchmark = target_requirements.get(f"{category}_benchmark_score_required")
        if required_benchmark:
            # 현재 성능이 요구사항의 2 배 이상이면 다운그레이드 제안
            if current_benchmark < required_benchmark * 2:
                # 요구사항을 충분히 충족하지만 지나치게 높지 않으면 다운그레이드 안 함
                return None

    if category == "cpu":
        candidates = PartCPU.objects.filter(
            socket=combo.motherboard.socket, price_krw__isnull=False, is_mobile=False,
        ).exclude(id=current.id)
    elif category == "gpu":
        candidates = [
            c for c in PartGPU.objects.filter(price_krw__isnull=False, is_mobile=False).exclude(id=current.id)
            if check_gpu_length(c, combo.case)
        ]
    elif category == "motherboard":
        candidates = [
            m for m in PartMotherboard.objects.filter(
                socket=combo.cpu.socket, ram_type=combo.ram.ddr_type, price_krw__isnull=False,
            ).exclude(id=current.id)
            if m.form_factor in combo.case.supported_form_factors
        ]
    elif category == "ram":
        candidates = [
            r for r in PartRAM.objects.filter(
                ddr_type=combo.motherboard.ram_type, price_krw__isnull=False,
            ).exclude(id=current.id)
            if check_ram_cooler_clearance(r, combo.cooler)
        ]
    elif category == "storage":
        candidates = list(PartStorage.objects.filter(price_krw__isnull=False).exclude(id=current.id))
    elif category == "psu":
        candidates = [
            p for p in PartPSU.objects.filter(price_krw__isnull=False).exclude(id=current.id)
            if check_power(combo.gpu, p) and check_psu_length(p, combo.case)
        ]
    elif category == "cooler":
        candidates = [
            c for c in PartCooler.objects.filter(
                cooling_type=current.cooling_type, price_krw__isnull=False,
            ).exclude(id=current.id)
            if check_cooler_height(c, combo.case) and check_radiator(c, combo.case)
            and check_ram_cooler_clearance(combo.ram, c)
        ]
    elif category == "case":
        # *** 확정(2026.07, 실사용자 환경에서 발견): case_size 필드가 마이그레이션
        # 이름(0017_partcase_case_size)엔 있는데 실제 PartCase 모델/DB엔 없는
        # 상태라 AttributeError로 죽었다 — getattr로 방어해서, 필드가 있으면
        # "동일 크기/종류"로 좁혀 찾고, 없으면 그 조건 없이(폼팩터/길이 조건만으로)
        # 찾는다. ***
        case_size_value = getattr(current, "case_size", None)
        case_filter = dict(supported_form_factors__contains=[combo.motherboard.form_factor], price_krw__isnull=False)
        if case_size_value:
            case_filter["case_size"] = case_size_value
        candidates = [
            c for c in PartCase.objects.filter(**case_filter).exclude(id=current.id)
            if check_gpu_length(combo.gpu, c)
            and check_psu_length(combo.psu, c)
            and check_cooler_height(combo.cooler, c)
            and check_radiator(combo.cooler, c)
        ]
    else:
        return None

    candidates = [c for c in candidates if c.price_krw is not None]
    if direction == "upgrade":
        pricier = sorted((c for c in candidates if c.price_krw > current.price_krw), key=lambda c: c.price_krw)
        return pricier[0] if pricier else None
    # 케이스는 downgrade 만 가능 (현재보다 싼 제품)
    cheaper = sorted((c for c in candidates if c.price_krw < current.price_krw), key=lambda c: -c.price_krw)
    return cheaper[0] if cheaper else None


def _run_ai_review(snapshot: BuildSnapshot) -> None:
    """
    [신설, 2026.07] 스냅샷 하나에 대해 Gemini 종합 검수를 실행하고 결과를 저장한다.
    _create_snapshot 이 스냅샷을 만들 때마다 자동으로 호출해서, 매 견적 생성/
    업그레이드마다 검수가 이뤄지게 한다 (실사용자 확정 사항). Gemini 실패 시에도
    예외를 던지지 않고 (견적 생성 자체를 막으면 안 되므로) NOT_REVIEWED 로 남긴다
    — 이러면 최종 확정 시 "검수를 아직 못 했다"로 정확히 안내된다.
    """
    games = list(snapshot.build_session.games.all())
    usage_profiles = list(snapshot.build_session.usage_profiles.all())
    issues = external.review_build_with_gemini(snapshot.as_parts_dict(), games, usage_profiles)
    if issues is None:
        return  # Gemini 실패 — NOT_REVIEWED 그대로 둔다 (save 안 함)

    # 요구사항 통합 (다운그레이드 판단 기준용)
    cpu_score, gpu_score, ram_gb, ssd_gb, hdd_gb = _merge_target_requirements(games, usage_profiles)
    target_requirements = {
        "cpu_benchmark_score_required": cpu_score,
        "gpu_benchmark_score_required": gpu_score,
    }

    # *** 수정(2026.07): review_build_with_gemini가 "direction" 대신 "excessive"를
    # 주도록 바뀌었는데(케이스는 성능과 무관해 항상 하향만, 나머지는 기본 상향
    # 평준화 + 지나치게 과할 때만 하향도 추가), 여기가 갱신이 안 돼서 존재하지
    # 않는 issue["direction"]을 읽다가 KeyError로 죽고 있었다. 카테고리별 규칙에
    # 맞춰 upgrade/downgrade 후보를 각각 시도해서 options 딕셔너리로 채운다
    # (프론트엔드가 issue.options.upgrade / issue.options.downgrade를 읽음). ***
    combo = PartCombination(
        cpu=snapshot.cpu, gpu=snapshot.gpu, motherboard=snapshot.motherboard, ram=snapshot.ram,
        psu=snapshot.psu, cooler=snapshot.cooler, case=snapshot.case,
    )
    # *** 신설(2026.07, 실사용자 요청): "최초 견적을 그대로 써도 되는가?"에 대한
    # 답이 항상 "그렇다"이도록, critical(반필수) 이슈는 사용자가 보기 전에 이미
    # 자동으로 반영한다 — advisory(선택) 이슈만 "성능 우선/가성비 우선" 버튼으로
    # 남긴다. 최초 견적(INITIAL)과 예산 내 최대 견적(BUDGET_MAX_SELECTED)처럼
    # 사용자가 아직 직접 손대지 않은 "기준 견적"에만 적용한다 — 업그레이드/타협처럼
    # 사용자가 이미 능동적으로 선택한 결과까지 마음대로 또 바꾸면 혼란스럽다. ***
    auto_apply_critical = snapshot.step_type in (
        BuildSnapshot.StepType.INITIAL, BuildSnapshot.StepType.BUDGET_MAX_SELECTED,
    )
    auto_applied_changes = []
    price_delta = 0
    enriched_issues = []
    for issue in issues:
        category = issue["category"]
        # *** 확정(2026.07, 실사용자가 발견한 크래시): storage는 PartCombination에
        # 없다(별도 snapshot.storage로 관리) — getattr(combo, "storage")를 그대로
        # 하면 AttributeError. storage 카테고리만 snapshot에서 직접 가져온다. ***
        if category == "storage":
            current_part = snapshot.storage
            if current_part is None:
                continue  # 저장장치 슬롯이 비어있으면(이론상 없어야 하지만) 이슈 자체를 건너뜀
        else:
            current_part = getattr(combo, category)
        excessive = bool(issue.get("excessive"))
        severity = issue.get("severity", "advisory")

        options = {}
        upgrade_alt = None
        if category != "case":
            upgrade_alt = _find_review_alternative(category, "upgrade", combo, target_requirements, storage=snapshot.storage)
            if upgrade_alt:
                options["upgrade"] = {"id": upgrade_alt.id, "name": upgrade_alt.name, "price_krw": upgrade_alt.price_krw}
        if category == "case" or excessive:
            downgrade_alt = _find_review_alternative(category, "downgrade", combo, target_requirements, storage=snapshot.storage)
            if downgrade_alt:
                options["downgrade"] = {"id": downgrade_alt.id, "name": downgrade_alt.name, "price_krw": downgrade_alt.price_krw}

        if not options:
            continue  # 실제로 바꿀 만한 대체 부품이 카탈로그에 하나도 없으면 이 이슈는 제안하지 않는다

        if auto_apply_critical and severity == "critical" and upgrade_alt:
            # 반필수 이슈 — 사용자에게 선택지로 보여주지 않고 바로 반영한다.
            if category == "storage":
                snapshot.storage = upgrade_alt
            else:
                setattr(snapshot, category, upgrade_alt)
            price_delta += (upgrade_alt.price_krw or 0) - (current_part.price_krw or 0)
            auto_applied_changes.append({
                "category": category, "from": current_part.name, "to": upgrade_alt.name,
            })
            continue  # advisory 목록(enriched_issues)에는 안 넣는다 — 이미 해결됐으므로

        enriched_issues.append({
            "category": category, "excessive": excessive, "severity": severity,
            "description": issue.get("description", ""),
            "current_part": {"id": current_part.id, "name": current_part.name, "price_krw": current_part.price_krw},
            "options": options,
        })

    if auto_applied_changes:
        snapshot.total_price_krw = (snapshot.total_price_krw or 0) + price_delta
        snapshot.ai_auto_applied_changes = auto_applied_changes
        snapshot.save(update_fields=[
            "cpu", "gpu", "motherboard", "ram", "psu", "cooler", "case", "storage",
            "total_price_krw", "ai_auto_applied_changes",
        ])

    snapshot.ai_review_status = (
        BuildSnapshot.AIReviewStatus.HAS_ISSUES if enriched_issues else BuildSnapshot.AIReviewStatus.NO_ISSUES
    )
    snapshot.ai_review_feedback = enriched_issues
    snapshot.save(update_fields=["ai_review_status", "ai_review_feedback"])


def _merge_target_requirements(games: list, usage_profiles: list) -> tuple[int, int, int, int, int]:
    """
    [v3.0] 게임(매칭된 추천 사양만) + PC 용도의 요구사양을 "항목별 최댓값"으로
    통합한다(기능2 확정 규칙). BuildCreateView(최초 생성)와 SelectQuoteView(견적
    카드 전환) 양쪽에서 동일하게 재사용한다.

    *** 확정(2026.07, SSD/HDD 분리): 게임의 storage_gb_required(Steam 원문 기준
    단일값)는 SSD 요구량 쪽에 반영한다(설치 후 로딩 속도가 중요하므로 SSD에
    설치한다고 가정) — HDD는 게임 요구사양에서 직접 안 나오고, 대용량 아카이브가
    필요한 PC 용도(영상편집/스트리밍 등)를 선택했을 때만 나온다. ***

    반환값: (cpu_benchmark_score, gpu_benchmark_score, ram_gb_required, ssd_gb_required, hdd_gb_required)
    """
    recommended = GameRequirement.objects.filter(
        game__in=games, spec_tier=GameRequirement.SpecTier.RECOMMENDED,
        matched_cpu__isnull=False, matched_gpu__isnull=False,
    ).select_related("matched_cpu", "matched_gpu") if games else GameRequirement.objects.none()

    cpu_score = max(
        [r.matched_cpu.benchmark_score or 0 for r in recommended]
        + [p.cpu_benchmark_score_required or 0 for p in usage_profiles]
        + [0],
    )
    gpu_score = max(
        [r.matched_gpu.benchmark_score or 0 for r in recommended]
        + [p.gpu_benchmark_score_required or 0 for p in usage_profiles]
        + [0],
    )
    ram_gb_required = max(
        [r.ram_gb_required or 0 for r in recommended]
        + [p.ram_gb_required or 0 for p in usage_profiles]
        + [0],
    )
    ssd_gb_required = max(
        [r.storage_gb_required or 0 for r in recommended]
        + [p.ssd_gb_required or 0 for p in usage_profiles]
        + [0],
    )
    hdd_gb_required = max([p.hdd_gb_required or 0 for p in usage_profiles] + [0])
    return cpu_score, gpu_score, ram_gb_required, ssd_gb_required, hdd_gb_required


def _quote_preview(combo, storage, storage_hdd=None) -> dict | None:
    """[v3.0 신설] SFR-007: 견적 카드(최소 견적 / 예산 내 최대 견적) 미리보기 payload."""
    if combo is None:
        return None
    storage_price = (storage.price_krw or 0) if storage else 0
    storage_hdd_price = (storage_hdd.price_krw or 0) if storage_hdd else 0
    parts_serializer = BuildPartsSerializer({
        "cpu": combo.cpu, "gpu": combo.gpu, "motherboard": combo.motherboard,
        "ram": combo.ram, "storage": storage, "storage_hdd": storage_hdd, "psu": combo.psu,
        "cooler": combo.cooler, "case": combo.case,
    })
    return {
        "total_price_krw": combo.total_price_krw + storage_price + storage_hdd_price,
        "parts": parts_serializer.data,
    }


class BuildCreateView(APIView):
    """POST /api/v1/builds — 기능2 처리순서 1~5 + 기능6 최초 분기"""

    @extend_schema(request=BuildCreateRequestSerializer, responses=BuildResultSerializer)
    def post(self, request):
        serializer = BuildCreateRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data

        # --- 게임(선택) ---
        # [v3.0 변경] game_ids가 비어있을 수 있다(용도만으로도 견적 생성 가능).
        requested_game_ids = d["game_ids"]
        games = []
        if requested_game_ids:
            # 프론트엔드가 game_id(내부 PK)를 보내든 steam_app_id(예: 1245620)를 보내든
            # 둘 다 받아준다 — 검색 응답에 두 값이 같이 노출되다 보니 프론트에서 헷갈리기 쉽다.
            games = list(
                Game.objects.filter(
                    Q(id__in=requested_game_ids) | Q(steam_app_id__in=[str(x) for x in requested_game_ids])
                )
            )
            # *** 확정(2026.07): 검색 결과가 더 이상 검색 시점에 DB에 안 남는다(실사용자
            # 요청 — 고르지도 않은 게임까지 계속 쌓이는 게 싫다는 지적) — 그래서 여기,
            # 실제로 "이 게임으로 견적을 만들어줘"라고 요청이 들어온 시점에만 DB에
            # 만든다. 이게 진짜 "선택"의 순간이다. ***
            found_app_ids = {g.steam_app_id for g in games}
            missing_ids = [str(x) for x in requested_game_ids if str(x) not in found_app_ids]
            for missing_id in missing_ids:
                app_data = fetch_appdetails(missing_id)
                if not app_data:
                    raise NotFound({"code": "GAME_NOT_FOUND", "message": "해당 게임을 찾을 수 없습니다."})
                platforms = app_data.get("platforms", {}) or {}
                header_image = app_data.get("header_image", "")
                game, _created = Game.objects.get_or_create(
                    steam_app_id=missing_id,
                    defaults=dict(
                        title=app_data.get("name", ""), header_image=header_image,
                        platform_windows=bool(platforms.get("windows", True)),
                        platform_mac=bool(platforms.get("mac", False)),
                        platform_linux=bool(platforms.get("linux", False)),
                    ),
                )
                games.append(game)

            # 4.1 지연 캐싱: DB에 유효한 요구사양이 없으면 Steam API를 호출해 새로 파싱·매칭한다.
            for g in games:
                sync_game_requirements(g)

        # --- PC 용도(선택) [v3.0 신설] ---
        requested_profile_ids = d["usage_profile_ids"]
        usage_profiles = []
        if requested_profile_ids:
            usage_profiles = list(UsageProfile.objects.filter(id__in=requested_profile_ids))
            if len(usage_profiles) != len(requested_profile_ids):
                raise NotFound({"code": "USAGE_PROFILE_NOT_FOUND", "message": "해당 용도를 찾을 수 없습니다."})

        # 게임의 추천 사양(매칭된 것만) + 용도의 요구사양을 "항목별 최댓값"으로 통합한다
        # (기능2 확정 규칙 — 게임 다중 선택 통합과 동일한 방식을 용도까지 확장).
        recommended_exists = GameRequirement.objects.filter(
            game__in=games, spec_tier=GameRequirement.SpecTier.RECOMMENDED,
            matched_cpu__isnull=False, matched_gpu__isnull=False,
        ).exists() if games else False

        # *** 확정(2026.07, 최소사양 폐기): 최소사양은 더 이상 조회·대체 기준으로
        # 쓰지 않는다. 추천사양이 없으면(Steam이 추천 사양을 안 주는 경우 포함)
        # 그대로 "확인 불가"로 실패 처리한다. ***
        if games and not usage_profiles and not recommended_exists:
            return _ok({
                "status": "no_matching_product",
                "message": "해당 게임의 요구사양(추천 사양)을 확인할 수 없습니다",
            })

        cpu_score, gpu_score, ram_gb_required, ssd_gb_required, hdd_gb_required = _merge_target_requirements(
            games, usage_profiles
        )

        # 게임이 하나도 매칭 안 됐고(또는 애초에 선택 안 됐고) 용도 쪽 값도 전부 0이면
        # 사실상 하한 사양이 없다는 뜻이라 정상적인 견적이 나올 수 없다.
        if cpu_score == 0 and gpu_score == 0:
            return _ok({
                "status": "no_matching_product",
                "message": "선택하신 게임/용도의 요구사양을 확인할 수 없습니다",
            })

        # target_cpu/target_gpu는 _best_combo_for·check_recommended_spec_floor·negotiate가
        # .benchmark_score만 참조하므로, 병합된 점수 이상인 실제 카탈로그 부품 중 가장 싼
        # 것을 대표 인스턴스로 삼는다(5.3 게임추가 로직과 동일한 패턴, BranchBAddGameView 참고).
        target_cpu = (
            PartCPU.objects.filter(benchmark_score__gte=cpu_score, is_mobile=False)
            .order_by("benchmark_score").first()
        )
        target_gpu = (
            PartGPU.objects.filter(benchmark_score__gte=gpu_score, is_mobile=False)
            .order_by("benchmark_score").first()
        )
        if not target_cpu or not target_gpu:
            return _ok({
                "status": "no_matching_product",
                "message": "요구 성능을 만족하는 CPU 또는 GPU가 카탈로그에 없습니다",
            })

        best, best_diagnostics = _best_combo_for(
            target_cpu, target_gpu, d["cooling_option"], d["placement_option"], d["rgb_option"],
            ram_gb_required=ram_gb_required,
        )
        if best is None:
            return _ok({
                "status": "no_matching_product",
                "message": "해당하는 상품을 찾을 수 없습니다",
                "diagnostics": _summarize_diagnostics(best_diagnostics),
            })

        ssd, hdd = _select_storage_combo(ssd_gb_required, hdd_gb_required)
        total_price = best.total_price_krw + ((ssd.price_krw or 0) if ssd else 0) + ((hdd.price_krw or 0) if hdd else 0)
        status_, diff = evaluate_budget(total_price, d["budget_krw"])

        # *** 확정(2026.07, 최소사양 폐기): best/total_price는 이미 "추천사양 기준
        # 최저가 조합"이다(target_cpu/gpu 벤치마크 점수 이상 중 최저가). 그래서 예산을
        # 넘으면 타협을 시도할 필요 없이 바로 예산부족 안내로 끝낸다 — 예전처럼 별도로
        # "최소사양 기준 최저가"를 다시 계산할 필요가 없어졌다. ***
        floor = check_recommended_spec_floor(total_price, d["budget_krw"])
        if floor:
            return _ok({**floor, "budget_krw": d["budget_krw"], "build_session_id": None})

        session = BuildSession.objects.create(
            budget_krw=d["budget_krw"], placement_option=d["placement_option"],
            rgb_option=d["rgb_option"], cooling_option=d["cooling_option"],
            status=BuildSession.Status.IN_PROGRESS,
        )
        for g in games:
            BuildSessionGame.objects.create(build_session=session, game=g, added_via="initial")
        if usage_profiles:
            session.usage_profiles.set(usage_profiles)

        # [v3.0 신설, SFR-007] 최초 결과 화면에 "최소 견적"(best, 지금 스냅샷으로
        # 확정)과 "예산 내 최대 견적" 두 카드를 나란히 제시한다. 예산 내 최대
        # 견적은 별도 스냅샷을 만들지 않고 미리보기로만 응답에 포함한다 —
        # 사용자가 그 카드를 실제로 선택하면 SelectQuoteView가 그때 스냅샷을 만든다.
        storage_price = ((ssd.price_krw or 0) if ssd else 0) + ((hdd.price_krw or 0) if hdd else 0)
        budget_max_combo, bm_diagnostics = _budget_max_combo_for(
            target_cpu, target_gpu, d["cooling_option"], d["placement_option"], d["rgb_option"],
            budget_krw=d["budget_krw"], storage_price_krw=storage_price, ram_gb_required=ram_gb_required,
        )
        budget_max_preview = None
        if budget_max_combo is not None and budget_max_combo.total_price_krw != best.total_price_krw:
            budget_max_preview = _quote_preview(budget_max_combo, ssd, hdd)

        snapshot = _create_snapshot(session, best, BuildSnapshot.StepType.INITIAL, storage=ssd, storage_hdd=hdd)

        extra = {"shortfall_krw": diff} if status_ == "over_budget" else {"remaining_budget_krw": diff}
        response_data = _snapshot_to_response(session, snapshot, status_, extra)
        response_data["quotes"] = {
            "minimum": {
                "total_price_krw": snapshot.total_price_krw,
                "parts": response_data["parts"],
                "label": "최소 견적(추천 사양을 만족하는 최저가 조합)",
            },
            "budget_max": (
                {**budget_max_preview, "label": "예산 내 최대 견적"}
                if budget_max_preview else None
            ),
        }
        # *** 신설(2026.07): search_truncated면 "예산 내 최대 견적"이 진짜 최댓값이
        # 아닐 수 있다는 걸 사용자에게도 남긴다 — 예전엔 이 진단을 그냥 버려서
        # (변수명이 _bm_diag였음) 탐색이 중간에 잘렸는지 알 방법이 없었다. 가지치기
        # 최적화 덕에 실제로는 거의 안 뜨지만, 혹시 뜨면 신뢰도를 숨기지 않는다.
        if bm_diagnostics.get("search_truncated"):
            response_data["quotes"]["budget_max_search_truncated"] = True
        return _ok(response_data)


class BuildDetailView(APIView):
    """GET /api/v1/builds/{id}"""

    @extend_schema(responses=BuildResultSerializer)
    def get(self, request, build_id):
        session = _get_session_or_404(build_id)
        snapshot = session.current_snapshot
        if not snapshot:
            raise NotFound({"code": "BUILD_SESSION_NOT_FOUND", "message": "견적 정보를 찾을 수 없습니다."})
        return _ok(_snapshot_to_response(session, snapshot, session.status))


class SelectQuoteView(APIView):
    """
    POST /api/v1/builds/{id}/select-quote — [v3.0 신설, SFR-007]

    BuildCreateView 응답의 "minimum"/"budget_max" 두 견적 카드 중 사용자가 실제로
    고른 쪽으로 세션의 현재 스냅샷을 전환한다. quote_type="minimum"이면 세션의
    INITIAL 스냅샷을 다시 현재 스냅샷으로 되돌린다(2026.07 수정 — 예전엔 "이미
    최소견적 상태"라고 가정하고 아무것도 안 했는데, budget_max로 한 번이라도
    전환한 뒤엔 그 가정이 깨져서 "최소"로 못 돌아가는 버그가 있었다).
    quote_type="budget_max"면 세션에 연결된 게임/용도로 요구사양을 다시 계산해
    예산 내 최대 견적 조합을 재구성하고 새 스냅샷으로 전환한다. 이 지점부터는
    기존 4.1~5.3 분기 로직이 동일하게 이어진다.
    """

    @extend_schema(request=SelectQuoteRequestSerializer, responses=BuildResultSerializer)
    def post(self, request, build_id):
        session = _get_session_or_404(build_id)
        serializer = SelectQuoteRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        quote_type = serializer.validated_data["quote_type"]

        current = session.current_snapshot
        if not current:
            raise NotFound({"code": "BUILD_SESSION_NOT_FOUND", "message": "견적 정보를 찾을 수 없습니다."})

        if quote_type == "minimum":
            # *** 확정(2026.07, 실사용자가 발견한 버그 - 재수정): 예전엔 INITIAL
            # 스냅샷의 is_current만 다시 켜는 식으로 "되돌렸다" — 그런데 이러면
            # 그 스냅샷의 created_at이 맨 처음 만들어진 시점 그대로라, "되돌리기"
            # (시간순으로 현재보다 이전인 것 중 가장 최근 것을 찾는 방식)가 망가진다.
            # 예를 들어 최소→a→b→최대→최소 순으로 눌렀을 때, 마지막 "최소"가 새
            # 스냅샷이 아니라 맨 처음 것 재활성화라 시간상 제일 오래된 것으로
            # 취급돼서, 그 시점에 "되돌리기"를 누르면 되돌아갈 "그보다 이전"이
            # 없다고 나온다(원래는 "최대"로 돌아가야 정상인데). 매번 새 스냅샷을
            # "복사"해서 만들면 항상 최신 시각을 갖게 되어, 되돌리기가 실제
            # 클릭 순서(최소→a→b→최대→최소 →되돌리기→ 최대→b→a→최소)를 그대로
            # 되짚어갈 수 있다. ***
            true_initial = session.snapshots.filter(
                step_type=BuildSnapshot.StepType.INITIAL,
            ).order_by("created_at").first()
            if not true_initial:
                raise NotFound({"code": "BUILD_SESSION_NOT_FOUND", "message": "최초 견적 정보를 찾을 수 없습니다."})
            minimum_combo = PartCombination(
                cpu=true_initial.cpu, gpu=true_initial.gpu, motherboard=true_initial.motherboard,
                ram=true_initial.ram, psu=true_initial.psu, cooler=true_initial.cooler, case=true_initial.case,
            )
            initial_snapshot = _create_snapshot(
                session, minimum_combo, BuildSnapshot.StepType.INITIAL,
                storage=true_initial.storage, storage_hdd=true_initial.storage_hdd,
            )
            # *** 확정(2026.07, 실사용자가 발견한 버그): session.status(모델에 저장된
            # "in_progress"/"completed"/"no_match" 값)를 그대로 썼더니, 프론트엔드가
            # 업그레이드 버튼을 보여주는 조건(result.status === 'under_budget')과
            # 안 맞아서 "예산 내 최대 견적"으로 갔다가 "최소 견적"으로 돌아오면
            # 업그레이드 버튼이 사라지는 문제가 있었다. 최소 견적은(정의상 이미 예산
            # 안에 들어오는 조합이므로) budget_max 분기와 똑같이 "under_budget"을
            # 그대로 쓴다. ***
            return _ok(_snapshot_to_response(session, initial_snapshot, "under_budget"))

        games = list(session.games.all())
        usage_profiles = list(session.usage_profiles.all())
        cpu_score, gpu_score, ram_gb_required, ssd_gb_required, hdd_gb_required = _merge_target_requirements(
            games, usage_profiles
        )
        target_cpu = (
            PartCPU.objects.filter(benchmark_score__gte=cpu_score, is_mobile=False)
            .order_by("benchmark_score").first()
        )
        target_gpu = (
            PartGPU.objects.filter(benchmark_score__gte=gpu_score, is_mobile=False)
            .order_by("benchmark_score").first()
        )
        if not target_cpu or not target_gpu:
            raise NotFound({"code": "NO_MATCHING_PRODUCT", "message": "요구 성능을 만족하는 부품이 카탈로그에 없습니다."})

        ssd, hdd = _select_storage_combo(ssd_gb_required, hdd_gb_required)
        storage_price = ((ssd.price_krw or 0) if ssd else 0) + ((hdd.price_krw or 0) if hdd else 0)
        budget_max_combo, bm_diagnostics = _budget_max_combo_for(
            target_cpu, target_gpu, session.cooling_option, session.placement_option, session.rgb_option,
            budget_krw=session.budget_krw, storage_price_krw=storage_price, ram_gb_required=ram_gb_required,
        )
        if budget_max_combo is None:
            # *** 신설(2026.07): search_truncated면 "확실히 없다"가 아니라 "다 못 찾아봤다"는
            # 뜻이라 메시지를 구분한다(예전엔 진단을 버려서 구분이 불가능했다).
            if bm_diagnostics.get("search_truncated"):
                raise NotFound({
                    "code": "SEARCH_TRUNCATED",
                    "message": "후보가 너무 많아 예산 내 최대 견적을 다 확인하지 못했습니다. 잠시 후 다시 시도해주세요.",
                })
            raise NotFound({"code": "NO_MATCHING_PRODUCT", "message": "예산 내 최대 견적을 다시 계산할 수 없습니다."})

        new_snapshot = _create_snapshot(
            session, budget_max_combo, BuildSnapshot.StepType.BUDGET_MAX_SELECTED, storage=ssd, storage_hdd=hdd,
        )
        status_, diff = evaluate_budget(new_snapshot.total_price_krw, session.budget_krw)
        extra = {"shortfall_krw": diff} if status_ == "over_budget" else {"remaining_budget_krw": diff}
        return _ok(_snapshot_to_response(session, new_snapshot, status_, extra))


class BuildHistoryView(APIView):
    """GET /api/v1/builds/{id}/history"""

    @extend_schema(responses=None)
    def get(self, request, build_id):
        session = _get_session_or_404(build_id)
        history = [
            {
                "snapshot_id": s.id, "step_type": s.step_type,
                "total_price_krw": s.total_price_krw, "created_at": s.created_at,
            }
            for s in session.snapshots.order_by("created_at")
        ]
        return _ok({"history": history})


class BranchAAddBudgetView(APIView):
    """POST /api/v1/builds/{id}/branch-a/add-budget — 4.1"""

    @extend_schema(request=None, responses=BuildResultSerializer)
    def post(self, request, build_id):
        session = _get_session_or_404(build_id)
        current = session.current_snapshot
        session.budget_krw = current.total_price_krw  # 부족분을 그대로 수용
        session.status = BuildSession.Status.COMPLETED
        session.save(update_fields=["budget_krw", "status"])

        combo = PartCombination(
            cpu=current.cpu, gpu=current.gpu, motherboard=current.motherboard,
            ram=current.ram, psu=current.psu, cooler=current.cooler, case=current.case,
        )
        new_snapshot = _create_snapshot(
            session, combo, BuildSnapshot.StepType.ADD_BUDGET, storage=current.storage, storage_hdd=current.storage_hdd,
        )
        return _ok(_snapshot_to_response(session, new_snapshot, "completed"))


class BranchANegotiateView(APIView):
    """POST /api/v1/builds/{id}/branch-a/negotiate — 4.2 (4단계 타협)"""

    @extend_schema(request=NegotiateRequestSerializer, responses=BuildResultSerializer)
    def post(self, request, build_id):
        session = _get_session_or_404(build_id)
        serializer = NegotiateRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        stage = serializer.validated_data.get("stage")

        snapshot = session.current_snapshot
        combo = PartCombination(
            cpu=snapshot.cpu, gpu=snapshot.gpu, motherboard=snapshot.motherboard,
            ram=snapshot.ram, psu=snapshot.psu, cooler=snapshot.cooler, case=snapshot.case,
        )

        # 4.2 타협 하한선은 추천사양 기준(최소사양 폐기)
        game_ids = session.games.values_list("id", flat=True)
        recommended_reqs = GameRequirement.objects.filter(
            game_id__in=game_ids, spec_tier=GameRequirement.SpecTier.RECOMMENDED, matched_cpu__isnull=False,
        )
        recommended_cpu = max(recommended_reqs, key=lambda r: r.matched_cpu.benchmark_score or 0).matched_cpu
        recommended_gpu = max(recommended_reqs, key=lambda r: r.matched_gpu.benchmark_score or 0).matched_gpu
        ram_gb_floor = max((r.ram_gb_required or 0 for r in recommended_reqs), default=0)
        storage_gb_floor = max((r.storage_gb_required or 0 for r in recommended_reqs), default=0)

        new_combo, new_storage, log = negotiate(
            combo, session.budget_krw, recommended_cpu, recommended_gpu,
            storage=snapshot.storage, ram_gb_floor=ram_gb_floor, storage_gb_floor=storage_gb_floor,
            stage=stage,
        )
        new_snapshot = _create_snapshot(
            session, new_combo, BuildSnapshot.StepType.NEGOTIATE, storage=new_storage, storage_hdd=snapshot.storage_hdd,
        )

        status_, _ = evaluate_budget(new_snapshot.total_price_krw, session.budget_krw)
        result_status = "completed" if status_ != "over_budget" else "over_budget"
        log_dicts = [
            {"step": r.step, "changed_part": r.changed_part_category,
             "from": r.from_part_name, "to": r.to_part_name}
            for r in log
        ]
        explanation = external.generate_upgrade_explanation("negotiate", log_dicts)
        new_snapshot.explanation_text = explanation
        new_snapshot.save(update_fields=["explanation_text"])

        return _ok(_snapshot_to_response(session, new_snapshot, result_status, {
            "negotiation_log": log_dicts,
            "explanation_text": explanation,
        }))


class BranchBFrameView(APIView):
    """POST /api/v1/builds/{id}/branch-b/frame — 5.1"""

    @extend_schema(request=FrameUpgradeRequestSerializer, responses=BuildResultSerializer)
    def post(self, request, build_id):
        session = _get_session_or_404(build_id)
        serializer = FrameUpgradeRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        hz = serializer.validated_data["monitor_refresh_rate_hz"]
        session.monitor_refresh_rate_hz = hz
        session.save(update_fields=["monitor_refresh_rate_hz"])

        snapshot = session.current_snapshot
        games = list(session.games.all())
        # *** 확정(2026.07, 실사용자가 발견한 버그): 이 스냅샷의 FPS를 이미 예전에
        # 계산해둔 적이 있으면(예: 바로 직전 업그레이드의 "이후" 값으로 저장돼
        # 있으면) 그 값을 그대로 쓴다 — Gemini에 또 물어보면 같은 하드웨어인데도
        # 다른 값이 나올 수 있어서 "1단계 이후(146) ≠ 2단계 이전(85)" 같은 모순이
        # 생겼었다. 아직 한 번도 계산 안 해본 스냅샷(맨 처음 견적 등)일 때만 새로
        # 계산하고, 계산한 값은 이 스냅샷에도 저장해서 다음번엔 재사용되게 한다. ***
        if snapshot.estimated_fps is not None:
            current_fps = snapshot.estimated_fps
        else:
            fps_now = external.estimate_fps_with_gemini(snapshot.cpu, snapshot.gpu, games)
            current_fps = fps_now[0]["estimated_fps"] if fps_now else 0
            snapshot.estimated_fps = current_fps
            snapshot.save(update_fields=["estimated_fps"])

        # *** 확정(2026.07): "바로 다음 단계"(benchmark_score가 가장 근소하게 높은 것)를
        # 고르면, 카탈로그에 GPU가 많을수록 바로 위 단계와 점수 차이가 거의 없어서
        # FPS 개선폭이 항상 10% 미만으로 나와 업그레이드가 사실상 절대 안 되는
        # 문제가 있었다(반올림 오차 수준의 차이라 실질적 의미가 없었다). "확실히
        # 체감될 만큼(최소 15% 이상) 더 나은 GPU 중 제일 저렴한 것"을 찾도록 바꿨다.
        #
        # *** 재확정(2026.07, 실사용자가 발견한 심각한 버그): benchmark_score와 가격만
        # 보고 골라서, 케이스 길이나 PSU 파워 여유를 전혀 확인 안 하고 있었다 —
        # 그래서 "최종 확정"까지 간 견적에서 파워 여유 호환성 검사가 실패하는(GPU
        # 권장 전력이 PSU 용량을 넘는) 사고가 실제로 있었다. 이제 후보를 하나씩
        # 훑으면서 (1) 케이스 길이가 맞는지, (2) 지금 PSU로 충분한지 — 부족하면
        # 케이스에 맞는 가장 저렴한 PSU로 자동 교체 — 까지 확인하고, 그래도 답이
        # 없는 후보(케이스에 안 들어가거나, 그 파워를 감당할 PSU가 케이스에 아예
        # 안 들어가는 경우)는 건너뛰고 다음 후보로 넘어간다. ***
        MEANINGFUL_UPGRADE_MARGIN = 1.15
        gpu_candidates = PartGPU.objects.filter(
            benchmark_score__gte=(snapshot.gpu.benchmark_score or 0) * MEANINGFUL_UPGRADE_MARGIN,
            price_krw__isnull=False, is_mobile=False,
        ).order_by("price_krw")

        better_gpu = None
        upgraded_psu = snapshot.psu
        for candidate in gpu_candidates:
            if not check_gpu_length(candidate, snapshot.case):
                continue
            if check_power(candidate, snapshot.psu):
                better_gpu = candidate
                upgraded_psu = snapshot.psu
                break
            # *** 확정(2026.07, 실사용자가 발견한 버그): 예전엔 "파워만 보고 가장 싼
            # PSU"를 하나 찾은 다음 그 하나만 길이를 확인했다 — 그 "가장 싼" PSU가
            # 케이스에 안 맞으면(특히 투민시스템 TA20처럼 소형 케이스는 PSU 허용
            # 길이가 짧다) 바로 포기해버려서, 실제로는 파워도 충분하고 길이도 맞는
            # 더 저렴하지 않은 PSU가 카탈로그에 있어도 못 찾는 문제가 있었다(1000W
            # 이상 제품이 카탈로그에 많아도 다 "가장 싼 것"보다 길어서 놓칠 수 있음).
            # 이제 파워와 길이(check_psu_length와 똑같이 PSU_CABLE_MARGIN_MM 30mm
            # 여유 적용) 두 조건을 처음부터 같이 걸어서, 그 조건을 만족하는 것 중
            # 가장 저렴한 것을 찾는다. ***
            psu_candidates = PartPSU.objects.filter(
                wattage_w__gte=(candidate.recommended_psu_w or 0) * PSU_SAFETY_MARGIN_MULTIPLIER,
                price_krw__isnull=False,
            )
            if snapshot.case.max_psu_length_mm is not None:
                psu_candidates = psu_candidates.filter(
                    length_mm__lte=snapshot.case.max_psu_length_mm - PSU_CABLE_MARGIN_MM,
                )
            compatible_psu = psu_candidates.order_by("price_krw").first()
            if compatible_psu:
                better_gpu = candidate
                upgraded_psu = compatible_psu
                break
            # 이 GPU는 지금 케이스로 감당할 PSU가 없음 — 배제하고 다음 후보로

        if not better_gpu:
            _, remaining = evaluate_budget(snapshot.total_price_krw, session.budget_krw)
            return _ok(_snapshot_to_response(session, snapshot, "under_budget", {
                "action_taken": "none",
                "message": "더 이상 체감될 만큼 업그레이드할 GPU가 없습니다(케이스 크기나 PSU 파워 한계로 호환 가능한 후보가 없음).",
                "remaining_budget_krw": remaining,
            }))

        # *** 확정(2026.07): 예전엔 better_gpu를 CPU 자리에도 잘못 넣고 있었다
        # (CPU는 그대로 두고 GPU만 바뀐 상황을 계산해야 하는데, "GPU만 두 개"인
        # 상황을 계산해버려서 업그레이드 효과가 실제와 다르게 나왔다). ***
        fps_after = external.estimate_fps_with_gemini(snapshot.cpu, better_gpu, games)
        upgraded_fps = fps_after[0]["estimated_fps"] if fps_after else current_fps

        # *** 확정(2026.07, 실사용자가 발견한 버그): better_gpu는 반드시 benchmark_score가
        # 현재보다 15% 이상 높은 것만 고르는데도(위 MEANINGFUL_UPGRADE_MARGIN), 실제로
        # "개선폭 -16.7%"처럼 마이너스가 나오는 경우가 있었다 — Gemini가 실제로 연결된
        # 뒤로 나타난 증상인데, current/upgraded를 각각 별도 API 호출로 물어봐서
        # (같은 프롬프트 안에서 비교시키는 게 아니라) 호출마다 답이 조금씩 달라질 수
        # 있어서(temperature=0.2라 완전히 결정적이지 않음) 생긴 것으로 보인다. 우리가
        # 이미 "벤치마크 점수가 확실히 더 높은 GPU"만 골라놨으므로, 그 사실과 모순되는
        # (더 나은 GPU인데 FPS가 준) 결과는 신뢰하지 않고 결정론적 폴백 공식으로
        # 다시 계산해서 최소한 방향(더 나은 GPU → 같거나 더 높은 FPS)은 항상 보장한다. ***
        # *** 확정(2026.07, 실사용자가 재발견): 처음엔 "역전"(더 나은 GPU인데 FPS가
        # 줄어듦)만 잡았는데, 실제로는 "정확히 0% 차이"(더 나은 GPU인데 FPS가 완전히
        # 같음)도 나타났다 — 15% 이상 확실히 나은 GPU에서 정확히 0%가 나오는 것도
        # Gemini가 두 호출을 독립적으로 처리하면서 생기는 같은 종류의 비일관성일
        # 가능성이 높다(제대로 반영했다면 어느 정도는 차이가 나야 정상). 마이너스뿐
        # 아니라 "같거나 낮음"까지 넓혀서 잡는다. ***
        if upgraded_fps <= current_fps:
            logger.warning(
                "GPU 업그레이드 FPS 추정이 역전 또는 무변화(현재 %s -> 업그레이드 %s, GPU는 벤치마크 %s%% 더 높음) "
                "- 결정론적 폴백으로 재계산합니다.",
                current_fps, upgraded_fps, round(MEANINGFUL_UPGRADE_MARGIN * 100 - 100),
            )
            fallback_now = external._fallback_fps_from_benchmarks(snapshot.cpu, snapshot.gpu, games)
            fallback_after = external._fallback_fps_from_benchmarks(snapshot.cpu, better_gpu, games)
            current_fps = fallback_now[0]["estimated_fps"] if fallback_now else 0
            upgraded_fps = fallback_after[0]["estimated_fps"] if fallback_after else current_fps

        decision = evaluate_frame_upgrade(current_fps, upgraded_fps, hz)

        if decision["action_taken"] == "gpu_upgraded":
            new_combo = PartCombination(
                cpu=snapshot.cpu, gpu=better_gpu, motherboard=snapshot.motherboard,
                ram=snapshot.ram, psu=upgraded_psu, cooler=snapshot.cooler, case=snapshot.case,
            )
            new_snapshot = _create_snapshot(
                session, new_combo, BuildSnapshot.StepType.FRAME, storage=snapshot.storage, storage_hdd=snapshot.storage_hdd,
            )
            # 이번에 계산한 "업그레이드 후" FPS를 새 스냅샷에 저장해둔다 — 다음 번
            # 업그레이드 시도에서 이게 "현재 FPS"로 그대로 이어받아진다(재계산 안 함).
            new_snapshot.estimated_fps = upgraded_fps
            new_snapshot.save(update_fields=["estimated_fps"])
            status_, diff = evaluate_budget(new_snapshot.total_price_krw, session.budget_krw)
            explanation_changes = [{"changed_part": "gpu", "from": snapshot.gpu.name, "to": better_gpu.name}]
            if upgraded_psu.id != snapshot.psu.id:
                explanation_changes.append(
                    {"changed_part": "psu", "from": snapshot.psu.name, "to": upgraded_psu.name}
                )
            explanation = external.generate_upgrade_explanation(
                "frame", explanation_changes,
                fps_context={
                    "fps_before": current_fps, "fps_after": upgraded_fps,
                    "improvement_pct": decision["fps_improvement_pct"],
                    "monitor_refresh_rate_hz": hz,
                },
            )
            new_snapshot.explanation_text = explanation
            new_snapshot.save(update_fields=["explanation_text"])
            budget_extra = {"shortfall_krw": diff} if status_ == "over_budget" else {"remaining_budget_krw": diff}
            return _ok(_snapshot_to_response(session, new_snapshot, status_, {
                "action_taken": "gpu_upgraded",
                "fps_before": {"fps": current_fps}, "fps_after": {"fps": upgraded_fps},
                "fps_improvement_pct": decision["fps_improvement_pct"],
                "explanation_text": explanation,
                **budget_extra,
            }))

        _, remaining = evaluate_budget(snapshot.total_price_krw, session.budget_krw)
        return _ok(_snapshot_to_response(session, snapshot, "under_budget", {
            "action_taken": "none",
            "message": decision["message"], "fps_improvement_pct": decision["fps_improvement_pct"],
            "remaining_budget_krw": remaining,
        }))


class BranchBCapacityView(APIView):
    """POST /api/v1/builds/{id}/branch-b/capacity — 5.2"""

    @extend_schema(request=CapacityUpgradeRequestSerializer, responses=BuildResultSerializer)
    def post(self, request, build_id):
        session = _get_session_or_404(build_id)
        serializer = CapacityUpgradeRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target = serializer.validated_data["target"]

        snapshot = session.current_snapshot
        remaining_budget = session.budget_krw - snapshot.total_price_krw
        if remaining_budget <= 0:
            return _ok(_snapshot_to_response(session, snapshot, "under_budget", {
                "action_taken": "none",
                "message": "예산 여유가 없어 업그레이드할 수 없습니다.",
            }))

        if target == "ram":
            current_ram = snapshot.ram
            candidates = PartRAM.objects.filter(
                ddr_type=current_ram.ddr_type, capacity_gb__gt=current_ram.capacity_gb, price_krw__isnull=False,
            )
            # *** 확정(2026.07): 용량만 보고 고르면 저속 RAM으로 "용량은 늘고 속도는
            # 떨어지는" 업그레이드가 나올 수 있어, 현재 속도 이상만 후보로 남긴다.
            # (현재 RAM의 speed_mhz를 모르면 비교 불가하니 이 조건은 건너뛴다.) ***
            if current_ram.speed_mhz:
                candidates = candidates.filter(speed_mhz__gte=current_ram.speed_mhz)
            candidates = candidates.order_by("-capacity_gb", "-speed_mhz")
            # 트랙A 조건10(쿨러↔RAM 간섭) 재검증: 공랭일 때만 의미가 있다(track_a 함수가 수랭은 자동 통과 처리).
            affordable = [
                c for c in candidates
                if check_ram_cooler_clearance(c, snapshot.cooler)
                and (remaining_budget + (current_ram.price_krw or 0) - (c.price_krw or 0)) >= 0
            ]
            if not affordable:
                return _ok(_snapshot_to_response(session, snapshot, "under_budget", {
                    "action_taken": "none",
                    "message": "예산 내에서 업그레이드 가능한 RAM이 없습니다.",
                }))
            new_ram = affordable[0]  # 용량→속도 내림차순 중 첫 번째 = 예산 내 최대 용량(동률 시 최고속)
            combo = PartCombination(
                cpu=snapshot.cpu, gpu=snapshot.gpu, motherboard=snapshot.motherboard,
                ram=new_ram, psu=snapshot.psu, cooler=snapshot.cooler, case=snapshot.case,
            )
            new_snapshot = _create_snapshot(
                session, combo, BuildSnapshot.StepType.CAPACITY, storage=snapshot.storage, storage_hdd=snapshot.storage_hdd,
            )
            log_from, log_to = current_ram.name, new_ram.name

        else:  # target == "storage"
            current_storage = snapshot.storage
            if not current_storage:
                return _ok(_snapshot_to_response(session, snapshot, "under_budget", {
                    "action_taken": "none",
                    "message": "현재 저장장치 정보가 없습니다.",
                }))
            candidates = PartStorage.objects.filter(
                capacity_gb__gt=current_storage.capacity_gb, price_krw__isnull=False,
            )
            # *** 확정(2026.07): 용량만 보고 고르면 NVMe에서 더 큰 SATA로 "용량은 늘고
            # 인터페이스는 후퇴하는" 업그레이드가 나올 수 있어, 현재가 NVMe면 NVMe로만
            # 제한한다. 현재가 SATA면 SATA/NVMe 둘 다 동등하거나 개선이라 제한 없음. ***
            if current_storage.interface == "NVMe":
                candidates = candidates.filter(interface="NVMe")
            candidates = candidates.order_by("-capacity_gb")
            affordable = [
                c for c in candidates
                if (remaining_budget + (current_storage.price_krw or 0) - (c.price_krw or 0)) >= 0
            ]
            if not affordable:
                return _ok(_snapshot_to_response(session, snapshot, "under_budget", {
                    "action_taken": "none",
                    "message": "예산 내에서 업그레이드 가능한 저장장치가 없습니다.",
                }))
            new_storage = affordable[0]
            combo = PartCombination(
                cpu=snapshot.cpu, gpu=snapshot.gpu, motherboard=snapshot.motherboard,
                ram=snapshot.ram, psu=snapshot.psu, cooler=snapshot.cooler, case=snapshot.case,
            )
            new_snapshot = _create_snapshot(
                session, combo, BuildSnapshot.StepType.CAPACITY, storage=new_storage, storage_hdd=snapshot.storage_hdd,
            )
            log_from, log_to = current_storage.name, new_storage.name

        status_, diff = evaluate_budget(new_snapshot.total_price_krw, session.budget_krw)
        explanation = external.generate_upgrade_explanation(
            "capacity", [{"changed_part": target, "from": log_from, "to": log_to}]
        )
        new_snapshot.explanation_text = explanation
        new_snapshot.save(update_fields=["explanation_text"])
        extra = {
            "action_taken": f"{target}_upgraded",
            "upgrade": {"target": target, "from": log_from, "to": log_to},
            "explanation_text": explanation,
        }
        extra.update({"shortfall_krw": diff} if status_ == "over_budget" else {"remaining_budget_krw": diff})
        return _ok(_snapshot_to_response(session, new_snapshot, status_, extra))


class BranchBAddGameView(APIView):
    """POST /api/v1/builds/{id}/branch-b/add-game — 5.3"""

    @extend_schema(request=AddGameRequestSerializer, responses=BuildResultSerializer)
    def post(self, request, build_id):
        session = _get_session_or_404(build_id)
        serializer = AddGameRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_game = Game.objects.filter(id=serializer.validated_data["game_id"]).first()
        if not new_game:
            raise NotFound({"code": "GAME_NOT_FOUND", "message": "해당 게임을 찾을 수 없습니다."})

        sync_game_requirements(new_game)  # 4.1 지연 캐싱

        new_req = GameRequirement.objects.filter(
            game=new_game, spec_tier=GameRequirement.SpecTier.RECOMMENDED, matched_cpu__isnull=False,
        ).first()
        if not new_req:
            return _ok({"status": "no_matching_product", "message": "해당하는 상품을 찾을 수 없습니다"})

        snapshot = session.current_snapshot
        # 5.3 확정 규칙: 기존 사양과 신규 게임 요구사양 중 더 높은 쪽(최댓값)을 채택
        target_cpu_score = merge_game_requirements(
            snapshot.cpu.benchmark_score or 0, new_req.matched_cpu.benchmark_score or 0
        )
        target_gpu_score = merge_game_requirements(
            snapshot.gpu.benchmark_score or 0, new_req.matched_gpu.benchmark_score or 0
        )
        target_cpu = PartCPU.objects.filter(
            benchmark_score__gte=target_cpu_score, is_mobile=False
        ).order_by("benchmark_score").first() or snapshot.cpu
        target_gpu = PartGPU.objects.filter(
            benchmark_score__gte=target_gpu_score, is_mobile=False
        ).order_by("benchmark_score").first() or snapshot.gpu

        # 5.3 확정 규칙: RAM 요구 용량도 기존과 신규 게임 요구 중 더 높은 쪽(최댓값)을 채택
        existing_ram_gb = snapshot.ram.capacity_gb if snapshot.ram else 0
        ram_gb_required = merge_game_requirements(existing_ram_gb, new_req.ram_gb_required or 0)

        best, best_diagnostics = _best_combo_for(
            target_cpu, target_gpu, session.cooling_option, session.placement_option, session.rgb_option,
            ram_gb_required=ram_gb_required,
        )
        if not best:
            return _ok({
                "status": "no_matching_product",
                "message": "해당하는 상품을 찾을 수 없습니다",
                "diagnostics": _summarize_diagnostics(best_diagnostics),
            })

        # 5.3 확정 규칙: 저장장치도 기존 용량과 신규 게임 요구 용량 중 더 높은 쪽(최댓값)을 채택.
        # 게임의 storage_gb_required는 SSD 쪽 요구량으로 취급한다(_merge_target_requirements와
        # 동일한 방침). HDD는 게임 추가로 새로 요구되지 않으므로 기존 걸 그대로 이어간다.
        existing_ssd_gb = snapshot.storage.capacity_gb if snapshot.storage else 0
        ssd_gb_required = merge_game_requirements(existing_ssd_gb, new_req.storage_gb_required or 0)
        ssd, _ = _select_storage_combo(ssd_gb_required, 0)
        ssd = ssd or snapshot.storage

        BuildSessionGame.objects.get_or_create(
            build_session=session, game=new_game, defaults={"added_via": "5.3_add_game"}
        )
        new_snapshot = _create_snapshot(
            session, best, BuildSnapshot.StepType.ADD_GAME, storage=ssd, storage_hdd=snapshot.storage_hdd,
        )
        status_, diff = evaluate_budget(new_snapshot.total_price_krw, session.budget_krw)
        extra = {"shortfall_krw": diff} if status_ == "over_budget" else {"remaining_budget_krw": diff}
        return _ok(_snapshot_to_response(session, new_snapshot, status_, extra))


class BuildRevertView(APIView):
    """POST /api/v1/builds/{id}/revert"""

    @extend_schema(request=None, responses=BuildResultSerializer)
    def post(self, request, build_id):
        session = _get_session_or_404(build_id)
        current = session.snapshots.filter(is_current=True).first()
        if not current:
            raise ValidationError({"code": "NO_SNAPSHOT_TO_REVERT", "message": "되돌릴 스냅샷이 없습니다."})

        # *** 확정(2026.07): 예전엔 "현재 스냅샷만 빼고 전체 중 제일 최근 것"을 골라서,
        # 1→2→3→4로 업그레이드한 뒤 되돌리기를 반복하면 4→3→4→3... 으로 왔다갔다
        # 하는 사고가 있었다. 되돌린 뒤(3이 현재가 됨)에도 "전체 중 제일 최근"을 다시
        # 찾으면 시간상 더 나중에 만들어진 4가 다시 걸리기 때문이었다. "현재보다
        # 시간상 이전인 것 중 제일 최근 것"으로 한정해서 1→2→3→4로 만든 순서를
        # 4→3→2→1로 정확히 거슬러 올라가도록 고쳤다. ***
        previous = (
            session.snapshots.exclude(id=current.id)
            .filter(created_at__lt=current.created_at)
            .order_by("-created_at")
            .first()
        )
        if not previous:
            raise ValidationError({"code": "NO_SNAPSHOT_TO_REVERT", "message": "되돌릴 이전 스냅샷이 없습니다."})

        current.is_current = False
        current.save(update_fields=["is_current"])
        previous.is_current = True
        previous.save(update_fields=["is_current"])

        status_, diff = evaluate_budget(previous.total_price_krw, session.budget_krw)
        return _ok(_snapshot_to_response(session, previous, status_))


class BuildFinalizeView(APIView):
    """POST /api/v1/builds/{id}/finalize"""

    @extend_schema(request=None, responses=BuildResultSerializer)
    def post(self, request, build_id):
        session = _get_session_or_404(build_id)
        if session.status == BuildSession.Status.COMPLETED:
            raise ValidationError({"code": "SESSION_ALREADY_FINALIZED", "message": "이미 확정된 견적입니다."})

        snapshot = session.current_snapshot
        # *** 확정(2026.07, 실사용자 요청): AI 종합 검수를 한 번도 통과 못 한
        # 스냅샷(보통 Gemini 호출 자체가 실패했던 경우)은 최종 확정을 막는다.
        # 검수에서 나온 지적을 전부 고칠 필요는 없다 — "검수 자체는 실행됐다"가
        # 조건이다(문제 없음/개선 여지 있음 둘 다 통과, 검수 전만 막힘). ***
        if snapshot.ai_review_status == BuildSnapshot.AIReviewStatus.NOT_REVIEWED:
            raise ValidationError({
                "code": "AI_REVIEW_REQUIRED",
                "message": "AI 종합 검수를 아직 완료하지 못했습니다. 잠시 후 다시 시도해주세요.",
            })
        games = list(session.games.all())
        fps_summary = external.estimate_fps_with_gemini(snapshot.cpu, snapshot.gpu, games)
        explanation = external.generate_build_explanation(
            snapshot.as_parts_dict(), session.budget_krw, fps_summary
        )
        snapshot.estimated_fps_summary = fps_summary
        snapshot.explanation_text = explanation
        snapshot.save(update_fields=["estimated_fps_summary", "explanation_text"])

        session.status = BuildSession.Status.COMPLETED
        session.save(update_fields=["status"])

        return _ok(_snapshot_to_response(session, snapshot, "completed", {
            "fps_summary": fps_summary, "explanation_text": explanation,
        }))


class BuildAIReviewApplyView(APIView):
    """
    POST /api/v1/builds/{id}/ai-review/apply — [신설, 2026.07 실사용자 요청]
    AI 종합 검수(ai_review_feedback)에서 나온 이슈 중 하나를 사용자가 선택해서
    적용한다. choice="keep"이면 "그대로 유지하기로 확인했다"는 의미로 그 이슈를
    해결된 것으로 표시만 한다(새 스냅샷 없이 목록에서만 제거). choice가
    "upgrade"/"downgrade"면 그 이슈의 options에 들어있는 실제 카탈로그 대체
    부품으로 교체한 새 스냅샷을 만든다.
    """

    @extend_schema(request=AIReviewApplyRequestSerializer, responses=BuildResultSerializer)
    def post(self, request, build_id):
        session = _get_session_or_404(build_id)
        serializer = AIReviewApplyRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        category = serializer.validated_data["category"]
        choice = serializer.validated_data["choice"]

        snapshot = session.current_snapshot
        feedback = snapshot.ai_review_feedback or []
        issue = next((i for i in feedback if i["category"] == category), None)
        if issue is None:
            raise NotFound({"code": "AI_REVIEW_ISSUE_NOT_FOUND", "message": "해당 항목에 대한 검수 지적이 없습니다."})

        if choice == "keep":
            # "그대로 유지" 선택 — 현재 스냅샷의 이슈 목록에서 이 항목만 제거해 확인 처리한다.
            remaining = [i for i in feedback if i["category"] != category]
            snapshot.ai_review_feedback = remaining
            snapshot.ai_review_status = (
                BuildSnapshot.AIReviewStatus.HAS_ISSUES if remaining else BuildSnapshot.AIReviewStatus.NO_ISSUES
            )
            snapshot.save(update_fields=["ai_review_feedback", "ai_review_status"])
            return _ok(_snapshot_to_response(session, snapshot, "under_budget", {"action_taken": "ai_review_kept"}))

        option = issue.get("options", {}).get(choice)
        if not option:
            raise ValidationError({
                "code": "AI_REVIEW_OPTION_NOT_AVAILABLE",
                "message": f"이 항목에는 '{choice}' 선택지가 없습니다.",
            })

        alt_model = {
            "cpu": PartCPU, "gpu": PartGPU, "motherboard": PartMotherboard, "ram": PartRAM,
            "storage": PartStorage, "psu": PartPSU, "cooler": PartCooler, "case": PartCase,
        }[category]
        alt_part = alt_model.objects.filter(id=option["id"]).first()
        if not alt_part:
            raise NotFound({"code": "PART_NOT_FOUND", "message": "제안된 대체 부품을 더 이상 찾을 수 없습니다."})

        combo_kwargs = dict(
            cpu=snapshot.cpu, gpu=snapshot.gpu, motherboard=snapshot.motherboard, ram=snapshot.ram,
            psu=snapshot.psu, cooler=snapshot.cooler, case=snapshot.case,
        )
        # *** 확정(2026.07, 실사용자가 발견한 크래시): storage는 PartCombination의
        # 필드가 아니다(SSD+HDD 별도 관리) — combo_kwargs에 넣으면 PartCombination
        # 생성 시 TypeError. storage 카테고리는 _create_snapshot에 별도 인자로 넘긴다. ***
        new_storage = snapshot.storage
        new_storage_hdd = snapshot.storage_hdd
        if category == "storage":
            new_storage = alt_part
        else:
            combo_kwargs[category] = alt_part
        new_combo = PartCombination(**combo_kwargs)
        new_snapshot = _create_snapshot(
            session, new_combo, BuildSnapshot.StepType.NEGOTIATE,
            storage=new_storage, storage_hdd=new_storage_hdd,
        )
        # 방금 반영한 이슈는 새 스냅샷의 검수 결과(_run_ai_review가 이미 새로 채움)에서
        # 굳이 다시 안 걸러도 된다 — 부품이 실제로 바뀌었으니 재검수 결과를 그대로 신뢰한다.
        status_, diff = evaluate_budget(new_snapshot.total_price_krw, session.budget_krw)
        budget_extra = {"shortfall_krw": diff} if status_ == "over_budget" else {"remaining_budget_krw": diff}
        return _ok(_snapshot_to_response(session, new_snapshot, status_, {
            "action_taken": "ai_review_applied",
            "changed_part": {"category": category, "from": issue["current_part"]["name"], "to": alt_part.name},
            **budget_extra,
        }))


class OwnedPartsResolveView(APIView):
    """
    [신설] 보유 부품 기반 견적 1단계 — 카테고리별 자유 텍스트를 카탈로그/단종
    캐시와 매칭해 확인용 후보를 돌려준다. 이 시점에는 아무것도 확정/저장하지
    않는다(프론트가 사용자에게 "이게 맞나요?" 확인을 받는 용도).

    카탈로그에도 단종 캐시에도 없어 needs_scrape=True로 나온 카테고리는,
    프론트에서 사용자가 "다나와에서 찾아줘"를 누르면 OwnedPartsScrapeView로
    다시 요청해서 스펙만 새로 긁어와야 한다(이 뷰 자체는 스크래핑하지 않는다
    — 매 요청마다 자동으로 외부 스크래핑이 걸리면 오탈자 하나에도 다나와에
    불필요한 요청이 나가기 때문에, 명시적으로 사용자가 요청했을 때만 한다).
    """

    @extend_schema(request=OwnedPartsResolveRequestSerializer, responses=None)
    def post(self, request):
        serializer = OwnedPartsResolveRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        results = {}
        for category in ("cpu", "gpu", "motherboard", "ram", "storage", "psu", "cooler", "case"):
            text = data.get(category, "")
            results[category] = owned_parts.find_owned_candidates(category, text)

        return _ok({"budget_krw": data["budget_krw"], "fields": results})


class OwnedPartsScrapeView(APIView):
    """
    [신설] 보유 부품 기반 견적 — 카탈로그/단종 캐시 둘 다에 없는 부품을 사용자가
    명시적으로 요청했을 때만 다나와에서 스펙을 긁어와 DiscontinuedPart로 저장한다.
    """

    @extend_schema(request=None, responses=None)
    def post(self, request):
        category = request.data.get("category")
        text = request.data.get("input", "")
        if category not in owned_parts._CATEGORY_MODELS or not text.strip():
            raise ValidationError({"code": "INVALID_INPUT", "message": "category와 input이 필요합니다."})

        discontinued = owned_parts.scrape_and_cache_discontinued(category, text.strip())
        if not discontinued:
            return _ok({
                "found": False,
                "message": "다나와에서 해당 부품을 찾지 못했습니다. 직접 후보 중에서 골라주시거나 새로 구매로 진행해주세요.",
            })
        return _ok({
            "found": True,
            "candidate": {"id": discontinued.id, "name": discontinued.name, "confidence": 1.0, "source": "discontinued"},
        })


class OwnedPartsConfirmView(APIView):
    """
    [신설] 보유 부품 기반 견적 2단계 — 사용자가 확정한 보유 부품(카탈로그 또는
    단종 캐시)을 고정한 채, 빈 카테고리를 예산 내 호환 신제품으로 채워 견적을
    낸다.

    확정된 부품이 전부 "실제 카탈로그" 출처면(단종 캐시가 하나도 안 섞이면)
    기존 견적 생성 흐름과 완전히 동일한 BuildSession/BuildSnapshot을 만들어서
    _snapshot_to_response로 응답한다 — 그러면 프론트가 기존 업그레이드
    (/branch-b/frame, /branch-b/capacity)·되돌리기·최종확정 엔드포인트를
    build_session_id로 그대로 재사용할 수 있고, 호환성 리포트도 자동으로
    같이 들어온다(_snapshot_to_response가 이미 그렇게 처리함).

    단종 캐시 부품이 하나라도 섞이면(BuildSnapshot의 FK가 실제 카탈로그만
    가리킬 수 있어 세션을 못 만든다) 세션 없이 호환성 리포트만 직접 계산해서
    돌려준다 — 이 경우 업그레이드/되돌리기는 지원하지 않는다(알려진 범위 제한).
    """

    @extend_schema(request=OwnedPartsConfirmRequestSerializer, responses=None)
    def post(self, request):
        serializer = OwnedPartsConfirmRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        budget_krw = data["budget_krw"]

        owned = {}
        for category in ("cpu", "gpu", "motherboard", "ram", "storage", "psu", "cooler", "case"):
            choice = data.get(category)
            if not choice:
                continue
            part = owned_parts.resolve_confirmed_part(category, choice)
            if part:
                owned[category] = part

        result = owned_parts.fill_missing_slots(owned, budget_krw)
        if not result["ok"]:
            return _ok({
                "status": "incompatible_or_over_budget",
                "budget_krw": budget_krw,
                "message": result["reason"],
                "required_krw": result.get("required_krw"),
            })

        parts = result["parts"]
        has_discontinued = any(p.source == "discontinued" for p in parts.values())

        if not has_discontinued:
            # 전부 실제 카탈로그 부품 — 기존 견적 생성과 완전히 같은 세션/스냅샷을 만들어서
            # 업그레이드·되돌리기·호환성 리포트를 기존 인프라 그대로 재사용한다.
            instances = {
                category: owned_parts._CATEGORY_MODELS[category].objects.get(id=p.source_id)
                for category, p in parts.items()
            }
            session = BuildSession.objects.create(
                budget_krw=budget_krw,
                placement_option=BuildSession.Placement.ANY,
                rgb_option=BuildSession.RGBOption.NORMAL,
                cooling_option=instances["cooler"].cooling_type,
            )
            total_price_krw = sum((i.price_krw or 0) for i in instances.values())
            snapshot = BuildSnapshot.objects.create(
                build_session=session, step_type=BuildSnapshot.StepType.INITIAL,
                cpu=instances["cpu"], gpu=instances["gpu"], motherboard=instances["motherboard"],
                ram=instances["ram"], storage=instances["storage"], psu=instances["psu"],
                cooler=instances["cooler"], case=instances["case"],
                total_price_krw=total_price_krw,
            )
            return _ok(_snapshot_to_response(session, snapshot, "under_budget", {
                "action_taken": "none",
                "remaining_budget_krw": result["remaining_budget_krw"],
                "owned_categories": [c for c, p in parts.items() if p.is_owned],
            }))

        # 단종 부품이 섞임 — 세션은 못 만들지만 호환성 리포트는 PartLike로 직접 계산해서 보여준다.
        combo = PartCombination(
            cpu=parts["cpu"], gpu=parts["gpu"], motherboard=parts["motherboard"],
            ram=parts["ram"], psu=parts["psu"], cooler=parts["cooler"], case=parts["case"],
        )
        parts_out = {
            category: {
                "name": p.name, "price_krw": p.price_krw, "is_owned": p.is_owned,
                "source": p.source, "source_id": p.source_id,
            }
            for category, p in parts.items()
        }
        return _ok({
            "status": "ok",
            "build_session_id": None,  # 단종 부품 포함 — 업그레이드/되돌리기 미지원
            "budget_krw": budget_krw,
            "to_buy_cost_krw": result["to_buy_cost_krw"],
            "remaining_budget_krw": result["remaining_budget_krw"],
            "parts": parts_out,
            "compatibility_report": build_compatibility_report(combo),
            "upgrade_unavailable_reason": "단종/미판매 부품이 포함된 견적이라 업그레이드는 지원하지 않습니다.",
        })


def _get_session_or_404(build_id) -> BuildSession:
    session = BuildSession.objects.filter(id=build_id).first()
    if not session:
        raise NotFound({"code": "BUILD_SESSION_NOT_FOUND", "message": "견적 세션을 찾을 수 없습니다."})
    return session
