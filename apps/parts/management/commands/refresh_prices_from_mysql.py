"""
[신설, 2026.07 실사용자 요청] refresh_prices_from_pipeline(SQL 파일 필요)의 상위
버전 — export 파일을 만드는 단계 없이, 로컬 MySQL(다나와 크롤러/스크래퍼가 쓰는
그 DB)에 Django가 직접 접속해서 최신 가격만 바로 가져온다.

*** 확정: spec_scraper.py/match_vga.py가 쓰는 것과 같은 mysql.connector 라이브러리,
같은 환경변수 이름(DANAWA_DB_HOST/PORT/USER/PASSWORD/NAME)을 그대로 쓴다 — 이미
그 스크립트들을 돌리려고 설정해둔 환경변수가 있다면 그대로 재사용된다. ***

사용법:
    python manage.py refresh_prices_from_mysql [--dry-run]

    필요하면 환경변수로 접속 정보를 지정한다(기본값은 spec_scraper.py와 동일):
    DANAWA_DB_HOST (기본 localhost), DANAWA_DB_PORT (기본 3306),
    DANAWA_DB_USER (기본 root), DANAWA_DB_PASSWORD, DANAWA_DB_NAME (기본 danawa)
"""
import os

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.parts.models import (
    PartCPU, PartGPU, PartRAM, PartMotherboard, PartStorage, PartPSU, PartCooler, PartCase,
)

_CATEGORY_MODEL_MAP = {
    "cpu": PartCPU, "vga": PartGPU, "ram": PartRAM, "mboard": PartMotherboard,
    "ssd": PartStorage, "hdd": PartStorage, "power": PartPSU, "cooler": PartCooler, "case": PartCase,
}

# 카테고리별 최신 가격을 한 번에 뽑는 쿼리 — product_id별로 가장 최근 crawl_date
# 하나만 선택한다(같은 상품이 크롤할 때마다 이력이 계속 쌓이는 구조이므로).
_LATEST_PRICE_QUERY = """
    SELECT p1.product_id, p1.price
    FROM {category}_prices p1
    INNER JOIN (
        SELECT product_id, MAX(crawl_date) AS max_date
        FROM {category}_prices
        GROUP BY product_id
    ) p2 ON p1.product_id = p2.product_id AND p1.crawl_date = p2.max_date
"""


def _get_connection():
    try:
        import mysql.connector
    except ImportError as exc:
        raise CommandError(
            "mysql-connector-python 패키지가 없습니다. "
            "pip install mysql-connector-python --break-system-packages 로 설치해주세요."
        ) from exc

    config = {
        "host": os.environ.get("DANAWA_DB_HOST", "localhost"),
        "port": int(os.environ.get("DANAWA_DB_PORT", "3306")),
        "user": os.environ.get("DANAWA_DB_USER", "root"),
        "password": os.environ.get("DANAWA_DB_PASSWORD", ""),
        "database": os.environ.get("DANAWA_DB_NAME", "danawa"),
        "charset": "utf8mb4",
    }
    try:
        return mysql.connector.connect(**config)
    except mysql.connector.Error as exc:
        raise CommandError(
            f"MySQL 접속 실패({config['host']}:{config['port']}): {exc}\n"
            "환경변수(DANAWA_DB_HOST/PORT/USER/PASSWORD/NAME)로 접속 정보를 확인해주세요 "
            "— spec_scraper.py를 돌릴 때 썼던 것과 같은 값이면 됩니다."
        ) from exc


class Command(BaseCommand):
    help = "로컬 MySQL(다나와 크롤러 DB)에 직접 접속해서 8개 카테고리 가격만 바로 갱신한다(export 파일 불필요)."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        conn = _get_connection()
        self.stdout.write(self.style.SUCCESS("MySQL 접속 성공"))
        cursor = conn.cursor()

        now = timezone.now()
        total_updated, total_unmatched, total_unchanged = 0, 0, 0

        try:
            with transaction.atomic():
                for category, model in _CATEGORY_MODEL_MAP.items():
                    try:
                        cursor.execute(_LATEST_PRICE_QUERY.format(category=category))
                        rows = cursor.fetchall()
                    except Exception as exc:  # noqa: BLE001 — 테이블이 없는 등 카테고리별 개별 실패는 건너뛴다
                        self.stdout.write(self.style.WARNING(f"[{category}] 조회 실패, 건너뜀: {exc}"))
                        continue

                    latest_prices = {int(pid): int(price) for pid, price in rows if price is not None}
                    self.stdout.write(f"[{category}] 가격 데이터 {len(latest_prices)}건 조회됨")

                    existing = {
                        p.danawa_product_seq: p
                        for p in model.objects.filter(danawa_product_seq__in=list(latest_prices.keys()))
                    }
                    to_update = []
                    for pid, price in latest_prices.items():
                        part = existing.get(pid)
                        if not part:
                            total_unmatched += 1
                            continue
                        if part.price_krw == price:
                            total_unchanged += 1
                            continue
                        part.price_krw = price
                        part.price_source = "danawa_crawler_pipeline"
                        part.price_updated_at = now
                        to_update.append(part)

                    if options["dry_run"]:
                        for part in to_update[:3]:
                            self.stdout.write(f"  [미리보기:{category}] {part.name} -> {part.price_krw:,}원")
                    else:
                        model.objects.bulk_update(to_update, ["price_krw", "price_source", "price_updated_at"])
                    total_updated += len(to_update)
        finally:
            cursor.close()
            conn.close()

        self.stdout.write(self.style.SUCCESS(
            f"\n완료: 가격 갱신 {total_updated} / 변동없음 {total_unchanged} / "
            f"카탈로그에 없어서 건너뜀 {total_unmatched}"
        ))
        if options["dry_run"]:
            self.stdout.write(self.style.WARNING("--dry-run 모드라 실제로 저장되지 않았습니다."))
