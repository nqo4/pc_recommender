"""
근거: DB스키마설계서.md 3.3~3.11 (part_cpu ~ benchmark_fps_reference)
관련 요구사항: SFR-003(트랙A 10개 조건), SFR-004(가격/스펙 조회), DAR-002, DAR-003

가격/스펙 출처 우선순위(기획서 10.1, 6차 개정 — 2026.07 다나와 단일소스 전환):
  - 가격: 다나와(스크래핑) 단일 소스. 네이버쇼핑 폴백은 제거했다(매칭 실패율이 높으면
    컴퓨존 스크래퍼를 대체/보완 소스로 검토 예정 — 기획서 9장 리스크).
    ※ 쿠팡파트너스·11번가·G마켓은 입점 판매자 전용 API라 일반 조회 용도로 사용할 수 없어 제외 확정
  - 스펙/치수: BuildCores OpenDB(주 소스, GitHub 미러링 방식 — 공식 API 없음) → 네이버쇼핑 또는 다나와(보완)
"""
from django.db import models
from django.contrib.postgres.fields import ArrayField


PRICE_SOURCE_CHOICES = [
    # naver_shopping은 단일소스 전환(2026.07) 이후 신규 조회에는 쓰이지 않지만,
    # 과거에 이 값으로 저장된 기존 행이 있어 choice 자체는 유지한다.
    ("naver_shopping", "네이버쇼핑(사용 중단, 과거 데이터 호환용)"),
    ("danawa", "다나와(단일 소스, 스크래핑)"),
]

SPEC_SOURCE_CHOICES = [
    ("buildcores", "BuildCores OpenDB(GitHub 미러링, 공식 API 없음)"),
    ("naver_shopping", "네이버쇼핑"),
    ("danawa", "다나와(스크래핑)"),
    ("mediawiki", "MediaWiki API"),
]


