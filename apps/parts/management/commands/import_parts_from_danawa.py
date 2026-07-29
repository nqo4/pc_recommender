"""
[신설] 다나와 카테고리 목록에서 부품을 직접 수집해 카탈로그를 새로 만든다.
기존 sync_buildcores_opendb/import_benchmark_scores는 "이미 있는 부품"만
채워주는 명령이라, 카탈로그 자체(이름 목록)를 만드는 명령이 코드베이스에
없었다 — 이 명령이 그 빈 자리를 채운다.

*** 9개 카테고리(CPU/GPU/RAM/메인보드/PSU/케이스/쿨러/SSD/HDD) 전부 구현
완료(실측 검증됨). ***

동작 방식: get_or_create를 danawa_product_seq 기준으로 하므로 여러 번 실행해도
중복이 생기지 않는다(재실행 시 가격/스펙만 갱신).

사용 예:
  python manage.py import_parts_from_danawa --category cpu --pages 4 --dry-run
  python manage.py import_parts_from_danawa --category ram --pages 8
"""
import time

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.parts.models import Manufacturer, PartCPU, PartGPU, PartRAM, PartMotherboard, PartPSU, PartCase, PartCooler, PartStorage
from apps.builds.services.external import (
    fetch_danawa_category_page, parse_danawa_category_products,
    parse_cpu_spec_tokens, parse_gpu_spec_tokens, infer_gpu_chipset_brand, parse_gpu_vram_gb,
    parse_ram_spec_tokens, parse_ram_capacity_gb, parse_motherboard_spec_tokens,
    parse_psu_spec_tokens, parse_case_spec_tokens, parse_cooler_spec_tokens,
    parse_ssd_spec_tokens, parse_hdd_spec_tokens, parse_storage_capacity_gb, resolve_manufacturer_key,
    _ACCESSORY_KEYWORDS_RE,
)

_ALL_CATEGORIES = ["cpu", "gpu", "ram", "motherboard", "ssd", "hdd", "case", "psu", "cooler"]


def _cpu_defaults(product, spec, manufacturers):
    """CPU는 makerName이 칩 제조사(AMD/인텔) 그 자체다."""
    if "socket" not in spec:
        return None, "소켓 파싱 실패"
    brand_key = resolve_manufacturer_key(product["maker_name"])
    result = dict(
        name=product["name"], manufacturer=product["maker_name"], brand=manufacturers.get(brand_key),
        socket=spec.get("socket", ""), cores=spec.get("cores"), threads=spec.get("threads"),
        p_cores=spec.get("p_cores"), e_cores=spec.get("e_cores"),
        base_clock_ghz=spec.get("base_clock_ghz"), boost_clock_ghz=spec.get("boost_clock_ghz"),
        tdp_w=spec.get("tdp_w"), is_mobile=False,
    )
    # *** 확정(2026.07, 재보정 작업 중 발견한 별개의 버그): 예전엔 benchmark_score를
    # 항상 defaults에 넣어서, 재수집 때 다나와가 이번엔 점수를 안 보여주면(일시적
    # 파싱 실패 등) 기존에 있던 실측/추정 점수가 None으로 덮어써졌다. 이제 이번에
    # 실제로 점수를 받아온 경우에만 defaults에 넣는다(못 받으면 기존 값을 그대로
    # 둔다) — 실측값을 받았으면 benchmark_is_estimated도 확실히 False로 되돌린다. ***
    if spec.get("benchmark_score") is not None:
        result["benchmark_score"] = spec["benchmark_score"]
        result["benchmark_is_estimated"] = False
    return result, None


