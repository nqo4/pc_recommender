"""
트랙 A: 결정론적 물리/규격 호환성 필터링
근거: 게임기반-PC사양추천-기획서.md 5장(호환성 검증 로직 상세)
관련 요구사항: SFR-003

*** 중요: 이 모듈은 AI(Gemini)를 전혀 사용하지 않는다. (기획서 확정 사항) ***
5.1의 10개 조건 중 예산(조건4)을 제외한 1~3, 5~10번을 부등식/일치 비교로만 검증한다.
"""
from dataclasses import dataclass
from typing import Optional

from apps.parts.models import (
    PartCPU, PartGPU, PartMotherboard, PartRAM, PartPSU, PartCooler, PartCase,
)

GPU_LENGTH_MARGIN_MM = 20        # 조건 6: GPU 길이 + 20mm 여유 마진
PSU_CABLE_MARGIN_MM = 30         # 조건 8: PSU 길이 + 30mm 케이블 여유
PSU_SAFETY_MARGIN_MULTIPLIER = 1.3  # 조건 3(확정): GPU 권장 파워 × 1.3(30% 안전마진)


@dataclass
class PartCombination:
    cpu: PartCPU
    gpu: PartGPU
    motherboard: PartMotherboard
    ram: PartRAM
    psu: PartPSU
    cooler: PartCooler
    case: PartCase

    @property
    def total_price_krw(self) -> int:
        parts = [self.cpu, self.gpu, self.motherboard, self.ram, self.psu, self.cooler, self.case]
        return sum((p.price_krw or 0) for p in parts)


def check_socket(cpu: PartCPU, motherboard: PartMotherboard) -> bool:
    """조건 1: CPU 소켓 = 메인보드 소켓"""
    return cpu.socket == motherboard.socket


def check_ram_type(ram: PartRAM, motherboard: PartMotherboard) -> bool:
    """조건 2: RAM 규격(DDR4/DDR5) = 메인보드 지원 규격"""
    return ram.ddr_type == motherboard.ram_type


def check_power(gpu: PartGPU, psu: PartPSU) -> bool:
    """조건 3(확정): GPU 권장 파워 × 1.3 ≤ PSU 정격 출력"""
    if not gpu.recommended_psu_w:
        return True  # 데이터 없으면 통과시키고 상위 레이어에서 "확인 필요"로 표시(5.3 폴백 정책)
    return gpu.recommended_psu_w * PSU_SAFETY_MARGIN_MULTIPLIER <= psu.wattage_w


def check_form_factor(motherboard: PartMotherboard, case: PartCase) -> bool:
    """조건 5: 메인보드 폼팩터 ∈ 케이스 지원 폼팩터 목록"""
    return motherboard.form_factor in case.supported_form_factors


def check_gpu_length(gpu: PartGPU, case: PartCase) -> bool:
    """
    조건 6: GPU 길이 + 20mm ≤ 케이스 최대 GPU 허용 길이

    *** 확정(2026.07): BuildCores 연동으로 GPU/케이스 양쪽 다 실제 치수 데이터가
    확보되므로, 데이터가 없으면(둘 중 하나라도 None) 호환성을 확인할 수 없다고
    보고 거부한다(이전에는 gpu.length_mm이 None이면 TypeError로 죽는 버그가 있었다). ***
    """
    if gpu.length_mm is None or case.max_gpu_length_mm is None:
        return False
    return (gpu.length_mm + GPU_LENGTH_MARGIN_MM) <= case.max_gpu_length_mm


def check_cooler_height(cooler: PartCooler, case: PartCase) -> bool:
    """
    조건 7: CPU 쿨러 높이 ≤ 케이스 최대 쿨러 허용 높이 (공랭 전용)

    *** 확정(2026.07): BuildCores 연동으로 쿨러/케이스 양쪽 다 실제 치수 데이터가
    확보되므로 데이터 부재 시 거부로 바꿨다(조건6과 동일한 방침). ***
    """
    if cooler.cooling_type != "공랭":
        return True  # 수랭이면 이 조건 자체가 해당 없음
    if cooler.height_mm is None or case.max_cooler_height_mm is None:
        return False
    return cooler.height_mm <= case.max_cooler_height_mm


