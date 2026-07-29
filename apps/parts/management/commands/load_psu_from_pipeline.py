"""
[신설, 2026.07 실사용자 요청] 다나와 스크래핑(import_parts_from_danawa --category power)을
완전히 대체한다.

사용법:
    python manage.py load_psu_from_pipeline --sql-file /path/to/full_export.sql [--dry-run]
"""
import re

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.parts.models import PartPSU
from apps.parts.services.pipeline_loader import load_products_and_latest_prices, load_spec_summary

_USED_KEYWORDS = ("중고", "리퍼", "as문의", "박스훼손")

_WATTAGE_RE = re.compile(r"(\d+)\s?W")
_DEPTH_RE = re.compile(r"([\d.]+)\s?mm")
_SFX_RE = re.compile(r"\bSFX\b", re.IGNORECASE)


class Command(BaseCommand):
    help = "새 파이프라인(OpenDB+다나와크롤러) 데이터로 PartPSU 카탈로그를 통째로 새로 구성한다."

    def add_arguments(self, parser):
        parser.add_argument("--sql-file", required=True, help="full_export.sql 경로")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        try:
            with open(options["sql_file"], encoding="utf-8") as f:
                sql = f.read()
        except FileNotFoundError:
            raise CommandError(f"파일을 찾을 수 없습니다: {options['sql_file']}")

        products = load_products_and_latest_prices(sql, "power")
        specs = load_spec_summary(sql, "power")
        self.stdout.write(f"상품 {len(products)}건 / 상세스펙 {len(specs)}건 로드됨")

        created, updated, skipped_used, skipped_no_price, skipped_incomplete = 0, 0, 0, 0, 0

        with transaction.atomic():
            for pid, product in products.items():
                name = product["name"]
                if any(kw in name for kw in _USED_KEYWORDS):
                    skipped_used += 1
                    continue
                if product["price_krw"] is None:
                    skipped_no_price += 1
                    continue

                spec = specs.get(pid, {"labeled": {}, "unlabeled": []})
                labeled = spec["labeled"]
                unlabeled_text = " ".join(spec["unlabeled"])

                wattage_m = _WATTAGE_RE.search(unlabeled_text)
                wattage_w = int(wattage_m.group(1)) if wattage_m else None
                # *** 확정: PSU 길이(트랙A 조건8, 케이스와의 물리적 호환성)는 다나와
                # 상세스펙의 "깊이"가 실제 PSU 본체 길이다("가로/세로"는 단면 규격이라
                # 항상 같은 값 — 케이스에 꽂을 때 튀어나오는 방향은 "깊이"). ***
                length_m = _DEPTH_RE.search(labeled.get("깊이", ""))
                length_mm = round(float(length_m.group(1))) if length_m else None
                form_factor = "SFX" if _SFX_RE.search(name) or _SFX_RE.search(unlabeled_text) else "ATX"

                if not wattage_w or not length_mm:
                    skipped_incomplete += 1
                    continue

                defaults = dict(
                    name=name, manufacturer=product["manufacturer"], wattage_w=wattage_w,
                    length_mm=length_mm, form_factor=form_factor,
                    price_krw=product["price_krw"], price_source="danawa_crawler_pipeline",
                )
                if options["dry_run"]:
                    if created < 5:
                        self.stdout.write(f"  [미리보기] {name} -> {defaults}")
                    created += 1
                    continue

                _, was_created = PartPSU.objects.update_or_create(
                    danawa_product_seq=pid, defaults=defaults,
                )
                created += 1 if was_created else 0
                updated += 0 if was_created else 1

        self.stdout.write(self.style.SUCCESS(
            f"\n완료: 생성/대상 {created} / 갱신 {updated} / 중고제외 {skipped_used} / "
            f"가격없음제외 {skipped_no_price} / 필수데이터부족제외 {skipped_incomplete}"
        ))
        if options["dry_run"]:
            self.stdout.write(self.style.WARNING("--dry-run 모드라 실제로 저장되지 않았습니다."))
