"""
기능6: 예산 비교 분기 처리
근거: 게임기반-PC사양추천-기획서.md 2장 기능6, 5.1~5.3
관련 요구사항: SFR-006

분기 A(예산 초과): 4.1 금액추가 / 4.2 4단계 타협(최소사양 하한 준수)
분기 B(예산 여유): 5.1 프레임추가 / 5.2 용량업그레이드 / 5.3 게임추가 (반복 가능)
"""
from dataclasses import dataclass
from typing import Literal

from apps.parts.models import PartCPU, PartGPU, PartMotherboard, PartRAM, PartStorage, PartCooler, PartCase
from .track_a import PartCombination

# 4.2 타협 순서 (APCS 원안 그대로 채택, 확정 — RGB 옵션과 무관하게 이 순서 고정)
NEGOTIATION_ORDER = ["감성RGB배제", "핵심부품", "규격다운사이징", "용량하향"]

FPS_IMPROVEMENT_THRESHOLD_PCT = 10  # 5.1 판단 기준(확정): 10% 미만이면 업그레이드 대신 모니터 교체 권장


BudgetStatus = Literal["over_budget", "under_budget", "on_budget"]


def evaluate_budget(total_price_krw: int, budget_krw: int) -> tuple[BudgetStatus, int]:
    """기능2 처리순서 5번: 총액과 예산을 비교해 분기를 결정한다."""
    if total_price_krw > budget_krw:
        return "over_budget", total_price_krw - budget_krw
    if total_price_krw < budget_krw:
        return "under_budget", budget_krw - total_price_krw
    return "on_budget", 0


def check_minimum_spec_floor(minimum_total_price_krw: int, budget_krw: int) -> dict | None:
    """
    4.2 타협의 최소사양 하한 제약(확정).
    최소 요구사양만 충족하는 최저가 조합조차 예산을 초과하면, 타협을 시도하지 않고
    "최소한 {가격}원의 예산이 필요합니다" 메시지를 즉시 반환한다.

    *** 참고: 이전 버전은 PartCombination 객체를 받아 combo.total_price_krw를 읽었는데,
    호출부에서 저장장치 가격을 더한 최종 총액을 반영하려고 combo.total_price_krw에
    값을 대입하려다 AttributeError가 발생했다(total_price_krw는 계산 전용 property라 대입 불가).
    그래서 아예 가격(int)을 직접 받는 방식으로 바꿨다. ***
    """
    if minimum_total_price_krw > budget_krw:
        return {
            "status": "budget_insufficient",
            "message": f"최소한 {minimum_total_price_krw:,}원의 예산이 필요합니다",
            "minimum_spec_price_krw": minimum_total_price_krw,
        }
    return None


@dataclass
class NegotiationStepResult:
    step: str
    changed_part_category: str | None
    from_part_name: str | None
    to_part_name: str | None


FORM_FACTOR_RANK = {"ATX": 0, "M-ATX": 1, "ITX": 2}  # 숫자가 클수록 작은 폼팩터


