"""
근거: DB스키마설계서.md 3.3~3.11 (part_cpu ~ benchmark_fps_reference)
관련 요구사항: SFR-003(트랙A 10개 조건), SFR-004(가격/스펙 조회), DAR-002, DAR-003

가격/스펙 출처 우선순위(기획서 10.1 최종 확정, 5차 개정):
  - 가격: 네이버쇼핑(주 소스) → 다나와(공식 API 없음, 스크래핑으로만 접근 가능, 최후 폴백)
    ※ 쿠팡파트너스·11번가·G마켓은 입점 판매자 전용 API라 일반 조회 용도로 사용할 수 없어 제외 확정
  - 스펙/치수: BuildCores OpenDB(주 소스, GitHub 미러링 방식 — 공식 API 없음) → 네이버쇼핑 또는 다나와(보완)
"""
from django.db import models
from django.contrib.postgres.fields import ArrayField


PRICE_SOURCE_CHOICES = [
    ("naver_shopping", "네이버쇼핑(주 소스)"),
    ("danawa", "다나와(공식 API 없음, 스크래핑 최후 폴백)"),
]

SPEC_SOURCE_CHOICES = [
    ("buildcores", "BuildCores OpenDB(GitHub 미러링, 공식 API 없음)"),
    ("naver_shopping", "네이버쇼핑"),
    ("danawa", "다나와(스크래핑)"),
    ("mediawiki", "MediaWiki API"),
]