def check_psu_length(psu: PartPSU, case: PartCase) -> bool:
    """
    조건 8: PSU 길이 + 30mm ≤ 케이스 최대 PSU 허용 길이

    *** 확정(2026.07): BuildCores는 PSU 길이는 주지만 케이스의 최대 PSU 허용
    길이는 제공하지 않는다(스키마에 해당 필드 자체가 없음). 그래서 "내 쪽(PSU)
    데이터가 있는데 상대쪽(케이스) 데이터만 없으면 통과, 내 쪽 데이터도 없으면
    거부"로 처리한다 — 케이스 쪽 데이터 부재가 대부분이라 무조건 거부하면
    PSU가 들어간 조합이 통째로 안 나오기 때문이다. ***
    """
    if psu.length_mm is None:
        return False  # 부품(PSU) 쪽 데이터 자체가 없으면 확인 불가로 보고 거부
    if case.max_psu_length_mm is None:
        return True  # 케이스 쪽 데이터만 없으면 통과(현재 BuildCores 커버리지 한계)
    return (psu.length_mm + PSU_CABLE_MARGIN_MM) <= case.max_psu_length_mm


def check_radiator(cooler: PartCooler, case: PartCase) -> bool:
    """
    조건 9: 수랭 라디에이터 크기 ∈ 케이스 라디에이터 지원 목록 (수랭 전용)

    *** 확정(2026.07): 조건8과 같은 이유로 같은 방침(내 쪽 있으면 확인, 상대쪽만
    없으면 통과, 내 쪽도 없으면 거부)을 적용한다. ***
    """
    if cooler.cooling_type != "수랭":
        return True
    if cooler.radiator_size_mm is None:
        return False  # 부품(쿨러) 쪽 데이터 자체가 없으면 거부
    if not case.supported_radiator_sizes_mm:
        return True  # 케이스 쪽 데이터만 없으면 통과(현재 BuildCores 커버리지 한계)
    return cooler.radiator_size_mm in case.supported_radiator_sizes_mm


def check_ram_cooler_clearance(ram: PartRAM, cooler: PartCooler) -> bool:
    """
    조건 10: RAM 히트싱크 높이 ≤ 쿨러 하단 RAM 클리어런스 (공랭 전용)

    *** 확정(2026.07): 조건8·9와 달리 이건 "부품 쪽엔 데이터가 있다"는 전제가
    성립하지 않는다 — RAM 히트싱크 높이도, 쿨러의 RAM 클리어런스도 둘 다
    BuildCores 스키마에 아예 없는 필드다. 그래서 지금은 8·9번과 같은 방식을
    적용하면 공랭+RAM 조합이 통째로 거부되어 버린다. 이 값들을 채울 다른
    소스를 확보하기 전까지는 기존대로 "데이터 없으면 통과(확인 필요 폴백)"를
    유지한다 — 사용자와 논의 후 결정한 사항. ***
    """
    if cooler.cooling_type != "공랭":
        return True
    if ram.heatsink_height_mm is None or cooler.ram_clearance_mm is None:
        return True  # 데이터 부재 시 "확인 필요" 폴백 대상(5.3) — 8·9번과 다르게 유지
    return ram.heatsink_height_mm <= cooler.ram_clearance_mm


def is_compatible(combo: PartCombination) -> bool:
    """조합 하나가 트랙A 9개 조건(예산 제외)을 모두 만족하는지 확인한다."""
    return all([
        check_socket(combo.cpu, combo.motherboard),
        check_ram_type(combo.ram, combo.motherboard),
        check_power(combo.gpu, combo.psu),
        check_form_factor(combo.motherboard, combo.case),
        check_gpu_length(combo.gpu, combo.case),
        check_cooler_height(combo.cooler, combo.case),
        check_psu_length(combo.psu, combo.case),
        check_radiator(combo.cooler, combo.case),
        check_ram_cooler_clearance(combo.ram, combo.cooler),
    ])


def _fmt(value, unit: str = "") -> str:
    """None이면 '데이터 없음'으로, 아니면 단위를 붙여서 문자열로 만든다."""
    return "데이터 없음" if value is None else f"{value}{unit}"


