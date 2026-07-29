"""
[신설, 2026.07 실사용자 요청] 다나와 스크래핑(import_parts_from_danawa --category mboard)을
완전히 대체한다. CPU/GPU/RAM과 같은 패턴.

사용법:
    python manage.py load_motherboard_from_pipeline --sql-file /path/to/full_export.sql [--dry-run]
"""
import re

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.parts.models import PartMotherboard
from apps.parts.services.brand_series_helper import get_or_create_manufacturer, get_or_create_series
from apps.parts.services.pipeline_loader import (
    load_products_and_latest_prices, load_match, load_opendb, load_spec_summary,
)

_USED_KEYWORDS = ("중고", "리퍼", "as문의")
_SERVER_KEYWORDS = ("서버용", "워크스테이션")

_SOCKET_RE = re.compile(r"소켓\s?([A-Za-z0-9\-\+]+)")
_FORM_FACTOR_RE = re.compile(r"\b(M-ATX|Micro-ATX|MicroATX|ATX|ITX|Mini-ITX)\b", re.IGNORECASE)
_DDR_RE = re.compile(r"DDR([45])")

_FORM_FACTOR_MAP = {
    "atx": "ATX", "m-atx": "M-ATX", "micro-atx": "M-ATX", "microatx": "M-ATX",
    "itx": "ITX", "mini-itx": "ITX",
}


def _normalize_pipeline_socket(raw_socket: str) -> str:
    if not raw_socket:
        return ""
    raw_socket = raw_socket.strip()
    # *** 확정(2026.07, 실사용자 데이터에서 발견): OpenDB는 8/9세대 인텔 소켓을
    # "1151v2"처럼 순수 숫자가 아니라 버전 접미사가 붙은 형태로 준다 — isdigit()
    # 만으로는 못 잡아서 "LGA " 접두어가 안 붙는 버그가 있었다. 숫자로 시작하면
    # (AM4/AM5/TR4처럼 이미 문자로 시작하는 AMD 소켓은 그대로 두고) LGA로 본다. ***
    if raw_socket[0].isdigit():
        return f"LGA {raw_socket}"
    return raw_socket


class Command(BaseCommand):
    help = "새 파이프라인 데이터로 PartMotherboard 카탈로그를 통째로 새로 구성한다."

    def add_arguments(self, parser):
        parser.add_argument("--sql-file", required=True)
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        try:
            with open(options["sql_file"], encoding="utf-8") as f:
                sql = f.read()
        except FileNotFoundError:
            raise CommandError(f"파일을 찾을 수 없습니다: {options['sql_file']}")

        products = load_products_and_latest_prices(sql, "mboard")
        matches = load_match(sql, "mboard")
        opendb = load_opendb(sql, "opendb_mboard")
        specs = load_spec_summary(sql, "mboard")
        self.stdout.write(
            f"상품 {len(products)}건 / 매칭 {len(matches)}건 / OpenDB 스펙 {len(opendb)}건 "
            f"/ 상세스펙 {len(specs)}건 로드됨"
        )

        created, updated, skipped_used, skipped_server, skipped_no_price, skipped_incomplete = 0, 0, 0, 0, 0, 0

        with transaction.atomic():
            for pid, product in products.items():
                name = product["name"]
                if any(kw in name for kw in _USED_KEYWORDS):
                    skipped_used += 1
                    continue
                if any(kw in name for kw in _SERVER_KEYWORDS):
                    skipped_server += 1
                    continue
                if product["price_krw"] is None:
                    skipped_no_price += 1
                    continue

                spec = specs.get(pid, {"labeled": {}, "unlabeled": []})
                unlabeled_text = " ".join(spec["unlabeled"])

                socket_m = _SOCKET_RE.search(unlabeled_text)
                socket = _normalize_pipeline_socket(socket_m.group(1)) if socket_m else ""
                ff_m = _FORM_FACTOR_RE.search(unlabeled_text)
                form_factor = _FORM_FACTOR_MAP.get(ff_m.group(1).lower(), "") if ff_m else ""
                ddr_m = _DDR_RE.search(unlabeled_text)
                ram_type = f"DDR{ddr_m.group(1)}" if ddr_m else ""

                match = matches.get(pid)
                opendb_row = opendb.get(match["opendb_id"]) if match else None
                if opendb_row:
                    socket = socket or _normalize_pipeline_socket(opendb_row.get("socket") or "")
                    ram_type = ram_type or (opendb_row.get("ram_type") or "")
                    if not form_factor:
                        raw_ff = (opendb_row.get("form_factor") or "").upper().replace("MICRO-ATX", "M-ATX")
                        form_factor = raw_ff if raw_ff in ("ATX", "M-ATX", "ITX") else ""

                if not socket or ram_type not in ("DDR4", "DDR5") or form_factor not in ("ATX", "M-ATX", "ITX"):
                    skipped_incomplete += 1
                    continue

                brand = get_or_create_manufacturer(product["manufacturer"])
                series = None
                if opendb_row and opendb_row.get("series") and brand:
                    series = get_or_create_series(brand, "motherboard", opendb_row["series"])

                defaults = dict(
                    name=name, brand=brand, series=series, socket=socket, ram_type=ram_type, form_factor=form_factor,
                    price_krw=product["price_krw"], price_source="danawa_crawler_pipeline",
                )
                if options["dry_run"]:
                    if created < 5:
                        self.stdout.write(f"  [미리보기] {name} -> {defaults}")
                    created += 1
                    continue

                _, was_created = PartMotherboard.objects.update_or_create(
                    danawa_product_seq=pid, defaults=defaults,
                )
                created += 1 if was_created else 0
                updated += 0 if was_created else 1

        self.stdout.write(self.style.SUCCESS(
            f"\n완료: 생성/대상 {created} / 갱신 {updated} / 중고제외 {skipped_used} / "
            f"서버용제외 {skipped_server} / 가격없음제외 {skipped_no_price} / 필수데이터부족제외 {skipped_incomplete}"
        ))
        if options["dry_run"]:
            self.stdout.write(self.style.WARNING("--dry-run 모드라 실제로 저장되지 않았습니다."))
