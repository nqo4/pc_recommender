"""
트랙A 호환성 조건 테스트용 공용 fixture. 각 부품 카테고리의 "기본적으로 서로
호환되는" 최소 구성을 만들어두고, 개별 테스트에서 필요한 필드만 바꿔서 쓴다.
"""
import pytest

from apps.parts.models import PartCPU, PartGPU, PartMotherboard, PartRAM, PartPSU, PartCooler, PartCase


@pytest.fixture
def cpu(db):
    return PartCPU.objects.create(name="Intel Core i5-8400", socket="LGA 1151", benchmark_score=10000)


@pytest.fixture
def gpu(db):
    return PartGPU.objects.create(
        name="GeForce RTX 3060", length_mm=240, recommended_psu_w=550, benchmark_score=15000
    )


@pytest.fixture
def motherboard(db):
    return PartMotherboard.objects.create(
        name="ASUS B760M", socket="LGA 1151", ram_type="DDR4", form_factor="M-ATX"
    )


@pytest.fixture
def ram(db):
    return PartRAM.objects.create(name="16GB DDR4", ddr_type="DDR4", capacity_gb=16)


@pytest.fixture
def psu(db):
    return PartPSU.objects.create(name="750W PSU", wattage_w=750, length_mm=160)


@pytest.fixture
def air_cooler(db):
    return PartCooler.objects.create(name="Air Cooler", cooling_type="공랭", height_mm=155, ram_clearance_mm=40)


@pytest.fixture
def liquid_cooler(db):
    return PartCooler.objects.create(name="AIO 240", cooling_type="수랭", radiator_size_mm=240)


@pytest.fixture
def case(db):
    return PartCase.objects.create(
        name="Mid Tower",
        supported_form_factors=["ATX", "M-ATX", "ITX"],
        max_gpu_length_mm=340,
        max_cooler_height_mm=170,
        max_psu_length_mm=200,
        supported_radiator_sizes_mm=[240, 280, 360],
    )