def build_compatibility_report(combo: PartCombination) -> list[dict]:
    """
    확정된 조합 하나에 대해, 트랙A 9개 조건 각각의 실제 수치와 통과 여부를 사람이
    읽을 수 있는 문장으로 정리한다(프론트엔드에 "부품별 호환성" 화면을 보여주기 위함).
    이미 필터링을 통과한 조합이므로 전부 compatible=True가 정상이지만, 그래도 실제
    수치를 노출해 사용자가 "왜 맞는지"를 확인할 수 있게 한다.
    """
    cpu, gpu, mb, ram, psu, cooler, case = (
        combo.cpu, combo.gpu, combo.motherboard, combo.ram, combo.psu, combo.cooler, combo.case,
    )
    report = [
        {
            "condition": "소켓",
            "parts": "CPU ↔ 메인보드",
            "detail": f"{_fmt(cpu.socket)} = {_fmt(mb.socket)}",
            "compatible": check_socket(cpu, mb),
        },
        {
            "condition": "RAM 규격",
            "parts": "RAM ↔ 메인보드",
            "detail": f"{_fmt(ram.ddr_type)} = {_fmt(mb.ram_type)}",
            "compatible": check_ram_type(ram, mb),
        },
        {
            "condition": "파워 여유",
            "parts": "GPU ↔ PSU",
            "detail": (
                f"GPU 권장 {_fmt(gpu.recommended_psu_w, 'W')}×1.3="
                f"{_fmt(round(gpu.recommended_psu_w * PSU_SAFETY_MARGIN_MULTIPLIER) if gpu.recommended_psu_w else None, 'W')} "
                f"≤ PSU {_fmt(psu.wattage_w, 'W')}"
            ),
            "compatible": check_power(gpu, psu),
        },
        {
            "condition": "폼팩터",
            "parts": "메인보드 ↔ 케이스",
            "detail": f"{_fmt(mb.form_factor)} ∈ {case.supported_form_factors}",
            "compatible": check_form_factor(mb, case),
        },
        {
            "condition": "GPU 길이",
            "parts": "GPU ↔ 케이스",
            "detail": (
                f"{_fmt(gpu.length_mm, 'mm')}+{GPU_LENGTH_MARGIN_MM}mm ≤ "
                f"케이스 최대 {_fmt(case.max_gpu_length_mm, 'mm')}"
            ),
            "compatible": check_gpu_length(gpu, case),
        },
        {
            "condition": "쿨러 높이",
            "parts": "쿨러 ↔ 케이스",
            "detail": (
                "수랭이라 해당 없음" if cooler.cooling_type != "공랭"
                else f"{_fmt(cooler.height_mm, 'mm')} ≤ 케이스 최대 {_fmt(case.max_cooler_height_mm, 'mm')}"
            ),
            "compatible": check_cooler_height(cooler, case),
        },
        {
            "condition": "PSU 길이",
            "parts": "PSU ↔ 케이스",
            "detail": (
                f"{_fmt(psu.length_mm, 'mm')}+{PSU_CABLE_MARGIN_MM}mm ≤ "
                f"케이스 최대 {_fmt(case.max_psu_length_mm, 'mm')}"
            ),
            "compatible": check_psu_length(psu, case),
        },
        {
            "condition": "라디에이터",
            "parts": "쿨러 ↔ 케이스",
            "detail": (
                "공랭이라 해당 없음" if cooler.cooling_type != "수랭"
                else f"{_fmt(cooler.radiator_size_mm, 'mm')} ∈ {case.supported_radiator_sizes_mm}"
            ),
            "compatible": check_radiator(cooler, case),
        },
        {
            "condition": "RAM/쿨러 간섭",
            "parts": "RAM ↔ 쿨러",
            "detail": (
                "수랭이라 해당 없음" if cooler.cooling_type != "공랭"
                else f"RAM 히트싱크 {_fmt(ram.heatsink_height_mm, 'mm')} ≤ 쿨러 클리어런스 {_fmt(cooler.ram_clearance_mm, 'mm')}"
            ),
            "compatible": check_ram_cooler_clearance(ram, cooler),
        },
    ]
    return report


