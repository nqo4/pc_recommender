"""
근거: API명세서.md 3장(상세 명세)
관련 요구사항: SFR-002, SFR-003, SFR-005, SFR-006

*** 참고 ***
게임 요구사양(GameRequirement)은 기능1(Steam 파싱)이 미리 채워둔다고 가정한다.
이 스캐폴드에는 파싱 자체가 아직 없으므로, 실제 사용 전 Django admin이나
management command로 GameRequirement.matched_cpu/matched_gpu 를 채운
샘플 데이터가 필요하다. (apps/builds/management/commands/seed_demo_data.py 참고)
"""
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.exceptions import NotFound, ValidationError
from drf_spectacular.utils import extend_schema
from django.db.models import Q

from apps.games.models import Game, GameRequirement
from apps.parts.models import PartCPU, PartGPU, PartMotherboard, PartRAM, PartStorage, PartPSU, PartCooler, PartCase
from apps.parts.serializers import BuildPartsSerializer

from .models import BuildSession, BuildSessionGame, BuildSnapshot
from .serializers import (
    BuildCreateRequestSerializer, FrameUpgradeRequestSerializer,
    CapacityUpgradeRequestSerializer, AddGameRequestSerializer, BuildResultSerializer,
)
from .services.track_a import (
    find_compatible_combinations, PartCombination, check_ram_cooler_clearance, build_compatibility_report,
)
from .services.budget import (
    evaluate_budget, check_minimum_spec_floor, negotiate,
    evaluate_frame_upgrade, merge_game_requirements, has_upgrade_room,
)
from .services import external
from .services.steam import sync_game_requirements


def _ok(data):
    return Response({"success": True, "data": data, "error": None})


def _best_combo_for(target_cpu, target_gpu, cooling_option, placement_option, rgb_option, ram_gb_required=0):
    """
    SFR-005 반영: RGB 옵션에 따라 쿨러/케이스 후보를 필터링한다.
    - 없음: RGB 부품 완전 제외(엄격)
    - 화려: RGB 부품이 있으면 그것만 우선 사용, 없으면 전체로 폴백
    - 보통: 필터 없음(가성비 우선, 최저가 선택은 아래 min()에서 자연히 처리됨)

    ram_gb_required: 게임 요구사양의 RAM 용량 하한. 이전 버전은 이 값을 아예 반영하지 않아
    용량이 부족한 RAM도 "가장 싸다"는 이유만으로 선택될 수 있었다(잠재적 버그).

    가격이 없는(price_krw is null) 부품은 전부 후보에서 제외한다. 예전에는
    total_price_krw 계산에서 (price_krw or 0)으로 처리해서, 가격을 못 받아온
    부품이 오히려 "0원"이라 최저가로 잘못 선택될 수 있었다(진짜 버그).

    반환값: (선택된 조합 또는 None, 진단 정보 dict) — 조합을 하나도 못 찾았을 때
    "왜 못 찾았는지"를 API 응답에 노출하기 위해 find_compatible_combinations의
    조건별 탈락 집계를 그대로 같이 반환한다(기능6 확정).
    """
    cooler_qs = PartCooler.objects.filter(price_krw__isnull=False)
    case_qs = PartCase.objects.filter(price_krw__isnull=False)
    ram_qs = PartRAM.objects.filter(capacity_gb__gte=ram_gb_required, price_krw__isnull=False)

    if rgb_option == "없음":
        cooler_qs = cooler_qs.filter(has_rgb=False)
        case_qs = case_qs.filter(has_rgb_panel=False)

    combos, diagnostics = find_compatible_combinations(
        cpu_qs=PartCPU.objects.filter(
            benchmark_score__gte=(target_cpu.benchmark_score or 0), price_krw__isnull=False, is_mobile=False,
        ),
        # *** 확정(2026.07): 예전엔 GPU를 target_gpu.id 딱 하나로 고정해서, 그 GPU가
        # 케이스에 안 들어가는 등 물리적으로 안 맞으면 다른 대안을 찾아보지도 않고
        # 바로 "매칭 실패"로 끝났다. CPU처럼 "요구 벤치마크 점수 이상" 범위로 넓혀서,
        # 원래 목표 GPU가 안 맞으면 동급 이상의 다른 GPU로 자동으로 대체 시도하게 한다
        # (find_compatible_combinations가 gpu_qs 전체를 순회하며 맞는 조합을 찾는다). ***
        gpu_qs=PartGPU.objects.filter(
            benchmark_score__gte=(target_gpu.benchmark_score or 0), price_krw__isnull=False, is_mobile=False,
        ),
        motherboard_qs=PartMotherboard.objects.filter(price_krw__isnull=False),
        ram_qs=ram_qs,
        psu_qs=PartPSU.objects.filter(price_krw__isnull=False),
        cooler_qs=cooler_qs,
        case_qs=case_qs,
        cooling_option=cooling_option,
        placement_tags=[placement_option],
    )

    if rgb_option == "화려":
        # 케이스는 seed 데이터상 RGB 패널 하나뿐이라 항상 조건을 만족해버려서,
        # "쿨러 OR 케이스" 방식으로는 실제 RGB 선호가 반영되지 않았다(케이스만으로 통과).
        # 그래서 화려 옵션의 실질적 차이를 만드는 "쿨러 자체가 RGB인지"로 좁힌다.
        rgb_combos = [c for c in combos if c.cooler.has_rgb]
        if rgb_combos:
            combos = rgb_combos  # RGB 쿨러 조합이 존재하면 그중에서만 선택(우선 매칭)

    if not combos:
        return None, diagnostics
    return min(combos, key=lambda c: c.total_price_krw), diagnostics


