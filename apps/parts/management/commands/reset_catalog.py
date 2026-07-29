"""
[신설] 전체 부품 카탈로그(8개 카테고리)를 완전히 비운다 — 다나와 카테고리
수집 방식으로 처음부터 다시 채우기 위한 용도.

*** 주의 ***
BuildSnapshot이 부품에 PROTECT FK를 걸고 있어서, 부품을 지우려면 그 부품을
참조하는 BuildSession(및 하위 BuildSnapshot)을 먼저 지워야 한다. 이 명령은
그 순서를 자동으로 처리한다 — 즉 이 명령을 실행하면 **기존 견적 세션 기록도
전부 함께 사라진다**(어차피 카탈로그가 통째로 바뀌면 옛 세션은 의미가 없다).

Manufacturer/ProductSeries/UsageProfile/Game/GameRequirement은 참고용 데이터라
건드리지 않는다.

사용 예:
  python manage.py reset_catalog                 # 확인 프롬프트
  python manage.py reset_catalog --yes            # 바로 실행
  python manage.py reset_catalog --category cpu --yes   # 특정 카테고리만
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.parts.models import (
    PartCPU, PartGPU, PartMotherboard, PartRAM, PartStorage, PartPSU, PartCooler, PartCase,
)
from apps.builds.models import BuildSession

_CATEGORY_MODELS = {
    "cpu": PartCPU, "gpu": PartGPU, "motherboard": PartMotherboard, "ram": PartRAM,
    "storage": PartStorage, "psu": PartPSU, "cooler": PartCooler, "case": PartCase,
}


class Command(BaseCommand):
    help = "부품 카탈로그를 전체(또는 지정 카테고리) 삭제한다. BuildSession도 함께 삭제된다."

    def add_arguments(self, parser):
        parser.add_argument("--category", type=str, choices=_CATEGORY_MODELS.keys(), help="특정 카테고리만 삭제")
        parser.add_argument("--yes", action="store_true", help="확인 프롬프트 없이 바로 실행")
        parser.add_argument(
            "--keep-sessions", action="store_true",
            help="BuildSession을 지우지 않는다(PROTECT FK 때문에 참조 중인 부품은 삭제 실패할 수 있음)",
        )

    def handle(self, *args, **options):
        categories = [options["category"]] if options["category"] else list(_CATEGORY_MODELS.keys())

        if not options["yes"]:
            scope = f"'{categories[0]}' 카테고리" if options["category"] else "전체 8개 카테고리"
            confirm = input(
                f"{scope}의 부품 데이터를 전부 삭제합니다"
                f"{'' if options['keep_sessions'] else ' (연결된 BuildSession/견적 기록도 함께 삭제됩니다)'}. "
                f"계속하려면 yes를 입력하세요: "
            )
            if confirm.strip().lower() != "yes":
                self.stdout.write("취소되었습니다.")
                return

        with transaction.atomic():
            if not options["keep_sessions"]:
                session_count = BuildSession.objects.count()
                BuildSession.objects.all().delete()  # BuildSnapshot은 CASCADE로 함께 삭제됨
                self.stdout.write(f"BuildSession {session_count}개 삭제(연결된 스냅샷 포함)")

            total = 0
            for category in categories:
                model = _CATEGORY_MODELS[category]
                count = model.objects.count()
                model.objects.all().delete()
                self.stdout.write(f"{category.upper()}: {count}개 삭제")
                total += count

        self.stdout.write(self.style.SUCCESS(f"\n총 {total}개 부품을 삭제했습니다."))
        self.stdout.write("이제 import_parts_from_danawa로 카테고리별로 다시 채워 넣으세요.")
