"""
가격 조회에 실패한(price_krw가 비어있고 실패 이력이 있는) 부품 목록을 카테고리별로 출력한다.
sync_part_prices 실행 후 결과를 다시 확인할 때 쓴다 (재조회 없이 DB만 조회).

사용 예:
  python manage.py list_price_failures
  python manage.py list_price_failures --category psu
"""
from django.core.management.base import BaseCommand

from apps.parts.models import (
    PartCPU, PartGPU, PartMotherboard, PartRAM, PartStorage, PartPSU, PartCooler, PartCase,
)

_CATEGORY_MODELS = {
    "cpu": PartCPU, "gpu": PartGPU, "motherboard": PartMotherboard, "ram": PartRAM,
    "storage": PartStorage, "psu": PartPSU, "cooler": PartCooler, "case": PartCase,
}


class Command(BaseCommand):
    help = "가격 조회 실패 부품 목록을 카테고리별로 출력한다."

    def add_arguments(self, parser):
        parser.add_argument("--category", type=str, choices=_CATEGORY_MODELS.keys())

    def handle(self, *args, **options):
        categories = [options["category"]] if options["category"] else list(_CATEGORY_MODELS.keys())
        grand_total = 0

        for category in categories:
            model = _CATEGORY_MODELS[category]
            failed = model.objects.filter(price_krw__isnull=True).order_by("-price_fetch_failed_count")
            if not failed.exists():
                continue
            self.stdout.write(f"\n=== {category.upper()} ({failed.count()}건) ===")
            for p in failed:
                self.stdout.write(f"  [{p.price_fetch_failed_count}회 실패] {p.name}")
            grand_total += failed.count()

        self.stdout.write(self.style.WARNING(f"\n총 실패 {grand_total}건"))