_DIAGNOSTIC_LABELS_KO = {
    "motherboard_no_matching_cpu_or_ram": "소켓/RAM타입에 맞는 CPU 또는 RAM이 카탈로그에 없음",
    "gpu_length_exceeds_case": "GPU 길이가 케이스에 안 맞음(또는 치수 데이터 없음)",
    "cooler_height_exceeds_case": "공랭 쿨러 높이가 케이스에 안 맞음(또는 치수 데이터 없음)",
    "radiator_not_supported_by_case": "라디에이터 크기를 케이스가 지원 안 함(또는 데이터 없음)",
    "psu_length_exceeds_case": "PSU 길이가 케이스에 안 맞음(또는 치수 데이터 없음)",
    "psu_power_insufficient": "PSU 출력이 GPU 권장 파워(×1.3 안전마진) 미만",
    "ram_cooler_clearance_conflict": "RAM 히트싱크가 쿨러와 물리적으로 부딪힘",
}


def _summarize_diagnostics(diagnostics: dict) -> list[dict]:
    """탈락 집계를 프론트엔드에 보여줄 수 있는 형태(0건 제외, 많은 순 정렬)로 정리한다."""
    items = [
        {"reason_code": key, "reason_label": _DIAGNOSTIC_LABELS_KO.get(key, key), "count": count}
        for key, count in diagnostics.items()
        if key != "total_evaluated" and count > 0
    ]
    return sorted(items, key=lambda x: x["count"], reverse=True)


def _select_storage(min_gb: int | None):
    """DAR-002 기준 저장장치 선택: 요구 용량 이상 & 가격이 있는 것 중 최저가."""
    qs = PartStorage.objects.filter(price_krw__isnull=False)
    if min_gb:
        qs = qs.filter(capacity_gb__gte=min_gb)
    return qs.order_by("price_krw").first()


