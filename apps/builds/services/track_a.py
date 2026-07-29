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
    budget_krw: Optional[int] = None,
    max_iterations: int = 100000,
) -> tuple[list[PartCombination], dict]:
    """
    5.2 재시도 루프의 '후보를 꺼내는' 단계 구현.

    반환값: (조합 목록, 진단 정보 dict)
    진단 정보는 "왜 조합이 하나도 안 나왔는지"를 프론트엔드에 보여주기 위한 것으로,
    각 조건에서 몇 건이 탈락했는지 집계한다(기능6 확정: 매칭 실패 사유 노출).

    budget_krw: [2026.07 신설] 지정하면, 조합 가격이 이 값을 넘는 것은 "찾음"으로
    치지 않고 건너뛴다(계속 탐색). 후보 쿼리셋을 가격 내림차순으로 넘기고 이
    옵션을 같이 쓰면 "예산 이내에서 가장 비싼 조합"을 limit=1로 바로 찾을 수
    있다(apps/builds/views.py의 _budget_max_combo_for 참고).

    호출부(views.py)가 cpu_qs 등 각 후보 쿼리셋을 가격 오름차순/내림차순으로
    미리 정렬해서 넘기는 걸 전제로 한다 — 이 함수 자체는 정렬을 강제하지 않는다
    (호출부가 "최저가를 원하는지 예산 내 최고가를 원하는지"에 따라 정렬 방향을
    정하므로, 여기서 정렬을 고정하면 오히려 재사용성이 떨어진다).

    max_iterations: [2026.07 신설] 쿨러/PSU 후보의 DB 사전 필터링(아래 참고)으로도
    못 줄이는 극단적 경우(케이스/쿨러/PSU 치수 데이터가 대량으로 비어있는 등)에
    대비한 안전 상한이다. 이 횟수를 넘기면 그때까지 찾은 결과로 만족하고 반환한다
    — 실제 요청이 무한정 오래 걸리는(사용자가 "견적 생성 멈춤"으로 경험한) 상황을
    막기 위한 최후 방어선이다.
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
        "no_case_matches_placement": 0,            # *** 신설(2026.07): placement_tags 필터 후 케이스 후보가 0개
        "search_truncated": 0,                      # *** 신설(2026.07): max_iterations 초과로 탐색을 중간에 끊음
        "budget_lower_bound_exceeded": 0,           # *** 신설(2026.07 진단용): 조합 하한선 자체가 예산 초과라 스킵
        "total_evaluated": 0,
    }
    iterations = 0

    # *** 신설(2026.07): case_qs가 이 시점에 이미 비어있으면, 아래 메인보드 루프에서
    # cases 리스트가 매번 빈 채로 나와 어떤 진단 카운터도 안 늘어나는(루프 자체가 안 도는)
    # "조용한 전멸"이 벌어진다 — placement_tags__overlap 필터가 케이스 실제 태그와
    # 안 맞을 때(예: "상관없음"을 문자 그대로 넘기는 버그) 이런 일이 실제로 있었다.
    # 여기서 미리 감지해서 명확한 진단 메시지로 남긴다. ***
    if not case_qs.exists():
        diagnostics["no_case_matches_placement"] = 1
        return results, diagnostics

    # *** 확정(2026.07, 실사용자가 재발견한 버그): 가지치기용 "가장 싼 쿨러/PSU"를
    # (모보,GPU,케이스) 조합마다 매번 새로 쿼리했더니, 이 조합 수가 수만~수십만
    # 개까지 갈 수 있어서 오히려 그만큼의 DB 쿼리가 새로 쌓여 "견적 생성 멈춤"이
    # 재발했다. 케이스별 정확한 제약(길이/높이)까지 반영한 최저가 대신, 함수
    # 전체에서 딱 한 번만 구한 "카탈로그 전체 최저가"를 하한선으로 쓴다 — 케이스별
    # 제약을 반영 못해 실제보다 낙관적(낮게)일 수 있지만, 그건 가지치기 안전
    # 방향이라 문제없다(위 주석 참고). 쿼리 횟수가 N번에서 1번으로 준다. ***
    global_cheapest_cooler = cooler_qs.order_by("price_krw").first() if budget_krw is not None else None
    global_cheapest_psu = psu_qs.order_by("price_krw").first() if budget_krw is not None else None
    global_cheapest_case = case_qs.order_by("price_krw").first() if budget_krw is not None else None

    for motherboard in motherboard_qs:
        cpus = cpu_qs.filter(socket=motherboard.socket)
        rams = ram_qs.filter(ddr_type=motherboard.ram_type)
        if not cpus.exists() or not rams.exists():
            diagnostics["motherboard_no_matching_cpu_or_ram"] += 1
            continue

        # *** 신설(2026.07): 이 메인보드에서 가능한 최저가 CPU/RAM 한 번만 계산해서
        # 재사용한다(아래 예산 가지치기용). cpus/rams는 gpu_qs 반복 동안 안 바뀌므로
        # gpu/case 루프 안에서 매번 다시 구할 필요가 없다. ***
        cheapest_cpu = cpus.order_by("price_krw").first()
        cheapest_ram = rams.order_by("price_krw").first()

        # *** 확정(2026.07, 실사용자가 네 번째로 재발견한 버그): 카테고리별로 독립
        # 정렬해서 내림차순으로 훑으면, "메인보드도 비싸고 GPU도 비싼" 조합부터
        # 만나는데 이 둘을 합치면 이미 예산을 넘는 경우가 태반이었다(실측: 3만 번
        # 중 29,324번이 이 이유로 스킵됨). 카테고리 하나씩 예산 안에 드는지 미리
        # 걸러도(위 _budget_max_combo_for의 사전 필터), "이 메인보드 가격 + 이
        # GPU 가격"의 합까지는 못 막는다. 그래서 메인보드가 정해진 시점에 "이
        # 메인보드와 짝지을 수 있는 GPU 가격 상한"을 다시 계산해서 gpu_qs를
        # 그때그때 좁힌다 — 비싼 메인보드를 골랐으면 GPU 후보가 확 줄고, 싼
        # 메인보드면 GPU 후보가 넉넉하게 남는 식으로 실제 예산에 맞게 동적으로
        # 좁혀진다. ***
        motherboard_gpu_qs = gpu_qs
        if budget_krw is not None and global_cheapest_case and global_cheapest_cooler and global_cheapest_psu and cheapest_cpu and cheapest_ram:
            gpu_ceiling = budget_krw - (
                (motherboard.price_krw or 0) + (global_cheapest_case.price_krw or 0)
                + (global_cheapest_cooler.price_krw or 0) + (global_cheapest_psu.price_krw or 0)
                + (cheapest_cpu.price_krw or 0) + (cheapest_ram.price_krw or 0)
            )
            motherboard_gpu_qs = gpu_qs.filter(price_krw__lte=max(gpu_ceiling, 0))

        cases = [c for c in case_qs if motherboard.form_factor in c.supported_form_factors]

        for gpu in motherboard_gpu_qs:
            for case in cases:
                # *** 확정(2026.07, 실사용자가 세 번째로 재발견한 버그): 여기가 진짜
                # 바깥쪽 반복이다 — 메인보드 630 × GPU 480 × 케이스(폼팩터 일치분)
                # 700개만 곱해도 2억 번이 넘는데, 이 지점엔 애초에 상한이 전혀 없었다
                # (쿨러/PSU/CPU·RAM 쪽에 아무리 상한을 걸어도 여기 도달하기 전에는
                # 의미가 없다는 걸 프로파일링/이등분 테스트로 직접 확인함). ***
                iterations += 1
                if iterations > max_iterations:
                    diagnostics["search_truncated"] = 1
                    return results, diagnostics
                diagnostics["total_evaluated"] += 1
                if not check_gpu_length(gpu, case):
                    diagnostics["gpu_length_exceeds_case"] += 1
                    continue

                # *** 신설(2026.07, 실사용자가 "견적 생성 멈춤"으로 발견): cooler_qs/psu_qs가
                # 각각 수천 개 규모라, case마다 파이썬으로 전부 순회하며 하나씩 check_*를
                # 부르면 예산 필터(budget_krw)로 대부분 탈락하는 상황에서 체감상 멈춘 것처럼
                # 느껴질 만큼 느려진다. check_cooler_height/check_psu_length/check_power와
                # 동일한 조건을 DB 쿼리로 먼저 걸어서 순회 대상 자체를 줄인다 — 뒤에서
                # check_* 함수도 그대로 다시 돌려 최종 판정하므로(이중 안전장치) 정확도는
                # 그대로다. ***
                candidate_coolers = cooler_qs
                if cooling_option == "공랭" and case.max_cooler_height_mm is not None:
                    candidate_coolers = candidate_coolers.filter(
                        height_mm__isnull=False, height_mm__lte=case.max_cooler_height_mm,
                    )
                elif cooling_option == "수랭" and case.supported_radiator_sizes_mm:
                    candidate_coolers = candidate_coolers.filter(
                        radiator_size_mm__in=case.supported_radiator_sizes_mm,
                    )

                # *** 신설(2026.07): PSU 후보는 cooler와 무관(case/gpu에만 의존)한데도
                # 예전엔 쿨러 루프 "안"에서 매번 다시 쿼리하고 있었다 — 쿨러가 살아남을
                # 때마다 매번 DB를 다시 두드린 셈이라 비효율이었다. case/gpu 조합당 딱
                # 한 번만 구해서 리스트로 캐싱해 재사용한다. ***
                candidate_psus = psu_qs.filter(length_mm__isnull=False)
                if case.max_psu_length_mm is not None:
                    candidate_psus = candidate_psus.filter(
                        length_mm__lte=case.max_psu_length_mm - PSU_CABLE_MARGIN_MM,
                    )
                if gpu.recommended_psu_w:
                    candidate_psus = candidate_psus.filter(
                        wattage_w__gte=gpu.recommended_psu_w * PSU_SAFETY_MARGIN_MULTIPLIER,
                    )

                # *** 신설(2026.07, 사용자 요청으로 구현): "이 메인보드+GPU+케이스 조합에서
                # 나올 수 있는 최저가"를 먼저 계산해서, 그것조차 예산을 넘으면 안쪽(쿨러×
                # PSU×CPU×RAM, 최악의 경우 수십억 개) 탐색을 통째로 건너뛴다.
                # global_cheapest_cooler/psu는 케이스별 제약을 반영 못한 낙관적 하한선이지만
                # (함수 진입 시 딱 한 번만 계산 — 위 설명 참고), 가지치기 안전 방향이라
                # 문제없다. 실제보다 낮게 잡을지언정 높게 잡아서 있는 조합을 잘못
                # 건너뛰는 일은 없다. ***
                if budget_krw is not None and cheapest_cpu and cheapest_ram:
                    if global_cheapest_cooler and global_cheapest_psu:
                        lower_bound = (
                            (motherboard.price_krw or 0) + (gpu.price_krw or 0) + (case.price_krw or 0)
                            + (global_cheapest_cooler.price_krw or 0) + (global_cheapest_psu.price_krw or 0)
                            + (cheapest_cpu.price_krw or 0) + (cheapest_ram.price_krw or 0)
                        )
                        if lower_bound > budget_krw:
                            diagnostics["budget_lower_bound_exceeded"] += 1
                            continue  # 아무리 싸게 조립해도 예산 초과 — 안쪽 탐색 스킵

                # *** 확정(2026.07, 다섯 번째로 발견): 위 gpu_ceiling과 같은 이유로,
                # 쿨러도 내림차순으로 그냥 훑으면 "메인보드+GPU+케이스는 이미 정해진
                # 값인데 쿨러까지 비싼 것부터" 시도하느라 낭비가 크다. 여기서 정해진
                # mb+gpu+case 가격 기준으로 "이 조합에 쓸 수 있는 쿨러 가격 상한"을
                # 다시 계산해서 candidate_coolers를 한 번 더 좁힌다. ***
                if budget_krw is not None and global_cheapest_psu and cheapest_cpu and cheapest_ram:
                    cooler_ceiling = budget_krw - (
                        (motherboard.price_krw or 0) + (gpu.price_krw or 0) + (case.price_krw or 0)
                        + (global_cheapest_psu.price_krw or 0)
                        + (cheapest_cpu.price_krw or 0) + (cheapest_ram.price_krw or 0)
                    )
                    candidate_coolers = candidate_coolers.filter(price_krw__lte=max(cooler_ceiling, 0))

                for cooler in candidate_coolers:
                    # *** 확정(2026.07, 실사용자가 재발견한 버그): CPU×RAM 안쪽에만
                    # 카운터가 있었는데, 그 지점까지 도달하기 전에 쿨러×PSU 자체가
                    # 이미 수백만 번 규모(예: 4000×750)일 수 있어서 거기서도 멈출 수
                    # 있었다(직접 재현해서 확인함). 반복이 일어나는 모든 단계(케이스는
                    # total_evaluated로 이미 세고 있으니 그 아래 쿨러/PSU/CPU·RAM
                    # 세 단계 전부)에 같은 카운터를 걸어서, 어느 단계에서 폭발하든
                    # max_iterations 안에서 확실히 끊기게 한다. ***
                    iterations += 1
                    if iterations > max_iterations:
                        diagnostics["search_truncated"] = 1
                        return results, diagnostics
                    if not check_cooler_height(cooler, case):
                        diagnostics["cooler_height_exceeds_case"] += 1
                        continue
                    if not check_radiator(cooler, case):
                        diagnostics["radiator_not_supported_by_case"] += 1
                        continue

                    # *** 확정(2026.07): 쿨러까지 정해진 시점에 PSU 가격 상한도 다시
                    # 좁힌다. DB에 맡기는 게(인덱스 활용) 매번 파이썬으로 리스트를
                    # 훑는 것보다 실측상 더 빨랐다(실사용자 환경 재현 테스트로 확인 —
                    # 파이썬 리스트 방식은 쿨러 개수만큼 전체 리스트를 매번 다시 훑어야
                    # 해서 오히려 더 느렸다). ***
                    psus_for_this_cooler = candidate_psus
                    if budget_krw is not None and cheapest_cpu and cheapest_ram:
                        psu_ceiling = budget_krw - (
                            (motherboard.price_krw or 0) + (gpu.price_krw or 0) + (case.price_krw or 0)
                            + (cooler.price_krw or 0)
                            + (cheapest_cpu.price_krw or 0) + (cheapest_ram.price_krw or 0)
                        )
                        psus_for_this_cooler = candidate_psus.filter(price_krw__lte=max(psu_ceiling, 0))

                    for psu in psus_for_this_cooler:
                        iterations += 1
                        if iterations > max_iterations:
                            diagnostics["search_truncated"] = 1
                            return results, diagnostics
                        if not check_psu_length(psu, case):
                            diagnostics["psu_length_exceeds_case"] += 1
                            continue
                        if not check_power(gpu, psu):
                            diagnostics["psu_power_insufficient"] += 1
                            continue

                        if budget_krw is not None and cheapest_cpu and cheapest_ram:
                            partial_lower_bound = (
                                (motherboard.price_krw or 0) + (gpu.price_krw or 0) + (case.price_krw or 0)
                                + (cooler.price_krw or 0) + (psu.price_krw or 0)
                                + (cheapest_cpu.price_krw or 0) + (cheapest_ram.price_krw or 0)
                            )
                            if partial_lower_bound > budget_krw:
                                diagnostics["budget_lower_bound_exceeded"] += 1
                                continue  # 이 쿨러+PSU로는 CPU/RAM을 아무리 싸게 골라도 예산 초과

                        for cpu in cpus:
                            for ram in rams:
                                # *** 확정(2026.07, 실사용자가 재발견한 버그): 카운터를
                                # psu 단위에만 걸어놨더니, 정작 제일 비용이 큰 이 CPU×RAM
                                # 이중루프(RAM만 수백 개면 PSU 하나당 수만~수십만 번)는
                                # 상한 체크가 전혀 없어서 max_iterations가 사실상 무의미했다
                                # (Ctrl+C로 강제 중단해서 여기서 멈춰있는 걸 직접 확인함).
                                # 진짜 최내곽 반복 지점으로 카운터를 옮긴다. ***
                                iterations += 1
                                if iterations > max_iterations:
                                    diagnostics["search_truncated"] = 1
                                    return results, diagnostics
                                if not check_ram_cooler_clearance(ram, cooler):
                                    diagnostics["ram_cooler_clearance_conflict"] += 1
                                    continue

                                combo = PartCombination(
                                    cpu=cpu, gpu=gpu, motherboard=motherboard, ram=ram,
                                    psu=psu, cooler=cooler, case=case,
                                )
                                if budget_krw is not None and combo.total_price_krw > budget_krw:
                                    continue  # 예산 초과 — "찾음"으로 안 치고 계속 탐색
                                results.append(combo)
                                if len(results) >= limit:
                                    return results, diagnostics
    return results, diagnostics