class PriceSpecMixin(models.Model):
    """8개 부품 테이블이 공통으로 갖는 가격/스펙 출처 필드 (DAR-004 TTL 정책 근거)"""

    price_krw = models.IntegerField(null=True, blank=True)
    price_source = models.CharField(max_length=32, choices=PRICE_SOURCE_CHOICES, blank=True)
    price_updated_at = models.DateTimeField(null=True, blank=True)
    # DB스키마설계서.md 확인필요 항목: 다나와 스크래핑 실패 추적용
    price_fetch_failed_count = models.PositiveIntegerField(default=0)
    spec_source = models.CharField(max_length=32, choices=SPEC_SOURCE_CHOICES, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class PartCPU(PriceSpecMixin):
    name = models.CharField(max_length=255)
    manufacturer = models.CharField(max_length=32, blank=True)
    socket = models.CharField(max_length=32, db_index=True)  # 트랙A 조건 1
    cores = models.IntegerField(null=True, blank=True)
    threads = models.IntegerField(null=True, blank=True)
    base_clock_ghz = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    boost_clock_ghz = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    tdp_w = models.IntegerField(null=True, blank=True)  # 참고용, 조건3 계산식에는 미사용(확정)
    benchmark_score = models.IntegerField(null=True, blank=True)
    # GPU와 같은 이유(노트북 전용 부품 배제)로 CPU에도 추가한다.
    is_mobile = models.BooleanField(default=False, db_index=True)

    class Meta:
        db_table = "part_cpu"
        ordering = ["benchmark_score"]

    def __str__(self):
        return self.name


class PartGPU(PriceSpecMixin):
    name = models.CharField(max_length=255)
    manufacturer = models.CharField(max_length=32, blank=True)
    vram_gb = models.IntegerField(null=True, blank=True)
    length_mm = models.IntegerField()  # 트랙A 조건 6
    recommended_psu_w = models.IntegerField(null=True, blank=True)  # 트랙A 조건 3
    benchmark_score = models.IntegerField(null=True, blank=True)
    # *** 확정(2026.07): 대량 등록된 카탈로그에 "GeForce GTX 1070 with Max-Q Design",
    # "GeForce GTX 1070 (Mobile)" 같은 노트북 전용 GPU가 섞여 있어서, 데스크탑
    # 견적에 노트북용 GPU가 추천되는 문제가 있었다. 이름 패턴으로 걸러서
    # 표시해두고, 견적 생성 쿼리에서 항상 제외한다. ***
    is_mobile = models.BooleanField(default=False, db_index=True)

    class Meta:
        db_table = "part_gpu"
        ordering = ["benchmark_score"]

    def __str__(self):
        return self.name


class PartRAM(PriceSpecMixin):
    class DDRType(models.TextChoices):
        DDR4 = "DDR4", "DDR4"
        DDR5 = "DDR5", "DDR5"

    name = models.CharField(max_length=255)
    ddr_type = models.CharField(max_length=8, choices=DDRType.choices, db_index=True)  # 조건 2
    capacity_gb = models.IntegerField()
    speed_mhz = models.IntegerField(null=True, blank=True)
    heatsink_height_mm = models.IntegerField(null=True, blank=True)  # 조건 10

    class Meta:
        db_table = "part_ram"
        ordering = ["capacity_gb"]

    def __str__(self):
        return self.name


class PartStorage(PriceSpecMixin):
    class StorageType(models.TextChoices):
        SSD = "SSD", "SSD"
        HDD = "HDD", "HDD"

    name = models.CharField(max_length=255)
    type = models.CharField(max_length=8, choices=StorageType.choices)
    interface = models.CharField(max_length=16, blank=True)  # NVMe / SATA
    capacity_gb = models.IntegerField()

    class Meta:
        db_table = "part_storage"
        ordering = ["capacity_gb"]

    def __str__(self):
        return self.name


class PartMotherboard(PriceSpecMixin):
    class FormFactor(models.TextChoices):
        ATX = "ATX", "ATX"
        MATX = "M-ATX", "M-ATX"
        ITX = "ITX", "ITX"

    class RAMType(models.TextChoices):
        DDR4 = "DDR4", "DDR4"
        DDR5 = "DDR5", "DDR5"

    name = models.CharField(max_length=255)
    socket = models.CharField(max_length=32, db_index=True)  # 조건 1
    ram_type = models.CharField(max_length=8, choices=RAMType.choices)  # 조건 2
    form_factor = models.CharField(max_length=16, choices=FormFactor.choices)  # 조건 5

    class Meta:
        db_table = "part_motherboard"

    def __str__(self):
        return self.name


class PartPSU(PriceSpecMixin):
    class FormFactor(models.TextChoices):
        ATX = "ATX", "ATX"
        SFX = "SFX", "SFX"

    name = models.CharField(max_length=255)
    wattage_w = models.IntegerField()  # 조건 3
    length_mm = models.IntegerField()  # 조건 8
    form_factor = models.CharField(max_length=8, choices=FormFactor.choices, blank=True)

    class Meta:
        db_table = "part_psu"
        ordering = ["wattage_w"]

    def __str__(self):
        return self.name


class PartCooler(PriceSpecMixin):
    class CoolingType(models.TextChoices):
        AIR = "공랭", "공랭"
        LIQUID = "수랭", "수랭"

    name = models.CharField(max_length=255)
    cooling_type = models.CharField(max_length=8, choices=CoolingType.choices)  # 기능5
    height_mm = models.IntegerField(null=True, blank=True)  # 공랭 전용, 조건 7
    radiator_size_mm = models.IntegerField(null=True, blank=True)  # 수랭 전용, 조건 9
    ram_clearance_mm = models.IntegerField(null=True, blank=True)  # 조건 10
    supported_sockets = ArrayField(models.CharField(max_length=32), blank=True, default=list)
    has_rgb = models.BooleanField(default=False)  # 기능5 RGB 옵션 매칭

    class Meta:
        db_table = "part_cooler"

    def __str__(self):
        return self.name


class PartCase(PriceSpecMixin):
    name = models.CharField(max_length=255)
    supported_form_factors = ArrayField(models.CharField(max_length=16))  # 조건 5
    max_gpu_length_mm = models.IntegerField()  # 조건 6
    max_cooler_height_mm = models.IntegerField()  # 조건 7
    max_psu_length_mm = models.IntegerField()  # 조건 8
    supported_radiator_sizes_mm = ArrayField(models.IntegerField(), blank=True, default=list)  # 조건 9
    placement_tags = ArrayField(models.CharField(max_length=16), blank=True, default=list)  # 기능5 배치위치
    has_rgb_panel = models.BooleanField(default=False)  # 기능5 RGB 옵션
    noise_level = models.CharField(max_length=16, blank=True)

    class Meta:
        db_table = "part_case"

    def __str__(self):
        return self.name


class BenchmarkFpsReference(models.Model):
    """DAR-003 FPS 참조 테이블. UL Benchmarks 등 유료 API는 미채택(확정)."""

    class Resolution(models.TextChoices):
        FHD = "FHD", "FHD"
        QHD = "QHD", "QHD"
        UHD = "UHD", "UHD"

    class DataSource(models.TextChoices):
        SELF_RESEARCH = "self_research", "자체 리서치"
        GEMINI_ESTIMATE = "gemini_estimate", "Gemini 추정"

    cpu = models.ForeignKey(PartCPU, null=True, blank=True, on_delete=models.CASCADE, related_name="fps_references")
    gpu = models.ForeignKey(PartGPU, null=True, blank=True, on_delete=models.CASCADE, related_name="fps_references")
    game = models.ForeignKey("games.Game", null=True, blank=True, on_delete=models.CASCADE, related_name="fps_references")
    resolution = models.CharField(max_length=8, choices=Resolution.choices)
    estimated_fps = models.IntegerField(null=True, blank=True)
    data_source = models.CharField(max_length=32, choices=DataSource.choices)
    # DAR-004: 벤치마크/성능 데이터 30~90일 TTL
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "benchmark_fps_reference"
        indexes = [models.Index(fields=["cpu", "gpu", "game", "resolution"])]

    def __str__(self):
        return f"{self.cpu_id}-{self.gpu_id}-{self.game_id}-{self.resolution}"
