"""
[신설, 2026.07 실사용자 요청] 다나와 스크래핑(import_parts_from_danawa --category ram)을
완전히 대체한다.

*** 확정: RAM은 용량이 상품명에도 danawa_spec_summary에도 없고, 가격 옵션명
(예: "32GB(16Gx2)")에만 있다 — pipeline_loader가 보존해둔 option_name에서
정규식으로 뽑는다. DDR2/DDR3는 이 프로젝트가 지원하는 소켓(DDR4/DDR5 메인보드만
카탈로그에 있음)과 애초에 안 맞아서 제외한다. ***

사용법:
    python manage.py load_ram_from_pipeline --sql-file /path/to/full_export.sql [--dry-run]
"""
import re

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.parts.models import PartRAM
from apps.parts.services.pipeline_loader import load_products_and_latest_prices, load_spec_summary
from apps.parts.services.brand_series_helper import get_or_create_manufacturer

_USED_KEYWORDS = ("중고", "리퍼", "as문의", "박스훼손", "병행수입")
_LAPTOP_KEYWORDS = ("노트북", "SO-DIMM", "소디밈")

_DDR_RE = re.compile(r"DDR([45])")
_SPEED_RE = re.compile(r"(\d+)\s?MHz")
_HEIGHT_RE = re.compile(r"([\d.]+)\s?mm")
_CAPACITY_RE = re.compile(r"(\d+)\s?GB")  # option_name에서 총 용량("32GB(16Gx2)"의 앞부분)


class Command(BaseCommand):
    help = "새 파이프라인(OpenDB+다나와크롤러) 데이터로 PartRAM 카탈로그를 통째로 새로 구성한다."

    def add_arguments(self, parser):
        parser.add_argument("--sql-file", required=True, help="full_export.sql 경로")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        try:
            with open(options["sql_file"], encoding="utf-8") as f:
                sql = f.read()
        except FileNotFoundError:
            raise CommandError(f"파일을 찾을 수 없습니다: {options['sql_file']}")

        products = load_products_and_latest_prices(sql, "ram")
        specs = load_spec_summary(sql, "ram")
        self.stdout.write(f"상품 {len(products)}건 / 상세스펙 {len(specs)}건 로드됨")

        created, updated = 0, 0
        skipped_used, skipped_laptop, skipped_old_ddr, skipped_no_price, skipped_incomplete = 0, 0, 0, 0, 0

        with transaction.atomic():
            for pid, product in products.items():
                name = product["name"]
                if any(kw in name for kw in _USED_KEYWORDS):
                    skipped_used += 1
                    continue
                if any(kw in name for kw in _LAPTOP_KEYWORDS):
                    skipped_laptop += 1
                    continue
                if product["price_krw"] is None:
                    skipped_no_price += 1
                    continue

                spec = specs.get(pid, {"labeled": {}, "unlabeled": []})
                labeled = spec["labeled"]
                unlabeled_text = " ".join(spec["unlabeled"])

                ddr_m = _DDR_RE.search(name) or _DDR_RE.search(unlabeled_text)
                if not ddr_m:
                    skipped_old_ddr += 1
                    continue
                ddr_type = f"DDR{ddr_m.group(1)}"
                if ddr_type not in ("DDR4", "DDR5"):
                    skipped_old_ddr += 1
                    continue

                speed_m = _SPEED_RE.search(unlabeled_text)
                speed_mhz = int(speed_m.group(1)) if speed_m else None
                height_m = _HEIGHT_RE.search(labeled.get("높이", ""))
                heatsink_height_mm = round(float(height_m.group(1))) if height_m else None
                capacity_m = _CAPACITY_RE.search(product["option_name"])
                capacity_gb = int(capacity_m.group(1)) if capacity_m else None

                if not capacity_gb:
                    skipped_incomplete += 1
                    continue

                defaults = dict(
                    name=name, brand=get_or_create_manufacturer(product["manufacturer"]),
                    ddr_type=ddr_type, capacity_gb=capacity_gb,
                    speed_mhz=speed_mhz, heatsink_height_mm=heatsink_height_mm,
                    price_krw=product["price_krw"], price_source="danawa_crawler_pipeline",
                )
                if options["dry_run"]:
                    if created < 5:
                        self.stdout.write(f"  [미리보기] {name} ({product['option_name']}) -> {defaults}")
                    created += 1
                    continue

                _, was_created = PartRAM.objects.update_or_create(
                    danawa_product_seq=pid, defaults=defaults,
                )
                created += 1 if was_created else 0
                updated += 0 if was_created else 1

        self.stdout.write(self.style.SUCCESS(
            f"\n완료: 생성/대상 {created} / 갱신 {updated} / 중고제외 {skipped_used} / "
            f"노트북용제외 {skipped_laptop} / 구형DDR제외 {skipped_old_ddr} / "
            f"가격없음제외 {skipped_no_price} / 용량정보없음제외 {skipped_incomplete}"
        ))
        if options["dry_run"]:
            self.stdout.write(self.style.WARNING("--dry-run 모드라 실제로 저장되지 않았습니다."))