def negotiate(
    combo: PartCombination,
    budget_krw: int,
    minimum_cpu: PartCPU,
    minimum_gpu: PartGPU,
    storage: "PartStorage | None" = None,
    ram_gb_floor: int = 0,
    storage_gb_floor: int = 0,
) -> tuple[PartCombination, "PartStorage | None", list[NegotiationStepResult]]:
    """
    4.2: 예산에 맞게 타협한다.
    RGB 옵션과 무관하게 항상 고정 순서(NEGOTIATION_ORDER)로 적용한다(확정).

    storage: 저장장치는 PartCombination에 포함돼 있지 않아 별도 인자로 받아 4단계에서 함께 다룬다.
    ram_gb_floor / storage_gb_floor: 최소사양 하한(보통 Steam 최소 요구사양 기준) — 이 밑으로는
    RAM/저장장치 용량을 낮추지 않는다.
    """
    log: list[NegotiationStepResult] = []
    current = combo
    current_storage = storage

    def total_with_storage(c: PartCombination, s) -> int:
        return c.total_price_krw + ((s.price_krw or 0) if s else 0)

    for step in NEGOTIATION_ORDER:
        status, _ = evaluate_budget(total_with_storage(current, current_storage), budget_krw)
        if status != "over_budget":
            break

        if step == "감성RGB배제":
            cheaper_cooler = (
                PartCooler.objects.filter(
                    cooling_type=current.cooler.cooling_type, has_rgb=False, price_krw__isnull=False
                )
                .exclude(id=current.cooler.id)
                .order_by("price_krw")
                .first()
            )
            if cheaper_cooler and (cheaper_cooler.price_krw or 0) < (current.cooler.price_krw or 0):
                log.append(NegotiationStepResult(step, "cooler", current.cooler.name, cheaper_cooler.name))
                current = _replace(current, cooler=cheaper_cooler)

        elif step == "핵심부품":
            # 최소사양 하한(minimum_cpu/minimum_gpu의 benchmark_score) 아래로는 내려가지 않는다.
            cheaper_cpu = (
                PartCPU.objects.filter(
                    socket=current.motherboard.socket,
                    benchmark_score__gte=minimum_cpu.benchmark_score,
                    price_krw__isnull=False,
                    is_mobile=False,
                )
                .exclude(id=current.cpu.id)
                .order_by("price_krw")
                .first()
            )
            if cheaper_cpu and (cheaper_cpu.price_krw or 0) < (current.cpu.price_krw or 0):
                log.append(NegotiationStepResult(step, "cpu", current.cpu.name, cheaper_cpu.name))
                current = _replace(current, cpu=cheaper_cpu)

        elif step == "규격다운사이징":
            # 3-1. 메인보드를 더 작은(같거나 작은) 폼팩터로 — 소켓/RAM규격은 유지, 케이스가 지원해야 함
            allowed_ffs = [
                ff for ff, rank in FORM_FACTOR_RANK.items()
                if rank >= FORM_FACTOR_RANK.get(current.motherboard.form_factor, 0)
                and ff in current.case.supported_form_factors
            ]
            cheaper_mb = (
                PartMotherboard.objects.filter(
                    socket=current.motherboard.socket,
                    ram_type=current.motherboard.ram_type,
                    form_factor__in=allowed_ffs,
                    price_krw__isnull=False,
                )
                .exclude(id=current.motherboard.id)
                .order_by("price_krw")
                .first()
            )
            if cheaper_mb and (cheaper_mb.price_krw or 0) < (current.motherboard.price_krw or 0):
                log.append(NegotiationStepResult(step, "motherboard", current.motherboard.name, cheaper_mb.name))
                current = _replace(current, motherboard=cheaper_mb)

            # 3-2. 수랭 → 공랭 전환 (케이스 최대 쿨러 높이를 넘지 않는 것만)
            if current.cooler.cooling_type == "수랭":
                air_cooler = (
                    PartCooler.objects.filter(
                        cooling_type="공랭", height_mm__lte=current.case.max_cooler_height_mm,
                        price_krw__isnull=False,
                    )
                    .order_by("price_krw")
                    .first()
                )
                if air_cooler and (air_cooler.price_krw or 0) < (current.cooler.price_krw or 0):
                    log.append(NegotiationStepResult(step, "cooler(수랭→공랭)", current.cooler.name, air_cooler.name))
                    current = _replace(current, cooler=air_cooler)

        elif step == "용량하향":
            # 4-1. RAM 용량 하향 (ram_gb_floor 이상 유지, 같은 규격, 더 저렴한 것)
            cheaper_ram = (
                PartRAM.objects.filter(
                    ddr_type=current.ram.ddr_type,
                    capacity_gb__gte=ram_gb_floor,
                    capacity_gb__lte=current.ram.capacity_gb,
                    price_krw__isnull=False,
                )
                .exclude(id=current.ram.id)
                .order_by("price_krw")
                .first()
            )
            if cheaper_ram and (cheaper_ram.price_krw or 0) < (current.ram.price_krw or 0):
                log.append(NegotiationStepResult(step, "ram", current.ram.name, cheaper_ram.name))
                current = _replace(current, ram=cheaper_ram)

            # 4-2. 저장장치 용량 하향 (storage_gb_floor 이상 유지, 더 저렴한 것)
            if current_storage:
                cheaper_storage = (
                    PartStorage.objects.filter(
                        capacity_gb__gte=storage_gb_floor,
                        capacity_gb__lte=current_storage.capacity_gb,
                        price_krw__isnull=False,
                    )
                    .exclude(id=current_storage.id)
                    .order_by("price_krw")
                    .first()
                )
                if cheaper_storage and (cheaper_storage.price_krw or 0) < (current_storage.price_krw or 0):
                    log.append(NegotiationStepResult(step, "storage", current_storage.name, cheaper_storage.name))
                    current_storage = cheaper_storage

    return current, current_storage, log