# ---------------------------------------------------------------------------
# 제조사/시리즈 분류 (DB설계서 개정 — 제조사별 테이블 분리 대신 조회 테이블+FK로 구성)
#
# CPU(Intel/AMD), GPU(NVIDIA GeForce/AMD Radeon)처럼 제조사·시리즈 구분이 트랙A
# 호환성 검사·가격 비교 쿼리에서 의미를 갖는 카테고리에 한해 도입한다. 카테고리별
# 물리 테이블(part_cpu, part_gpu 등)은 쪼개지 않는다 — 쪼개면 "이 소켓에 맞는 CPU
# 전체 조회" 같은 트랙A/예산 비교 쿼리가 제조사마다 UNION이 필요해져서 지금 서비스
# 구조(카테고리 하나를 통째로 스캔)와 맞지 않는다. 대신 Manufacturer/ProductSeries
# FK로 얼마든지 제조사·시리즈별 필터링이 가능하다.
# 케이스/PSU/쿨러/저장장치는 시리즈 구분이 뚜렷하지 않아 그대로 둔다.
# ---------------------------------------------------------------------------
class Manufacturer(models.Model):
    """카테고리 공용 제조사 조회 테이블. 예: Intel, AMD, NVIDIA, 삼성전자, ASUS, MSI ..."""

    name = models.CharField(max_length=100, unique=True)
    # 다나와/BuildCores 등에서 표기가 제각각이라("삼성"/"Samsung"/"삼성전자")
    # 정규화된 키를 별도로 둔다. 예: name_normalized="samsung"
    name_normalized = models.CharField(max_length=100, blank=True, db_index=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "manufacturer"
        ordering = ["name"]

    def __str__(self):
        return self.name


class ProductSeries(models.Model):
    """
    제조사 + 카테고리별 제품 시리즈.
    예: (Intel, cpu, "Core i7 14세대"), (NVIDIA, gpu, "GeForce RTX 40"),
        (AMD, gpu, "Radeon RX 7000"), (ASUS, motherboard, "ROG Strix")
    """

    class Category(models.TextChoices):
        CPU = "cpu", "CPU"
        GPU = "gpu", "GPU"
        RAM = "ram", "RAM"
        MOTHERBOARD = "motherboard", "메인보드"

    manufacturer = models.ForeignKey(Manufacturer, on_delete=models.CASCADE, related_name="series")
    category = models.CharField(max_length=20, choices=Category.choices, db_index=True)
    name = models.CharField(max_length=100)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "product_series"
        unique_together = ("manufacturer", "category", "name")
        ordering = ["category", "manufacturer", "name"]
        verbose_name_plural = "product series"

    def __str__(self):
        return f"{self.manufacturer.name} / {self.get_category_display()} / {self.name}"


class PriceSpecMixin(models.Model):
    """8개 부품 테이블이 공통으로 갖는 가격/스펙 출처 필드 (DAR-004 TTL 정책 근거)"""

    # [신설] 다나와 상품 고유번호(pcode/productSeq). 카탈로그를 다나와 카테고리
    # 목록에서 직접 수집하는 방식으로 전환하면서 추가했다 — 이름 문자열 유사도
    # 대신 이 값으로 get_or_create를 하면 재수집해도 중복이 생기지 않고,
    # 상품명이 나중에 바뀌어도(예: 상세설명 개편) 같은 상품으로 계속 추적된다.
    danawa_product_seq = models.IntegerField(null=True, blank=True, unique=True)

    price_krw = models.IntegerField(null=True, blank=True, db_index=True)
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
    manufacturer = models.CharField(max_length=32, blank=True)  # 원본 스크래핑 표기(레거시, 자유 텍스트)
    # 제조사/시리즈 분류(신설). brand: Intel/AMD. 기존 카탈로그 데이터는 브랜드
    # 매핑 전이라 null 허용 — normalize_manufacturers 류 배치 명령으로 채워 넣는다.
    brand = models.ForeignKey(
        Manufacturer, null=True, blank=True, on_delete=models.SET_NULL, related_name="cpus",
    )
    series = models.ForeignKey(
        ProductSeries, null=True, blank=True, on_delete=models.SET_NULL, related_name="cpus",
    )  # 예: "Core i7 14세대", "Ryzen 9000"
    socket = models.CharField(max_length=32, db_index=True)  # 트랙A 조건 1
    cores = models.IntegerField(null=True, blank=True)
    # [신설, 2026.07] 인텔 하이브리드 아키텍처(P+E코어) 대응 — estimate_cpu_benchmark_scores에서
    # "코어 수 × 클럭" 추정식이 P코어/E코어를 동일 가중치로 잘못 합산하지 않도록 분리 저장한다.
    # 다나와 표기 "P8+E16코어"에서 그대로 뽑는다. AMD처럼 균질 코어 CPU는 둘 다 null로 두고
    # 기존 cores(합계) 필드만 쓴다.
    p_cores = models.IntegerField(null=True, blank=True)
    e_cores = models.IntegerField(null=True, blank=True)
    threads = models.IntegerField(null=True, blank=True)
    base_clock_ghz = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    boost_clock_ghz = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    tdp_w = models.IntegerField(null=True, blank=True)  # 참고용, 조건3 계산식에는 미사용(확정)
    benchmark_score = models.IntegerField(null=True, blank=True)
    # *** 신설(2026.07): 실측(다나와 시네벤치R23)과 추정(estimate_cpu_benchmark_scores)
    # 점수가 서로 다른 척도라는 게 밝혀져서(같은 9600X 기준 실측 16998 vs 추정 324),
    # 어느 쪽인지 명시적으로 구분해야 한다 — 안 그러면 PC 용도 기준값을 하나 정할 때
    # 어느 스케일에 맞출지 판단할 방법이 없다. ***
    benchmark_is_estimated = models.BooleanField(default=False, db_index=True)
    # GPU와 같은 이유(노트북 전용 부품 배제)로 CPU에도 추가한다.
    is_mobile = models.BooleanField(default=False, db_index=True)

    # *** 신설(2026.07, 실사용자 제공 OpenDB 연동): 다나와 스크래핑만으로는
    # L3 캐시·마이크로아키텍처 데이터를 얻을 수 없었다(다나와 목록/상세페이지
    # 표기에 없거나 일관성이 없음) — 게임별 L3 캐시 민감도 판단(AI 종합 검수)에
    # 필요해서, 별도 오픈소스 부품 스펙 DB(OpenDB)를 danawa_product_seq 기준으로
    # 매칭해 채워 넣는다(enrich_cpu_from_opendb 커맨드). 매칭 안 된 CPU는 계속
    # null로 남는다(다나와 데이터만으로도 견적 생성 자체는 문제없이 동작함 —
    # 이 필드들은 어디까지나 "있으면 더 좋은" 보강 데이터). ***
    l3_cache_mb = models.FloatField(null=True, blank=True)
    microarchitecture = models.CharField(max_length=100, blank=True)
    opendb_match_confidence = models.CharField(max_length=16, blank=True)  # high/medium/low/none

    class Meta:
        db_table = "part_cpu"
        ordering = ["benchmark_score"]

    def __str__(self):
        return self.name


class PartGPU(PriceSpecMixin):
    name = models.CharField(max_length=255)
    manufacturer = models.CharField(max_length=32, blank=True)  # 원본 스크래핑 표기(레거시, 자유 텍스트)
    # 제조사/시리즈 분류(신설). GPU는 "칩 제조사"와 "보드 파트너"가 다르다 —
    # 예: "NVIDIA GeForce RTX 4070 ASUS TUF Gaming" → chipset_brand=NVIDIA, board_partner=ASUS.
    chipset_brand = models.ForeignKey(
        Manufacturer, null=True, blank=True, on_delete=models.SET_NULL, related_name="gpus_by_chipset",
    )  # NVIDIA / AMD
    board_partner = models.ForeignKey(
        Manufacturer, null=True, blank=True, on_delete=models.SET_NULL, related_name="gpus_by_board_partner",
    )  # ASUS / MSI / 기가바이트 / 조텍 / 사파이어 등
    series = models.ForeignKey(
        ProductSeries, null=True, blank=True, on_delete=models.SET_NULL, related_name="gpus",
    )  # 예: "GeForce RTX 40", "Radeon RX 7000"
    vram_gb = models.IntegerField(null=True, blank=True)
    length_mm = models.IntegerField()  # 트랙A 조건 6
    recommended_psu_w = models.IntegerField(null=True, blank=True)  # 트랙A 조건 3
    benchmark_score = models.IntegerField(null=True, blank=True)
    # *** 신설(2026.07): CPU와 같은 이유로 추가 — GPU는 지금은 전부 추정치지만,
    # 나중에 실제 PassMark 데이터를 넣게 되면 CPU와 똑같은 척도 혼재 문제가
    # 생길 수 있어서 미리 구분 필드를 둔다. ***
    benchmark_is_estimated = models.BooleanField(default=False, db_index=True)
    # [신설, 2026.07] PassMark 벤치마크가 없는 최신 GPU(특히 RTX 50 시리즈)를 위해
    # 다나와 목록 스펙에서 스트림 프로세서 수 × 부스트클럭으로 추정 점수를 계산할
    # 근거 데이터. estimate_gpu_benchmark_scores 커맨드에서 사용한다.
    stream_processor_count = models.IntegerField(null=True, blank=True)
    boost_clock_mhz = models.IntegerField(null=True, blank=True)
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
    # 제조사/시리즈 분류(신설). 기존에 RAM은 manufacturer 텍스트 필드조차 없었다.
    brand = models.ForeignKey(
        Manufacturer, null=True, blank=True, on_delete=models.SET_NULL, related_name="rams",
    )  # 삼성전자 / SK하이닉스 / Corsair / G.Skill 등
    series = models.ForeignKey(
        ProductSeries, null=True, blank=True, on_delete=models.SET_NULL, related_name="rams",
    )  # 예: "Vengeance", "Trident Z" (없으면 비워둠)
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
    # [신설] PSU/케이스/쿨러와 마찬가지로 기존엔 저장장치에 제조사 필드가 없었다.
    manufacturer = models.CharField(max_length=100, blank=True)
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
    # 제조사/시리즈 분류(신설). 기존에 메인보드는 manufacturer 텍스트 필드조차 없었다.
    brand = models.ForeignKey(
        Manufacturer, null=True, blank=True, on_delete=models.SET_NULL, related_name="motherboards",
    )  # ASUS / MSI / 기가바이트 / ASRock 등
    series = models.ForeignKey(
        ProductSeries, null=True, blank=True, on_delete=models.SET_NULL, related_name="motherboards",
    )  # 예: "ROG Strix", "TUF Gaming" (없으면 비워둠)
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
    # [신설] 기존엔 PSU에 제조사 필드가 아예 없었다 — 다나와 목록 수집(makerName:
    # 쿨러마스터/마이크로닉스 등)으로 카탈로그를 채우면서 CPU/GPU와 같은 방식
    # (raw 텍스트, 시리즈 FK는 안 둠 — 설계상 PSU/쿨러/케이스는 시리즈 구분 제외)으로 추가.
    manufacturer = models.CharField(max_length=100, blank=True)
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
    # [신설] PSU/케이스와 마찬가지로 기존엔 쿨러에 제조사 필드가 없었다.
    manufacturer = models.CharField(max_length=100, blank=True)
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
    # [신설] PSU와 마찬가지로 기존엔 케이스에 제조사 필드가 없었다.
    manufacturer = models.CharField(max_length=100, blank=True)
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


class DiscontinuedPart(models.Model):
    """
    [신설] "보유 부품 기반 견적" 기능용 — 단종되었거나 더 이상 판매되지 않아
    가격 정보가 없는 부품의 스펙만 저장하는 전용 테이블.

    *** 기존 PartCPU 등 카탈로그 테이블과 절대 섞지 않는다 *** — 이 테이블의
    레코드는 "새로 살 수 있는 상품"이 아니라 "사용자가 이미 갖고 있는 부품의
    스펙 참고용"이라서, 신규 견적(트랙A 부품 후보 풀)에 절대 섞이면 안 된다
    (가격도 없고 구매 불가능하므로 예산 계산에 포함되면 안 됨).

    카테고리마다 스펙 필드가 다르므로(소켓/TDP vs 라디에이터 크기 등) 고정
    컬럼 대신 JSON으로 유연하게 저장한다. 스펙 파싱은 기존 다나와 스크래핑
    파서(apps/builds/services/external.py)를 그대로 재사용해 채운다.

    공용 캐시로 운영한다(확정, 2026.07) — 한 번 스크래핑해서 저장하면
    danawa_product_seq로 같은 부품을 요청한 다른 사용자도 재사용한다
    (매번 재스크래핑하지 않음).
    """

    class Category(models.TextChoices):
        CPU = "cpu", "CPU"
        GPU = "gpu", "GPU"
        MOTHERBOARD = "motherboard", "메인보드"
        RAM = "ram", "RAM"
        STORAGE = "storage", "저장장치"
        PSU = "psu", "PSU"
        COOLER = "cooler", "쿨러"
        CASE = "case", "케이스"

    category = models.CharField(max_length=16, choices=Category.choices)
    name = models.CharField(max_length=255)
    manufacturer = models.CharField(max_length=100, blank=True)
    # [신설, 2026.07] 이 부품을 찾을 때 실제로 검색에 쓴 원문(예: Steam 요구사양의
    # "Intel Core i5-6600K"). name은 다나와에서 긁어온 한글 상품명이라 원문(대개 영문)과
    # 형태가 완전히 달라서, name으로 재검색 캐시 히트를 노리면 언어가 달라 거의 항상
    # 실패한다(실측 확인됨) — source_query를 따로 저장해 "같은 문구로 또 검색하면
    # 캐시로 바로 히트"가 되도록 한다.
    source_query = models.CharField(max_length=255, blank=True, db_index=True)
    # 다나와 상품 고유번호 — 같은 단종 부품 재요청 시 캐시 히트 판단 근거.
    # 스크래핑으로도 못 찾은 경우(사용자가 직접 스펙을 입력하는 등)엔 없을 수 있어 null 허용.
    danawa_product_seq = models.IntegerField(null=True, blank=True, unique=True)
    specs = models.JSONField(default=dict, blank=True)
    spec_source = models.CharField(max_length=32, default="danawa", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "discontinued_part"
        indexes = [models.Index(fields=["category", "name"])]

    def __str__(self):
        return f"[단종] {self.get_category_display()} {self.name}"