def _gpu_defaults(product, spec, manufacturers):
    """
    GPU는 makerName이 보드 파트너(MSI/PALIT 등)라서 칩 제조사(NVIDIA/AMD)는
    상품명에서 별도로 추론한다(infer_gpu_chipset_brand, 실측 검증됨).
    """
    if "length_mm" not in spec:
        return None, "길이(length_mm) 파싱 실패 — NOT NULL 필드라 저장 불가"
    chipset_key = infer_gpu_chipset_brand(product["name"])
    board_key = resolve_manufacturer_key(product["maker_name"])
    result = dict(
        name=product["name"], manufacturer=product["maker_name"],
        chipset_brand=manufacturers.get(chipset_key) if chipset_key else None,
        board_partner=manufacturers.get(board_key),
        vram_gb=parse_gpu_vram_gb(product["name"]),
        length_mm=spec.get("length_mm"),
        recommended_psu_w=spec.get("recommended_psu_w"),
        stream_processor_count=spec.get("stream_processor_count"),
        boost_clock_mhz=spec.get("boost_clock_mhz"),
        is_mobile=False,
    )
    # *** 확정(2026.07): GPU는 다나와 목록에 벤치마크가 원래 없어(추후
    # estimate_gpu_benchmark_scores로 보완) spec.get("benchmark_score")가 항상 None이다.
    # 이걸 그대로 defaults에 넣으면 재수집할 때마다(가격 갱신 목적이라도) 이미 계산해둔
    # 추정 점수가 매번 None으로 지워지는 훨씬 심각한 버그가 있었다 — CPU와 같은 이유로
    # "이번에 실제로 받아온 경우에만" 넣도록 고쳤다. ***
    if spec.get("benchmark_score") is not None:
        result["benchmark_score"] = spec["benchmark_score"]
        result["benchmark_is_estimated"] = False
    return result, None


def _ram_defaults(product, spec, manufacturers):
    """
    RAM은 brandName(소비자 브랜드, 예: KLEVV/Crucial)이 있으면 그걸 우선하고,
    없으면 makerName(모기업, 예: 삼성전자/TeamGroup)을 쓴다(실측 검증됨).
    한글 제조사명("삼성전자","마이크론")은 resolve_manufacturer_key로 변환한다.
    """
    if "ddr_type" not in spec:
        return None, "DDR 규격 파싱 실패"
    capacity = parse_ram_capacity_gb(product["name"])
    if capacity is None:
        return None, "용량(capacity_gb) 파싱 실패 — NOT NULL 필드라 저장 불가"

    display_brand = product["brand_name"] or product["maker_name"]
    brand_key = resolve_manufacturer_key(product["brand_name"]) or resolve_manufacturer_key(product["maker_name"])
    return dict(
        name=product["name"], brand=manufacturers.get(brand_key),
        ddr_type=spec.get("ddr_type"), capacity_gb=capacity,
        speed_mhz=spec.get("speed_mhz"), heatsink_height_mm=spec.get("heatsink_height_mm"),
    ), None


def _motherboard_defaults(product, spec, manufacturers):
    """메인보드는 makerName이 브랜드(ASUS/MSI/GIGABYTE) 그 자체다(CPU와 동일 패턴)."""
    missing = [f for f in ("socket", "ram_type", "form_factor") if f not in spec]
    if missing:
        return None, f"{'/'.join(missing)} 파싱 실패 — 전부 NOT NULL 필드라 저장 불가"
    brand_key = resolve_manufacturer_key(product["maker_name"])
    return dict(
        name=product["name"], brand=manufacturers.get(brand_key),
        socket=spec.get("socket", ""), ram_type=spec.get("ram_type", ""),
        form_factor=spec.get("form_factor", ""),
    ), None


def _psu_defaults(product, spec, manufacturers):
    """PSU는 makerName이 브랜드(쿨러마스터/마이크로닉스 등) 그 자체다."""
    missing = [f for f in ("wattage_w", "length_mm") if f not in spec]
    if missing:
        return None, f"{'/'.join(missing)} 파싱 실패 — NOT NULL 필드라 저장 불가"
    brand_key = resolve_manufacturer_key(product["maker_name"])
    return dict(
        name=product["name"], manufacturer=product["maker_name"],
        wattage_w=spec.get("wattage_w"), length_mm=spec.get("length_mm"),
        form_factor=spec.get("form_factor", ""),
    ), None


def _case_defaults(product, spec, manufacturers):
    """케이스는 makerName 이 브랜드 그 자체다. 라디에이터 지원 목록은 목록 데이터에
    없어 빈 리스트로 저장된다 (조건 9 는 아직 이 부품에 한해 미채움 — 알려진 한계)."""
    missing = [f for f in ("supported_form_factors", "max_gpu_length_mm", "max_cooler_height_mm", "max_psu_length_mm") if f not in spec]
    if missing:
        return None, f"{'/'.join(missing)} 파싱 실패 — 전부 NOT NULL 필드라 저장 불가"
    brand_key = resolve_manufacturer_key(product["maker_name"])
    return dict(
        name=product["name"], manufacturer=product["maker_name"],
        supported_form_factors=spec.get("supported_form_factors", []),
        max_gpu_length_mm=spec.get("max_gpu_length_mm"),
        max_cooler_height_mm=spec.get("max_cooler_height_mm"),
        max_psu_length_mm=spec.get("max_psu_length_mm"),
        placement_tags=spec.get("placement_tags", []),
        has_rgb_panel=spec.get("has_rgb_panel", False),
        case_size=spec.get("case_size"),
    ), None


