"""
[신설] 다나와에서 모든 케이스를 수집하여 case_size 를 자동으로 분류한다.

다나와 API 응답의 spec_tokens 에 케이스 크기 (빅타워/미들타워/미니타워/풀타워) 가
포함되어 있으면 자동으로 매핑한다. 포함되어 있지 않으면 다나와 상세페이지를
조회해서 케이스 크기를 추출한다.

사용 예:
  python manage.py import_all_cases --pages 20 --dry-run
"""
import time

from django.core.management.base import BaseCommand

from apps.parts.models import Manufacturer, PartCase
from apps.builds.services.external import (
    fetch_danawa_category_page, parse_danawa_category_products,
    parse_case_spec_tokens, resolve_manufacturer_key,
    _ACCESSORY_KEYWORDS_RE, _fetch_danawa_spec,
)


def _case_defaults(product, spec, manufacturers):
    """케이스는 makerName 이 브랜드 그 자체다."""
    missing = [f for f in ("supported_form_factors", "max_gpu_length_mm", "max_cooler_height_mm", "max_psu_length_mm") if f not in spec]
    if missing:
        return None, f"{'/'.join(missing)} 파싱 실패"
    
    brand_key = resolve_manufacturer_key(product["maker_name"])
    return dict(
        name=product["name"], manufacturer=product["maker_name"],
        brand=manufacturers.get(brand_key),
        supported_form_factors=spec.get("supported_form_factors", []),
        max_gpu_length_mm=spec.get("max_gpu_length_mm"),
        max_cooler_height_mm=spec.get("max_cooler_height_mm"),
        max_psu_length_mm=spec.get("max_psu_length_mm"),
        placement_tags=spec.get("placement_tags", []),
        has_rgb_panel=spec.get("has_rgb_panel", False),
        case_size=spec.get("case_size"),
    ), None


class Command(BaseCommand):
    help = "다나와 카테고리 목록에서 모든 케이스를 수집하여 case_size 를 자동으로 분류한다."

    def add_arguments(self, parser):
        parser.add_argument("--pages", type=int, default=1, help="수집할 페이지 수")
        parser.add_argument("--limit", type=int, default=90, help="페이지당 상품 수")
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--sleep", type=float, default=1.0, help="페이지 요청 사이 대기 시간 (초)")

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        manufacturers = {m.name_normalized: m for m in Manufacturer.objects.all()}

        created = updated = skipped = 0
        need_detail_fetch = 0

        for page in range(1, options["pages"] + 1):
            payload = fetch_danawa_category_page("case", page=page, limit=options["limit"])
            if payload is None:
                self.stdout.write(self.style.WARNING(f"{page}페이지 조회 실패"))
                continue

            products = parse_danawa_category_products(payload)
            if not products:
                self.stdout.write(self.style.WARNING(f"{page}페이지에서 케이스를 찾지 못했습니다"))
                break

            for product in products:
                if _ACCESSORY_KEYWORDS_RE.search(product["name"]):
                    skipped += 1
                    continue

                spec = parse_case_spec_tokens(product["spec_tokens"])
                
                # 케이스 크기가 없으면 상세페이지에서 추출 시도
                if "case_size" not in spec or spec["case_size"] is None:
                    need_detail_fetch += 1
                    self.stdout.write(self.style.WARNING(
                        f"  [상세페이지 조회] {product['name']} - spec_tokens 에 케이스 크기 없음"
                    ))
                    
                    # 상세페이지에서 스펙 추출 시도
                    detail_spec = _fetch_danawa_spec(product["name"], "case")
                    if detail_spec and "case_size" in detail_spec:
                        spec["case_size"] = detail_spec["case_size"]
                        self.stdout.write(f"    -> 상세페이지에서 case_size={spec['case_size']} 추출")
                    else:
                        skipped += 1
                        self.stdout.write(self.style.WARNING(f"    -> 상세페이지에서도 케이스 크기 추출 실패"))
                        continue

                defaults, error = _case_defaults(product, spec, manufacturers)
                if defaults is None:
                    skipped += 1
                    self.stdout.write(self.style.WARNING(f"  [건너뜀: {error}] {product['name']}"))
                    continue

                existing = PartCase.objects.filter(danawa_product_seq=product["danawa_product_seq"]).first()
                action = "생성" if not existing else "갱신"

                self.stdout.write(
                    f"  [{action}] {product['name']} case_size={spec.get('case_size')} "
                    f"price={product['price_krw']} {'(dry-run)' if dry_run else ''}"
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
                    spec_source="danawa",
                )

                if existing:
                    existing.price_krw = defaults.get("price_krw")
                    existing.price_source = defaults.get("price_source")
                    existing.case_size = defaults.get("case_size")
                    existing.save()
                    updated += 1
                else:
                    PartCase.objects.create(danawa_product_seq=product["danawa_product_seq"], **defaults)
                    created += 1

            time.sleep(options["sleep"])

        self.stdout.write(self.style.SUCCESS(
            f"\n케이스 수집 완료: 생성 {created} / 갱신 {updated} / 건너뜀 {skipped} "
            f"(상세페이지 조회 {need_detail_fetch}건) (dry-run: {dry_run})"
        ))