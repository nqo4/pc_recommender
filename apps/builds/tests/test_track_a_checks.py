"""
트랙A 10개 조건 중 순수 비교 로직(check_*) 함수들의 단위 테스트.

check_gpu_length/check_psu_length 관련 테스트는 실제 사고 재현이다: 예전엔
gpu.length_mm이 None이면 `None + 20` 연산에서 TypeError로 서버가 죽는 버그가
있었다. DB 컬럼 자체는 NOT NULL이라 저장된 데이터로는 재현이 안 되지만,
방어적으로 여전히 크래시 없이 False를 반환해야 한다.
"""
import pytest

from apps.builds.services.track_a import (
    check_socket,
    check_ram_type,
    check_power,
    check_form_factor,
    check_gpu_length,
    check_cooler_height,
    check_psu_length,
    check_radiator,
    check_ram_cooler_clearance,
)
from apps.parts.models import PartGPU, PartPSU, PartCooler


@pytest.mark.django_db
class TestCheckSocket:
    def test_matching_sockets_pass(self, cpu, motherboard):
        assert check_socket(cpu, motherboard) is True

    def test_mismatched_sockets_fail(self, cpu, motherboard):
        motherboard.socket = "AM4"
        assert check_socket(cpu, motherboard) is False

    def test_formatting_difference_fails(self, cpu, motherboard):
        # "LGA1151"과 "LGA 1151"은 사람 눈엔 같지만 정확 일치 비교라 실패해야
        # 정상이다(정규화는 normalize_socket_names 명령어의 책임이지 여기가 아니다).
        cpu.socket = "LGA1151"
        motherboard.socket = "LGA 1151"
        assert check_socket(cpu, motherboard) is False


@pytest.mark.django_db
class TestCheckRamType:
    def test_matching_ddr_type_passes(self, ram, motherboard):
        assert check_ram_type(ram, motherboard) is True

    def test_mismatched_ddr_type_fails(self, ram, motherboard):
        motherboard.ram_type = "DDR5"
        assert check_ram_type(ram, motherboard) is False


@pytest.mark.django_db
class TestCheckPower:
    def test_sufficient_wattage_passes(self, gpu, psu):
        # gpu.recommended_psu_w=550, psu.wattage_w=750, 550*1.3=715 <= 750
        assert check_power(gpu, psu) is True

    def test_insufficient_wattage_fails(self, gpu, psu):
        psu.wattage_w = 600  # 550*1.3=715 > 600
        assert check_power(gpu, psu) is False

    def test_missing_recommended_power_passes_leniently(self, gpu, psu):
        gpu.recommended_psu_w = None
        assert check_power(gpu, psu) is True


@pytest.mark.django_db
class TestCheckFormFactor:
    def test_supported_form_factor_passes(self, motherboard, case):
        assert check_form_factor(motherboard, case) is True

    def test_unsupported_form_factor_fails(self, motherboard, case):
        case.supported_form_factors = ["ITX"]
        motherboard.form_factor = "ATX"
        assert check_form_factor(motherboard, case) is False


@pytest.mark.django_db
class TestCheckGpuLength:
    def test_fits_within_case_passes(self, gpu, case):
        assert check_gpu_length(gpu, case) is True

    def test_too_long_for_case_fails(self, gpu, case):
        case.max_gpu_length_mm = 200  # gpu.length_mm=240, 240+20 > 200
        assert check_gpu_length(gpu, case) is False

    def test_none_length_does_not_crash_and_fails_closed(self, case):
        # 실제 사고 재현: None + margin 연산으로 TypeError가 나던 버그.
        gpu_no_length = PartGPU(name="Unknown GPU", length_mm=None, benchmark_score=1000)
        assert check_gpu_length(gpu_no_length, case) is False


@pytest.mark.django_db
class TestCheckCoolerHeight:
    def test_air_cooler_fits_passes(self, air_cooler, case):
        assert check_cooler_height(air_cooler, case) is True

    def test_air_cooler_too_tall_fails(self, air_cooler, case):
        air_cooler.height_mm = 200  # case.max_cooler_height_mm=170
        assert check_cooler_height(air_cooler, case) is False

    def test_liquid_cooler_always_passes_this_condition(self, liquid_cooler, case):
        # 이 조건은 공랭 전용이라 수랭이면 무조건 통과해야 한다.
        assert check_cooler_height(liquid_cooler, case) is True

    def test_none_height_fails_closed(self, case):
        cooler = PartCooler(name="Unknown Cooler", cooling_type="공랭", height_mm=None)
        assert check_cooler_height(cooler, case) is False


@pytest.mark.django_db
class TestCheckPsuLength:
    def test_fits_within_case_passes(self, psu, case):
        assert check_psu_length(psu, case) is True

    def test_too_long_for_case_fails(self, psu, case):
        case.max_psu_length_mm = 150  # psu.length_mm=160, 160+30 > 150
        assert check_psu_length(psu, case) is False

    def test_none_psu_length_fails_closed(self, case):
        # 부품(PSU) 쪽 데이터가 없으면 확인 불가로 보고 거부한다.
        psu_no_length = PartPSU(name="Unknown PSU", wattage_w=750, length_mm=None)
        assert check_psu_length(psu_no_length, case) is False

    def test_case_max_length_none_passes_leniently(self, psu, case):
        # 케이스 쪽 데이터만 없으면(BuildCores 커버리지 한계) 통과시킨다.
        case.max_psu_length_mm = None
        assert check_psu_length(psu, case) is True


@pytest.mark.django_db
class TestCheckRadiator:
    def test_liquid_cooler_supported_size_passes(self, liquid_cooler, case):
        assert check_radiator(liquid_cooler, case) is True

    def test_liquid_cooler_unsupported_size_fails(self, liquid_cooler, case):
        liquid_cooler.radiator_size_mm = 480
        assert check_radiator(liquid_cooler, case) is False

    def test_air_cooler_always_passes_this_condition(self, air_cooler, case):
        assert check_radiator(air_cooler, case) is True

    def test_case_empty_radiator_list_passes_leniently(self, liquid_cooler, case):
        case.supported_radiator_sizes_mm = []
        assert check_radiator(liquid_cooler, case) is True


@pytest.mark.django_db
class TestCheckRamCoolerClearance:
    def test_liquid_cooler_always_passes(self, ram, liquid_cooler):
        assert check_ram_cooler_clearance(ram, liquid_cooler) is True

    def test_missing_data_passes_leniently(self, ram, air_cooler):
        # 현재 방침: RAM 높이/쿨러 클리어런스 데이터가 BuildCores에 없어서
        # 데이터 부재 시엔 "확인 필요" 폴백으로 통과시킨다(8·9번 조건과 다름).
        ram.heatsink_height_mm = None
        assert check_ram_cooler_clearance(ram, air_cooler) is True

    def test_ram_too_tall_for_clearance_fails(self, ram, air_cooler):
        ram.heatsink_height_mm = 50  # air_cooler.ram_clearance_mm=40
        assert check_ram_cooler_clearance(ram, air_cooler) is False