def _cooler_defaults(product, spec, manufacturers):
    """쿨러는 makerName이 브랜드 그 자체다."""
    if "cooling_type" not in spec:
        return None, "냉각방식(cooling_type) 파싱 실패 — NOT NULL 필드라 저장 불가"
    # *** 확정(2026.07, 실사용자가 발견한 심각한 버그): 키워드 필터로 M.2 방열판류는
    # 걸러내지만, 이름이 다른 방식으로 지어진 비슷한 사고(RAM 방열판, VRM 방열판 등)는
    # 여전히 뚫고 들어올 수 있다. 물리적으로 실제 CPU 공랭 쿨러는 아무리 낮아도
    # 15mm 밑으로는 없다(초저프로파일 쿨러도 보통 40mm 이상) — 이 밑이면 이름과
    # 무관하게 "쿨러가 아닌 다른 부품용 방열판이 잘못 분류된 것"으로 보고 거른다. ***
    height_mm = spec.get("height_mm")
    cooling_type = spec.get("cooling_type")
    if cooling_type == "공랭" and height_mm is not None and height_mm < 15:
        return None, f"공랭 쿨러인데 높이가 {height_mm}mm - 실제 CPU 쿨러로 보기엔 너무 낮아서 다른 부품용 방열판으로 추정, 제외함"
    brand_key = resolve_manufacturer_key(product["maker_name"])
    return dict(
        name=product["name"], manufacturer=product["maker_name"],
        cooling_type=cooling_type,
        height_mm=height_mm,
        radiator_size_mm=spec.get("radiator_size_mm"),
        supported_sockets=spec.get("supported_sockets", []),
        has_rgb=spec.get("has_rgb", False),
    ), None


def _ssd_defaults(product, spec, manufacturers):
    """저장장치는 브랜드 FK 없이 자유 텍스트만 쓴다(DB설계서 확정 — 시리즈 구분 제외 카테고리)."""
    capacity = parse_storage_capacity_gb(product["name"])
    if capacity is None:
        return None, "용량(capacity_gb) 파싱 실패 — NOT NULL 필드라 저장 불가"
    return dict(
        name=product["name"], manufacturer=product["brand_name"] or product["maker_name"],
        type="SSD", interface=spec.get("interface", ""), capacity_gb=capacity,
    ), None


def _hdd_defaults(product, spec, manufacturers):
    capacity = parse_storage_capacity_gb(product["name"])
    if capacity is None:
        return None, "용량(capacity_gb) 파싱 실패 — NOT NULL 필드라 저장 불가"
    return dict(
        name=product["name"], manufacturer=product["brand_name"] or product["maker_name"],
        type="HDD", interface=spec.get("interface", ""), capacity_gb=capacity,
    ), None


# 카테고리 -> (모델, 스펙 파서, defaults 빌더)
_CATEGORY_HANDLERS = {
    "cpu": (PartCPU, parse_cpu_spec_tokens, _cpu_defaults),
    "gpu": (PartGPU, parse_gpu_spec_tokens, _gpu_defaults),
    "ram": (PartRAM, parse_ram_spec_tokens, _ram_defaults),
    "motherboard": (PartMotherboard, parse_motherboard_spec_tokens, _motherboard_defaults),
    "psu": (PartPSU, parse_psu_spec_tokens, _psu_defaults),
    "case": (PartCase, parse_case_spec_tokens, _case_defaults),
    "cooler": (PartCooler, parse_cooler_spec_tokens, _cooler_defaults),
    "ssd": (PartStorage, parse_ssd_spec_tokens, _ssd_defaults),
    "hdd": (PartStorage, parse_hdd_spec_tokens, _hdd_defaults),
}


