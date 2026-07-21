"""
모든 부품 가격을 다나와 스크래핑으로 일괄 업데이트하는 관리 명령어.

사용 예:
  python manage.py update_all_prices
  python manage.py update_all_prices --category gpu --limit 10
"""
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.parts.models import PartCPU, PartGPU, PartMotherboard, PartRAM, PartStorage, PartPSU, PartCooler, PartCase
from apps.builds.services.external import _fetch_danawa

_CATEGORY_MODELS = {
    "cpu": (PartCPU, "CPU"),
    "gpu": (PartGPU, "GPU"),
    "motherboard": (PartMotherboard, "메인보드"),
    "ram": (PartRAM, "RAM"),
    "storage": (PartStorage, "저장장치"),
    "psu": (PartPSU, "파워서플라이"),
    "cooler": (PartCooler, "쿨러"),
    "case": (PartCase, "케이스"),
}


class Command(BaseCommand):
    help = "모든 부품 가격을 다나와 스크래핑으로 일괄 업데이트한다."

    def add_arguments(self, parser):
        parser.add_argument(
            "--category",
            type=str,
            choices=_CATEGORY_MODELS.keys(),
            help="특정 카테고리만 업데이트 (생략 시 전체)",
        )
        parser.add_argument(
            "--limit",
            type=int,
            help="최대 업데이트 개수 (생략 시 전체)",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="실제 업데이트 없이 미리보기만",
        )

    def handle(self, *args, **options):
        category = options.get("category")
        limit = options.get("limit")
        dry_run = options.get("dry_run")

        if category:
            models = [(category, _CATEGORY_MODELS[category])]
        else:
            models = list(_CATEGORY_MODELS.items())

        total_updated = 0
        total_failed = 0
        total_skipped = 0

        for cat_key, (model, cat_name) in models:
            self.stdout.write(f"\n{'=' * 60}")
            self.stdout.write(f"{cat_name} ({cat_key}) 카테고리 업데이트 시작")
            self.stdout.write(f"{'=' * 60}")

            queryset = model.objects.filter(price_krw__isnull=False)
            if limit:
                queryset = queryset[:limit]

            count = queryset.count()
            self.stdout.write(f"총 {count}개의 부품 찾음")

            updated_count = 0
            failed_count = 0

            for idx, part in enumerate(queryset, 1):
                self.stdout.write(f"[{idx}/{count}] {part.name[:50]}...", ending=" ")

                # 기존 가격보다 낮으면 업데이트 (최신 가격 우선)
                current_price = part.price_krw
                new_price = _fetch_danawa(part.name)

                if new_price is None:
                    self.stdout.write(self.style.WARNING("❌ 실패 (가격 미찾음)"))
                    failed_count += 1
                    continue

                if new_price != current_price:
                    if dry_run:
                        current_price_str = f"{current_price:,}원" if current_price else "없음"
                        self.stdout.write(self.style.SUCCESS(f"✅ 변경 예정: {current_price_str} → {new_price:,}원"))
                    else:
                        part.price_krw = new_price
                        part.price_source = "danawa"
                        part.price_updated_at = timezone.now()
                        part.save(update_fields=["price_krw", "price_source", "price_updated_at"])
                        current_price_str = f"{current_price:,}원" if current_price else "없음"
                        self.stdout.write(self.style.SUCCESS(f"✅ 업데이트: {current_price_str} → {new_price:,}원"))
                    updated_count += 1
                else:
                    self.stdout.write(self.style.SUCCESS(f"✅ 동일 ({new_price:,}원)"))
                    total_skipped += 1

            self.stdout.write(f"\n{cat_name} 카테고리 결과:")
            self.stdout.write(f"  - 업데이트: {updated_count}개")
            self.stdout.write(f"  - 실패: {failed_count}개")
            self.stdout.write(f"  - 동일: {total_skipped}개")

            total_updated += updated_count
            total_failed += failed_count

        self.stdout.write(self.style.SUCCESS(f"\n{'=' * 60}"))
        self.stdout.write(f"전체 업데이트 완료")
        self.stdout.write(f"{'=' * 60}")
        self.stdout.write(f"총 업데이트: {total_updated}개")
        self.stdout.write(f"총 실패: {total_failed}개")

        if dry_run:
            self.stdout.write(self.style.WARNING("\n[드러런 모드] 실제 업데이트가 되지 않았습니다. --dry-run 을 제거하고 다시 실행하세요."))