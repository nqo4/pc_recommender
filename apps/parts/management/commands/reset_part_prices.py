"""
전체(또는 지정 카테고리) 부품의 가격 관련 필드를 전부 초기화(NULL)한다.

원본 데이터 가져오기(import) 시 이미 채워져 있던 placeholder/구 가격 때문에
sync_part_prices가 "이미 있음"으로 착각해 건너뛰는 문제를 해결할 때 사용한다.
초기화 후 sync_part_prices를 다시 돌리면, 이번엔 실패한 항목이 진짜로 NULL로
남는다(예전 값이 남아있지 않는다).

사용 예:
  python manage.py reset_part_prices --yes
  python manage.py reset_part_prices --category cpu --yes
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
    help = "전체(또는 지정 카테고리) 부품의 price_krw/price_source/price_updated_at/실패횟수를 전부 초기화한다."

    def add_arguments(self, parser):
        parser.add_argument("--category", type=str, choices=_CATEGORY_MODELS.keys(), help="특정 카테고리만 초기화")
        parser.add_argument("--yes", action="store_true", help="확인 프롬프트 없이 바로 실행")

    def handle(self, *args, **options):
        categories = [options["category"]] if options["category"] else list(_CATEGORY_MODELS.keys())

        if not options["yes"]:
            confirm = input(
                f"{', '.join(c.upper() for c in categories)} 카테고리의 가격 정보를 전부 초기화합니다. "
                f"계속하려면 yes를 입력하세요: "
            )
            if confirm.strip().lower() != "yes":
                self.stdout.write("취소되었습니다.")
                return

        total_reset = 0
        for category in categories:
            model = _CATEGORY_MODELS[category]
            count = model.objects.update(
                price_krw=None,
                price_source="",
                price_updated_at=None,
                price_fetch_failed_count=0,
            )
            self.stdout.write(f"{category.upper()}: {count}개 초기화")
            total_reset += count

        self.stdout.write(self.style.SUCCESS(f"\n총 {total_reset}개 부품의 가격 정보를 초기화했습니다."))
        self.stdout.write("이제 'python manage.py sync_part_prices'를 실행해 다시 채워주세요.")
