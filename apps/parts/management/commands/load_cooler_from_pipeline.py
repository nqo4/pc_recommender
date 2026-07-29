"""
[신설, 2026.07 실사용자 요청] 다나와 스크래핑(import_parts_from_danawa --category cooler)을
완전히 대체한다.

사용법:
    python manage.py load_cooler_from_pipeline --sql-file /path/to/full_export.sql [--dry-run]
"""
import re

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.parts.models import PartCooler
from apps.parts.services.pipeline_loader import load_products_and_latest_prices, load_spec_summary

_USED_KEYWORDS = ("중고", "리퍼", "as문의", "박스훼손")
# *** 확정(2026.07): 다나와 "쿨러" 카테고리엔 케이스팬/써멀그리스/M.2 방열판 같은
# CPU 쿨러가 아닌 액세서리가 섞여 있다(이 프로젝트 자체 스크래퍼에서도 같은
# 문제를 겪었다) — "CPU 쿨러" 라벨이 없는 상품은 제외한다. ***
_NOT_CPU_COOLER_KEYWORDS = ("시스템 쿨러", "케이스팬", "써멀컴파운드", "써멀패드", "M.2", "그리스")

_HEIGHT_RE = re.compile(r"([\d.]+)\s?mm")
_RADIATOR_SIZE_RE = re.compile(r"\b(240|280|360|420|120|140)\b")
_SOCKET_SPLIT_RE = re.compile(r"[,\s]+")


class Command(BaseCommand):
    help = "새 파이프라인(OpenDB+다나와크롤러) 데이터로 PartCooler 카탈로그를 통째로 새로 구성한다."

    def add_arguments(self, parser):
        parser.add_argument("--sql-file", required=True, help="full_export.sql 경로")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        try:
            with open(options["sql_file"], encoding="utf-8") as f:
                sql = f.read()
        except FileNotFoundError:
            raise CommandError(f"파일을 찾을 수 없습니다: {options['sql_file']}")

        products = load_products_and_latest_prices(sql, "cooler")
        specs = load_spec_summary(sql, "cooler")
        self.stdout.write(f"상품 {len(products)}건 / 상세스펙 {len(specs)}건 로드됨")

        created, updated = 0, 0
        skipped_used, skipped_accessory, skipped_no_price, skipped_incomplete = 0, 0, 0, 0

        with transaction.atomic():
            for pid, product in products.items():
                name = product["name"]
                if any(kw in name for kw in _USED_KEYWORDS):
                    skipped_used += 1
                    continue

                spec = specs.get(pid, {"labeled": {}, "unlabeled": []})
                labeled = spec["labeled"]
                unlabeled_text = " ".join(spec["unlabeled"])
                full_text = name + " " + unlabeled_text

                if "CPU 쿨러" not in unlabeled_text or any(kw in full_text for kw in _NOT_CPU_COOLER_KEYWORDS):
                    skipped_accessory += 1
                    continue
                if product["price_krw"] is None:
                    skipped_no_price += 1
                    continue

                cooling_type = "수랭" if "수랭" in unlabeled_text else ("공랭" if "공랭" in unlabeled_text else "")
                height_mm = None
                radiator_size_mm = None
                if cooling_type == "공랭":
                    height_m = _HEIGHT_RE.search(labeled.get("높이", ""))
                    height_mm = round(float(height_m.group(1))) if height_m else None
                elif cooling_type == "수랭":
                    # 라디에이터 규격(240/280/360 등)은 실측 mm보다 제품명에 박힌
                    # "정식 규격" 표기가 케이스의 supported_radiator_sizes_mm과
                    # 맞아떨어진다(실측값은 팬 슈라우드 포함이라 살짝 더 큼).
                    radiator_m = _RADIATOR_SIZE_RE.search(name)
                    radiator_size_mm = int(radiator_m.group(1)) if radiator_m else None

                if cooling_type == "공랭" and not height_mm:
                    skipped_incomplete += 1
                    continue
                if cooling_type == "수랭" and not radiator_size_mm:
                    skipped_incomplete += 1
                    continue
                if not cooling_type:
                    skipped_incomplete += 1
                    continue

                sockets = []
                intel = labeled.get("인텔 소켓", "")
                amd = labeled.get("AMD 소켓", "")
                for raw in (intel, amd):
                    sockets.extend(s for s in _SOCKET_SPLIT_RE.split(raw) if s)
                has_rgb = "RGB" in unlabeled_text or "LED 라이트" in unlabeled_text

                defaults = dict(
                    name=name, manufacturer=product["manufacturer"], cooling_type=cooling_type,
                    height_mm=height_mm, radiator_size_mm=radiator_size_mm,
                    supported_sockets=sockets, has_rgb=has_rgb,
                    price_krw=product["price_krw"], price_source="danawa_crawler_pipeline",
                )
                if options["dry_run"]:
                    if created < 5:
                        self.stdout.write(f"  [미리보기] {name} -> {defaults}")
                    created += 1
                    continue

                _, was_created = PartCooler.objects.update_or_create(
                    danawa_product_seq=pid, defaults=defaults,
                )
                created += 1 if was_created else 0
                updated += 0 if was_created else 1

        self.stdout.write(self.style.SUCCESS(
            f"\n완료: 생성/대상 {created} / 갱신 {updated} / 중고제외 {skipped_used} / "
            f"CPU쿨러아님제외 {skipped_accessory} / 가격없음제외 {skipped_no_price} / "
            f"필수데이터부족제외 {skipped_incomplete}"
        ))
        if options["dry_run"]:
            self.stdout.write(self.style.WARNING("--dry-run 모드라 실제로 저장되지 않았습니다."))