def _snapshot_to_response(session: BuildSession, snapshot: BuildSnapshot, status: str, extra: dict | None = None):
    parts_serializer = BuildPartsSerializer({
        "cpu": snapshot.cpu, "gpu": snapshot.gpu, "motherboard": snapshot.motherboard,
        "ram": snapshot.ram, "storage": snapshot.storage, "psu": snapshot.psu,
        "cooler": snapshot.cooler, "case": snapshot.case,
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
    if extra:
        data.update(extra)
    return data


def _create_snapshot(session, combo: PartCombination, step_type, mark_current=True, storage=None):
    if mark_current:
        session.snapshots.filter(is_current=True).update(is_current=False)
    total_price = combo.total_price_krw + ((storage.price_krw or 0) if storage else 0)
    return BuildSnapshot.objects.create(
        build_session=session, step_type=step_type,
        cpu=combo.cpu, gpu=combo.gpu, motherboard=combo.motherboard, ram=combo.ram,
        storage=storage, psu=combo.psu, cooler=combo.cooler, case=combo.case,
        total_price_krw=total_price, is_current=mark_current,
    )


class BuildCreateView(APIView):
    """POST /api/v1/builds — 기능2 처리순서 1~5 + 기능6 최초 분기"""

    @extend_schema(request=BuildCreateRequestSerializer, responses=BuildResultSerializer)
    def post(self, request):
        serializer = BuildCreateRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data

        # 프론트엔드가 game_id(내부 PK)를 보내든 steam_app_id(예: 1245620)를 보내든
        # 둘 다 받아준다 — 검색 응답에 두 값이 같이 노출되다 보니 프론트에서 헷갈리기 쉽다.
        requested_ids = d["game_ids"]
        games = list(
            Game.objects.filter(
                Q(id__in=requested_ids) | Q(steam_app_id__in=[str(x) for x in requested_ids])
            )
        )
        if len(games) != len(requested_ids):
            raise NotFound({"code": "GAME_NOT_FOUND", "message": "해당 게임을 찾을 수 없습니다."})

        # 4.1 지연 캐싱: DB에 유효한 요구사양이 없으면 Steam API를 호출해 새로 파싱·매칭한다.
        for g in games:
            sync_game_requirements(g)

        recommended = GameRequirement.objects.filter(
            game__in=games, spec_tier=GameRequirement.SpecTier.RECOMMENDED,
            matched_cpu__isnull=False, matched_gpu__isnull=False,
        ).select_related("matched_cpu", "matched_gpu")
        minimum = GameRequirement.objects.filter(
            game__in=games, spec_tier=GameRequirement.SpecTier.MINIMUM,
            matched_cpu__isnull=False, matched_gpu__isnull=False,
        ).select_related("matched_cpu", "matched_gpu")

        if not minimum.exists():
            return _ok({
                "status": "no_matching_product",
                "message": "해당 게임의 요구사양(최소 사양)을 확인할 수 없습니다",
            })

        # *** 확정(2026.07): Steam이 "추천 사양"을 아예 안 주는 게임이 꽤 있다(특히 오래되거나
        # 가벼운 게임). 예전 코드는 추천 사양이 없으면 최소 사양이 있어도 무조건 실패로
        # 처리했다 — 이제는 추천 사양이 없으면 최소 사양을 목표(target) 기준으로도
        # 같이 쓴다(사실상 "추천=최소"로 견적을 만든다). ***
        recommended_missing = not recommended.exists()
        effective_recommended = minimum if recommended_missing else recommended

        # 다중 게임 통합: 항목별 최댓값 채택 (기능2 확정 규칙)
        target_cpu = max(effective_recommended, key=lambda r: r.matched_cpu.benchmark_score or 0).matched_cpu
        target_gpu = max(effective_recommended, key=lambda r: r.matched_gpu.benchmark_score or 0).matched_gpu
        minimum_cpu = max(minimum, key=lambda r: r.matched_cpu.benchmark_score or 0).matched_cpu
        minimum_gpu = max(minimum, key=lambda r: r.matched_gpu.benchmark_score or 0).matched_gpu
        storage_gb_required = max(
            (r.storage_gb_required or 0 for r in effective_recommended), default=0
        )
        ram_gb_required = max((r.ram_gb_required or 0 for r in effective_recommended), default=0)
        minimum_ram_gb = max((r.ram_gb_required or 0 for r in minimum), default=0)
        minimum_storage_gb = max((r.storage_gb_required or 0 for r in minimum), default=0)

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

        storage = _select_storage(storage_gb_required)
        total_price = best.total_price_krw + ((storage.price_krw or 0) if storage else 0)
        status_, diff = evaluate_budget(total_price, d["budget_krw"])

        if status_ == "over_budget":
            minimum_best, _minimum_diagnostics = _best_combo_for(
                minimum_cpu, minimum_gpu, d["cooling_option"], d["placement_option"], d["rgb_option"],
                ram_gb_required=minimum_ram_gb,
            )
            if minimum_best:
                minimum_storage = _select_storage(minimum_storage_gb)
                minimum_total = minimum_best.total_price_krw + ((minimum_storage.price_krw or 0) if minimum_storage else 0)
                floor = check_minimum_spec_floor(minimum_total, d["budget_krw"])
                if floor:
                    return _ok({**floor, "budget_krw": d["budget_krw"], "build_session_id": None})

        session = BuildSession.objects.create(
            budget_krw=d["budget_krw"], placement_option=d["placement_option"],
            rgb_option=d["rgb_option"], cooling_option=d["cooling_option"],
            status=BuildSession.Status.IN_PROGRESS,
        )
        for g in games:
            BuildSessionGame.objects.create(build_session=session, game=g, added_via="initial")

        snapshot = _create_snapshot(session, best, BuildSnapshot.StepType.INITIAL, storage=storage)

        extra = {"shortfall_krw": diff} if status_ == "over_budget" else {"remaining_budget_krw": diff}
        if recommended_missing:
            extra["note"] = "이 게임은 Steam이 추천 사양을 제공하지 않아 최소 사양 기준으로 견적을 구성했습니다."
        return _ok(_snapshot_to_response(session, snapshot, status_, extra))


class BuildDetailView(APIView):
    """GET /api/v1/builds/{id}"""

    @extend_schema(responses=BuildResultSerializer)
    def get(self, request, build_id):
        session = _get_session_or_404(build_id)
        snapshot = session.current_snapshot
        if not snapshot:
            raise NotFound({"code": "BUILD_SESSION_NOT_FOUND", "message": "견적 정보를 찾을 수 없습니다."})
        return _ok(_snapshot_to_response(session, snapshot, session.status))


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
        new_snapshot = _create_snapshot(session, combo, BuildSnapshot.StepType.ADD_BUDGET, storage=current.storage)
        return _ok(_snapshot_to_response(session, new_snapshot, "completed"))


class BranchANegotiateView(APIView):
    """POST /api/v1/builds/{id}/branch-a/negotiate — 4.2 (4단계 타협)"""

    @extend_schema(request=None, responses=BuildResultSerializer)
    def post(self, request, build_id):
        session = _get_session_or_404(build_id)
        snapshot = session.current_snapshot
        combo = PartCombination(
            cpu=snapshot.cpu, gpu=snapshot.gpu, motherboard=snapshot.motherboard,
            ram=snapshot.ram, psu=snapshot.psu, cooler=snapshot.cooler, case=snapshot.case,
        )

        game_ids = session.games.values_list("id", flat=True)
        minimum_reqs = GameRequirement.objects.filter(
            game_id__in=game_ids, spec_tier=GameRequirement.SpecTier.MINIMUM, matched_cpu__isnull=False,
        )
        minimum_cpu = max(minimum_reqs, key=lambda r: r.matched_cpu.benchmark_score or 0).matched_cpu
        minimum_gpu = max(minimum_reqs, key=lambda r: r.matched_gpu.benchmark_score or 0).matched_gpu
        ram_gb_floor = max((r.ram_gb_required or 0 for r in minimum_reqs), default=0)
        storage_gb_floor = max((r.storage_gb_required or 0 for r in minimum_reqs), default=0)

        new_combo, new_storage, log = negotiate(
            combo, session.budget_krw, minimum_cpu, minimum_gpu,
            storage=snapshot.storage, ram_gb_floor=ram_gb_floor, storage_gb_floor=storage_gb_floor,
        )
        new_snapshot = _create_snapshot(session, new_combo, BuildSnapshot.StepType.NEGOTIATE, storage=new_storage)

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
        fps_now = external.estimate_fps_with_gemini(snapshot.cpu, snapshot.gpu, games)
        current_fps = fps_now[0]["estimated_fps"] if fps_now else 0

        # *** 확정(2026.07): "바로 다음 단계"(benchmark_score가 가장 근소하게 높은 것)를
        # 고르면, 카탈로그에 GPU가 많을수록 바로 위 단계와 점수 차이가 거의 없어서
        # FPS 개선폭이 항상 10% 미만으로 나와 업그레이드가 사실상 절대 안 되는
        # 문제가 있었다(반올림 오차 수준의 차이라 실질적 의미가 없었다). "확실히
        # 체감될 만큼(최소 15% 이상) 더 나은 GPU 중 제일 저렴한 것"을 찾도록 바꿨다. ***
        MEANINGFUL_UPGRADE_MARGIN = 1.15
        better_gpu = PartGPU.objects.filter(
            benchmark_score__gte=(snapshot.gpu.benchmark_score or 0) * MEANINGFUL_UPGRADE_MARGIN,
            price_krw__isnull=False, is_mobile=False,
        ).order_by("price_krw").first()

        if not better_gpu:
            return _ok(_snapshot_to_response(session, snapshot, "under_budget", {
                "action_taken": "none",
                "message": "더 이상 체감될 만큼 업그레이드할 GPU가 없습니다.",
            }))

        # *** 확정(2026.07): 예전엔 better_gpu를 CPU 자리에도 잘못 넣고 있었다
        # (CPU는 그대로 두고 GPU만 바뀐 상황을 계산해야 하는데, "GPU만 두 개"인
        # 상황을 계산해버려서 업그레이드 효과가 실제와 다르게 나왔다). ***
        fps_after = external.estimate_fps_with_gemini(snapshot.cpu, better_gpu, games)
        upgraded_fps = fps_after[0]["estimated_fps"] if fps_after else current_fps

        decision = evaluate_frame_upgrade(current_fps, upgraded_fps, hz)

        if decision["action_taken"] == "gpu_upgraded":
            new_price = snapshot.total_price_krw - (snapshot.gpu.price_krw or 0) + (better_gpu.price_krw or 0)
            new_combo = PartCombination(
                cpu=snapshot.cpu, gpu=better_gpu, motherboard=snapshot.motherboard,
                ram=snapshot.ram, psu=snapshot.psu, cooler=snapshot.cooler, case=snapshot.case,
            )
            new_snapshot = _create_snapshot(session, new_combo, BuildSnapshot.StepType.FRAME, storage=snapshot.storage)
            status_, diff = evaluate_budget(new_snapshot.total_price_krw, session.budget_krw)
            explanation = external.generate_upgrade_explanation(
                "frame", [{"changed_part": "gpu", "from": snapshot.gpu.name, "to": better_gpu.name}]
            )
            new_snapshot.explanation_text = explanation
            new_snapshot.save(update_fields=["explanation_text"])
            return _ok(_snapshot_to_response(session, new_snapshot, status_, {
                "action_taken": "gpu_upgraded",
                "fps_before": {"fps": current_fps}, "fps_after": {"fps": upgraded_fps},
                "explanation_text": explanation,
            }))

        return _ok(_snapshot_to_response(session, snapshot, "under_budget", {
            "action_taken": "none",
            "message": decision["message"], "fps_improvement_pct": decision["fps_improvement_pct"],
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
            ).order_by("-capacity_gb")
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
            new_ram = affordable[0]  # 용량 내림차순 중 첫 번째 = 예산 내 최대 용량
            combo = PartCombination(
                cpu=snapshot.cpu, gpu=snapshot.gpu, motherboard=snapshot.motherboard,
                ram=new_ram, psu=snapshot.psu, cooler=snapshot.cooler, case=snapshot.case,
            )
            new_snapshot = _create_snapshot(session, combo, BuildSnapshot.StepType.CAPACITY, storage=snapshot.storage)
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
            ).order_by("-capacity_gb")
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
            new_snapshot = _create_snapshot(session, combo, BuildSnapshot.StepType.CAPACITY, storage=new_storage)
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

        # 5.3 확정 규칙: 저장장치도 기존 용량과 신규 게임 요구 용량 중 더 높은 쪽(최댓값)을 채택
        existing_storage_gb = snapshot.storage.capacity_gb if snapshot.storage else 0
        storage_gb_required = merge_game_requirements(existing_storage_gb, new_req.storage_gb_required or 0)
        storage = _select_storage(storage_gb_required) or snapshot.storage

        BuildSessionGame.objects.get_or_create(
            build_session=session, game=new_game, defaults={"added_via": "5.3_add_game"}
        )
        new_snapshot = _create_snapshot(session, best, BuildSnapshot.StepType.ADD_GAME, storage=storage)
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

        previous = session.snapshots.exclude(id=current.id).order_by("-created_at").first()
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


def _get_session_or_404(build_id) -> BuildSession:
    session = BuildSession.objects.filter(id=build_id).first()
    if not session:
        raise NotFound({"code": "BUILD_SESSION_NOT_FOUND", "message": "견적 세션을 찾을 수 없습니다."})
    return session