def find_compatible_combinations(
    *,
    cpu_qs, gpu_qs, motherboard_qs, ram_qs, psu_qs, cooler_qs, case_qs,
    cooling_option: str,
    placement_tags: Optional[list[str]] = None,
    limit: int = 50,
) -> tuple[list[PartCombination], dict]:
    """
    5.2 재시도 루프의 '후보를 꺼내는' 단계 구현.

    반환값: (조합 목록, 진단 정보 dict)
    진단 정보는 "왜 조합이 하나도 안 나왔는지"를 프론트엔드에 보여주기 위한 것으로,
    각 조건에서 몇 건이 탈락했는지 집계한다(기능6 확정: 매칭 실패 사유 노출).

    TODO(성능 최적화): 지금은 이해하기 쉬운 중첩 반복 방식이다.
    실제 운영 규모(부품 수천 개)에서는 아래 방식으로 먼저 후보군을 좁힌 뒤 비교해야 한다.
      - socket/ram_type로 메인보드-CPU-RAM을 먼저 그룹핑
      - form_factor로 케이스를 먼저 필터링(placement_tags 반영)
      - cooling_type으로 쿨러를 먼저 필터링
    """
    cooler_qs = cooler_qs.filter(cooling_type=cooling_option)
    if placement_tags:
        case_qs = case_qs.filter(placement_tags__overlap=placement_tags)

    results: list[PartCombination] = []
    diagnostics = {
        "motherboard_no_matching_cpu_or_ram": 0,  # 그 소켓/RAM타입에 맞는 CPU 또는 RAM이 카탈로그에 없음
        "gpu_length_exceeds_case": 0,              # 조건6: GPU가 케이스에 안 들어감(또는 치수 데이터 없음)
        "cooler_height_exceeds_case": 0,           # 조건7: 공랭 쿨러가 케이스에 안 들어감(또는 치수 데이터 없음)
        "radiator_not_supported_by_case": 0,       # 조건9: 라디에이터 크기를 케이스가 지원 안 함(또는 데이터 없음)
        "psu_length_exceeds_case": 0,              # 조건8: PSU가 케이스에 안 들어감(또는 치수 데이터 없음)
        "psu_power_insufficient": 0,               # 조건3: PSU 출력이 GPU 권장 파워×1.3 미만
        "ram_cooler_clearance_conflict": 0,        # 조건10: RAM 히트싱크가 쿨러와 부딪힘
        "total_evaluated": 0,
    }

    for motherboard in motherboard_qs:
        cpus = cpu_qs.filter(socket=motherboard.socket)
        rams = ram_qs.filter(ddr_type=motherboard.ram_type)
        if not cpus.exists() or not rams.exists():
            diagnostics["motherboard_no_matching_cpu_or_ram"] += 1
            continue

        cases = [c for c in case_qs if motherboard.form_factor in c.supported_form_factors]

        for gpu in gpu_qs:
            for case in cases:
                diagnostics["total_evaluated"] += 1
                if not check_gpu_length(gpu, case):
                    diagnostics["gpu_length_exceeds_case"] += 1
                    continue

                for cooler in cooler_qs:
                    if not check_cooler_height(cooler, case):
                        diagnostics["cooler_height_exceeds_case"] += 1
                        continue
                    if not check_radiator(cooler, case):
                        diagnostics["radiator_not_supported_by_case"] += 1
                        continue

                    for psu in psu_qs:
                        if not check_psu_length(psu, case):
                            diagnostics["psu_length_exceeds_case"] += 1
                            continue
                        if not check_power(gpu, psu):
                            diagnostics["psu_power_insufficient"] += 1
                            continue

                        for cpu in cpus:
                            for ram in rams:
                                if not check_ram_cooler_clearance(ram, cooler):
                                    diagnostics["ram_cooler_clearance_conflict"] += 1
                                    continue

                                combo = PartCombination(
                                    cpu=cpu, gpu=gpu, motherboard=motherboard, ram=ram,
                                    psu=psu, cooler=cooler, case=case,
                                )
                                results.append(combo)
                                if len(results) >= limit:
                                    return results, diagnostics
    return results, diagnostics