class Command(BaseCommand):
    help = "다나와 카테고리 목록에서 부품을 수집해 카탈로그를 새로 만든다(9개 카테고리 전부 지원)."

    def add_arguments(self, parser):
        parser.add_argument("--category", type=str, required=True, choices=_ALL_CATEGORIES)
        parser.add_argument("--pages", type=int, default=1, help="수집할 페이지 수(1페이지=최대 90개)")
        parser.add_argument("--limit", type=int, default=90, help="페이지당 상품 수(최대 90)")
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--sleep", type=float, default=1.0, help="페이지 요청 사이 대기 시간(초, 과도한 요청 방지)")

    def handle(self, *args, **options):
        category = options["category"]
        if category not in _CATEGORY_HANDLERS:
            raise CommandError(
                f"'{category}' 카테고리는 아직 스펙 파서가 없어 지원하지 않습니다. "
                f"현재 지원: {list(_CATEGORY_HANDLERS)}. "
                f"apps/builds/services/external.py에 parse_{category}_spec_tokens()를 먼저 추가하세요."
            )
        model, spec_parser, defaults_builder = _CATEGORY_HANDLERS[category]
        dry_run = options["dry_run"]

        manufacturers = {m.name_normalized: m for m in Manufacturer.objects.all()}

        created = updated = skipped = 0
        cooling_type_parse_failures = 0
        for page in range(1, options["pages"] + 1):
            payload = fetch_danawa_category_page(category, page=page, limit=options["limit"])
            if payload is None:
                self.stdout.write(self.style.WARNING(f"{page}페이지 조회 실패, 건너뜀"))
                continue

            products = parse_danawa_category_products(payload)
            if not products:
                self.stdout.write(self.style.WARNING(f"{page}페이지에서 상품을 찾지 못했습니다(마지막 페이지이거나 응답 구조 변경 가능성)"))
                break

            for product in products:
                # *** 확정(2026.07): SFR-005 카탈로그 정제 규칙(액세서리/중고·리퍼·파손/
                # 해외구매·전시상품 제외)이 지금까지 가격·스펙 개별 검색 경로(_fetch_danawa,
                # _danawa_detail_url)에만 있고 이 대량 수집 경로엔 전혀 없었다 — 그래서
                # "AMD 라이젠5-3세대 3600 (마티스) (해외구매)" 같은 상품이 그대로 카탈로그에
                # 들어가 있었다(실사용자가 대체매칭 결과로 발견). 여기도 동일한 제외 규칙을
                # 적용한다. ***
                if _ACCESSORY_KEYWORDS_RE.search(product["name"]):
                    skipped += 1
                    self.stdout.write(self.style.WARNING(f"  [건너뜀: 제외 키워드 포함] {product['name']}"))
                    continue

                spec = spec_parser(product["spec_tokens"])
                defaults, error = defaults_builder(product, spec, manufacturers)
                if defaults is None:
                    skipped += 1
                    # *** 신설(2026.07): 냉각방식(cooling_type) 파싱 실패가 유난히 많다는
                    # 실사용자 제보로 추가 — 이 사유일 때는 처음 몇 건만 토큰 전체를 보여줘서
                    # 실제 표기가 뭔지 바로 진단할 수 있게 한다(나머지는 개수만 세서 터미널이
                    # 안 넘치게 함). 다른 사유는 기존처럼 앞 3개 토큰만 보여준다. ***
                    if "냉각방식" in (error or "") and cooling_type_parse_failures < 5:
                        self.stdout.write(self.style.WARNING(
                            f"  [건너뜀: {error}] {product['name']} 전체토큰={product['spec_tokens']}"
                        ))
                        cooling_type_parse_failures += 1
                    elif "냉각방식" in (error or ""):
                        cooling_type_parse_failures += 1
                    else:
                        self.stdout.write(self.style.WARNING(
                            f"  [건너뜀: {error}] {product['name']} 토큰={product['spec_tokens'][:3]}"
                        ))
                    continue

                action = "생성" if not model.objects.filter(danawa_product_seq=product["danawa_product_seq"]).exists() else "갱신"
                self.stdout.write(
                    f"  [{action}] {product['name']} -> {defaults} price={product['price_krw']} "
                    f"{'(dry-run)' if dry_run else ''}"
                )
                if dry_run:
                    if action == "생성":
                        created += 1
                    else:
                        updated += 1
                    continue

                defaults.update(
                    price_krw=product["price_krw"],
                    price_source="danawa" if product["price_krw"] else "",
                    price_updated_at=timezone.now() if product["price_krw"] else None,
                    spec_source="danawa",
                )
                obj, was_created = model.objects.update_or_create(
                    danawa_product_seq=product["danawa_product_seq"], defaults=defaults,
                )
                if was_created:
                    created += 1
                else:
                    updated += 1

            time.sleep(options["sleep"])

        self.stdout.write(self.style.SUCCESS(
            f"\n{category.upper()}: 생성 {created} / 갱신 {updated} / 건너뜀(파싱 실패) {skipped}"
            + (f" (그중 냉각방식 파싱 실패 {cooling_type_parse_failures}건)" if cooling_type_parse_failures else "")
        ))
