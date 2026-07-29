"""
[신설, 2026.07 실사용자 요청] 다나와 스크래핑(import_parts_from_danawa --category case)을
완전히 대체한다.

사용법:
    python manage.py load_case_from_pipeline --sql-file /path/to/full_export.sql [--dry-run]
"""
import re

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.parts.models import PartCase
from apps.parts.services.pipeline_loader import load_products_and_latest_prices, load_spec_summary

# *** 확정(2026.07, 실사용자 환경에서 발견): case_size 필드가 마이그레이션 이름
# (0017_partcase_case_size)에는 있는데 실제 모델에서는 인식이 안 되는(모델과
# 마이그레이션이 어긋난) 환경이 있었다 — 필드가 실제로 있는지 확인하고 없으면
# defaults에서 아예 빼서 FieldError 없이 넘어가도록 방어한다. ***
_PARTCASE_HAS_CASE_SIZE = "case_size" in {f.name for f in PartCase._meta.get_fields()}

_USED_KEYWORDS = ("중고", "리퍼", "as문의", "박스훼손")

_MM_RE = re.compile(r"([\d.]+)\s?mm")
_RADIATOR_SIZE_RE = re.compile(r"\b(120|140|240|280|360|420)\b")

_FORM_FACTOR_MAP = {"E-ATX": "ATX", "ATX": "ATX", "M-ATX": "M-ATX", "MICRO-ATX": "M-ATX", "ITX": "ITX", "M-ITX": "ITX"}
_SIZE_KEYWORDS = ("풀타워", "빅타워", "미들타워", "미니타워", "슬림형", "랙마운트")


class Command(BaseCommand):
    help = "새 파이프라인(OpenDB+다나와크롤러) 데이터로 PartCase 카탈로그를 통째로 새로 구성한다."

    def add_arguments(self, parser):
        parser.add_argument("--sql-file", required=True, help="full_export.sql 경로")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        try:
            with open(options["sql_file"], encoding="utf-8") as f:
                sql = f.read()
        except FileNotFoundError:
            raise CommandError(f"파일을 찾을 수 없습니다: {options['sql_file']}")

        products = load_products_and_latest_prices(sql, "case")
        specs = load_spec_summary(sql, "case")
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

                raw_ff = labeled.get("지원보드규격", "")
                form_factors = sorted({
                    _FORM_FACTOR_MAP[part.strip().upper()]
                    for part in raw_ff.split(",") if part.strip().upper() in _FORM_FACTOR_MAP
                })

                gpu_len_m = _MM_RE.search(labeled.get("VGA 길이", ""))
                max_gpu_length_mm = round(float(gpu_len_m.group(1))) if gpu_len_m else None
                cooler_h_m = _MM_RE.search(labeled.get("CPU쿨러 높이", ""))
                max_cooler_height_mm = round(float(cooler_h_m.group(1))) if cooler_h_m else None
                psu_len_m = _MM_RE.search(labeled.get("파워 장착 길이", ""))
                max_psu_length_mm = round(float(psu_len_m.group(1))) if psu_len_m else None

                if not form_factors or not max_gpu_length_mm or not max_cooler_height_mm or not max_psu_length_mm:
                    # 트랙A 조건5/6/7/8에 전부 필수 — 하나라도 없으면 호환성 판단이
                    # 불가능한 상품이라 카탈로그에서 뺀다.
                    skipped_incomplete += 1
                    continue

                radiator_sizes = sorted({int(m) for m in _RADIATOR_SIZE_RE.findall(unlabeled_text) if int(m) >= 240})
                has_rgb_panel = "RGB" in unlabeled_text or "강화유리" in unlabeled_text and "LED" in unlabeled_text
                case_size = next((kw for kw in _SIZE_KEYWORDS if kw in unlabeled_text), "")

                defaults = dict(
                    name=name, manufacturer=product["manufacturer"],
                    supported_form_factors=form_factors, max_gpu_length_mm=max_gpu_length_mm,
                    max_cooler_height_mm=max_cooler_height_mm, max_psu_length_mm=max_psu_length_mm,
                    supported_radiator_sizes_mm=radiator_sizes, has_rgb_panel=has_rgb_panel,
                    price_krw=product["price_krw"], price_source="danawa_crawler_pipeline",
                )
                if _PARTCASE_HAS_CASE_SIZE:
                    defaults["case_size"] = case_size
                if options["dry_run"]:
                    if created < 5:
                        self.stdout.write(f"  [미리보기] {name} -> {defaults}")
                    created += 1
                    continue

                _, was_created = PartCase.objects.update_or_create(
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
