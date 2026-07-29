"""
[신설, 2026.07 실사용자 요청] 스펙은 그대로 두고 가격만 최신 export 파일 기준으로
갱신한다. 전체 load_*_from_pipeline 커맨드를 다시 돌리는 것보다 훨씬 빠르다
(OpenDB 매칭·상세스펙 파싱을 다 건너뛰고 상품+가격 테이블만 읽는다).

*** 확정: 이 새 파이프라인은 다나와에 실시간으로 붙어있지 않다 — 사용자가 다른
PC에서 크롤러/스크래퍼를 주기적으로 다시 돌리고 이 프로젝트로 export 파일을
새로 가져와야 가격이 갱신된다(자동 실시간 갱신 아님, 명시적으로 다시 실행
필요). ***

사용법:
    python manage.py refresh_prices_from_pipeline --sql-file /path/to/새로운_export.sql [--dry-run]
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.parts.models import (
    PartCPU, PartGPU, PartRAM, PartMotherboard, PartStorage, PartPSU, PartCooler, PartCase,
)
from apps.parts.services.pipeline_loader import load_products_and_latest_prices

_CATEGORY_MODEL_MAP = {
    "cpu": PartCPU, "vga": PartGPU, "ram": PartRAM, "mboard": PartMotherboard,
    "ssd": PartStorage, "hdd": PartStorage, "power": PartPSU, "cooler": PartCooler, "case": PartCase,
}


class Command(BaseCommand):
    help = "스펙은 그대로 두고 8개 카테고리 가격만 새 export 파일 기준으로 갱신한다(빠름)."

    def add_arguments(self, parser):
        parser.add_argument("--sql-file", required=True, help="새로 export한 SQL 파일 경로")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        try:
            with open(options["sql_file"], encoding="utf-8") as f:
                sql = f.read()
        except FileNotFoundError:
            raise CommandError(f"파일을 찾을 수 없습니다: {options['sql_file']}")

        now = timezone.now()
        total_updated, total_unmatched, total_unchanged = 0, 0, 0

        with transaction.atomic():
            for category, model in _CATEGORY_MODEL_MAP.items():
                products = load_products_and_latest_prices(sql, category)
                self.stdout.write(f"[{category}] 가격 데이터 {len(products)}건 로드됨")

                # 카탈로그에 이미 있는(danawa_product_seq로 식별되는) 것만 갱신 대상.
                existing = {
                    p.danawa_product_seq: p
                    for p in model.objects.filter(danawa_product_seq__in=list(products.keys()))
                }
                to_update = []
                for pid, product in products.items():
                    part = existing.get(pid)
                    if not part or product["price_krw"] is None:
                        if not part:
                            total_unmatched += 1
                        continue
                    if part.price_krw == product["price_krw"]:
                        total_unchanged += 1
                        continue
                    part.price_krw = product["price_krw"]
                    part.price_source = "danawa_crawler_pipeline"
                    part.price_updated_at = now
                    to_update.append(part)

                if options["dry_run"]:
                    for part in to_update[:3]:
                        self.stdout.write(f"  [미리보기:{category}] {part.name} -> {part.price_krw:,}원")
                else:
                    model.objects.bulk_update(to_update, ["price_krw", "price_source", "price_updated_at"])
                total_updated += len(to_update)

        self.stdout.write(self.style.SUCCESS(
            f"\n완료: 가격 갱신 {total_updated} / 변동없음 {total_unchanged} / "
            f"카탈로그에 없어서 건너뜀 {total_unmatched}"
        ))
        if options["dry_run"]:
            self.stdout.write(self.style.WARNING("--dry-run 모드라 실제로 저장되지 않았습니다."))