def _replace(combo: PartCombination, **kwargs) -> PartCombination:
    data = {
        "cpu": combo.cpu, "gpu": combo.gpu, "motherboard": combo.motherboard,
        "ram": combo.ram, "psu": combo.psu, "cooler": combo.cooler, "case": combo.case,
    }
    data.update(kwargs)
    return PartCombination(**data)


def evaluate_frame_upgrade(
    current_fps: int,
    upgraded_fps: int,
    monitor_refresh_rate_hz: int,
) -> dict:
    """
    5.1 프레임 추가 판단 기준(확정, 정정):
    업그레이드해도 FPS 증가값이 10% 미만이거나, 이미 모니터 최대 주사율을 넘는 경우
    업그레이드 대신 모니터 교체를 추천한다.
    """
    if current_fps >= monitor_refresh_rate_hz:
        return {
            "action_taken": "none",
            "message": (
                f"현재 사양이 이미 {monitor_refresh_rate_hz}Hz에 준하는 프레임을 제공하고 있어 "
                "GPU/CPU 업그레이드 대신 모니터 교체를 권장합니다."
            ),
            "fps_improvement_pct": 0.0,
        }

    improvement_pct = ((upgraded_fps - current_fps) / current_fps) * 100 if current_fps else 0
    if improvement_pct < FPS_IMPROVEMENT_THRESHOLD_PCT:
        return {
            "action_taken": "none",
            "message": "업그레이드로 인한 개선폭이 10% 미만이라 모니터 교체를 권장합니다.",
            "fps_improvement_pct": round(improvement_pct, 1),
        }

    return {
        "action_taken": "gpu_upgraded",
        "message": None,
        "fps_improvement_pct": round(improvement_pct, 1),
    }


def merge_game_requirements(existing_value: int, new_game_value: int) -> int:
    """
    5.3 게임 추가 통합 규칙(확정, 정정):
    기존 사양(5.1/5.2 업그레이드 내역 포함)과 새 게임 추천 사양 중 더 높은 쪽을 채택한다.
    (기능2의 다중 게임 통합 규칙과 동일한 최댓값 방식)
    """
    return max(existing_value, new_game_value)


def has_upgrade_room(current_combo: PartCombination) -> bool:
    """
    분기 B 반복 종료 조건(확정) 판단 중 '더 이상 업그레이드할 항목이 없는지' 체크.
    TODO: 실제로는 CPU/GPU가 카탈로그 내 최상위 등급인지, RAM/SSD가 최대 용량인지 확인해야 한다.
    """
    higher_gpu_exists = PartGPU.objects.filter(
        benchmark_score__gt=(current_combo.gpu.benchmark_score or 0), is_mobile=False,
    ).exists()
    higher_cpu_exists = PartCPU.objects.filter(
        socket=current_combo.motherboard.socket,
        benchmark_score__gt=(current_combo.cpu.benchmark_score or 0),
        is_mobile=False,
    ).exists()
    return higher_gpu_exists or higher_cpu_exists
