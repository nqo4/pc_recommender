"""
전체 부품 가격을 단계별로 다나와 스크래핑으로 리프레싱하는 관리 명령어.

사용 예:
  python manage.py refresh_all_prices
  python manage.py refresh_all_prices --category gpu
  python manage.py refresh_all_prices --no-reset
  python manage.py refresh_all_prices --limit 10
"""
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.parts.models import PartCPU, PartGPU, PartMotherboard, PartRAM, PartStorage, PartPSU, PartCooler, PartCase
from apps.builds.services.external import _fetch_danawa

_CATEGORY_MODELS = [
    ("cpu", PartCPU, "CPU"),
    ("gpu", PartGPU, "GPU"),
    ("motherboard", PartMotherboard, "메인보드"),
    ("ram", PartRAM, "RAM"),
    ("storage", PartStorage, "저장장치"),
    ("psu", PartPSU, "파워서플라이"),
    ("cooler", PartCooler, "쿨러"),
    ("case", PartCase, "케이스"),
]


class Command(BaseCommand):
    help = "전체 부품 가격을 단계별로 다나와 스크래핑으로 리프레싱한다."

    def add_arguments(self, parser):
        parser.add_argument(
            "--category",
            type=str,
            choices=[c[0] for c in _CATEGORY_MODELS],
            help="특정 카테고리만 리프레싱 (생략 시 전체)",
        )
        parser.add_argument(
            "--limit",
            type=int,
            help="각 카테고리당 최대 리프레싱 개수 (생략 시 전체)",
        )
        parser.add_argument(
            "--no-reset",
            action="store_true",
            help="기존 가격을 초기화하지 않고 업데이트만 진행",
        )

    def handle(self, *args, **options):
        category = options.get("category")
        limit = options.get("limit")
        no_reset = options.get("no_reset")

        self.stdout.write(self.style.SUCCESS("=" * 60))
        self.stdout.write(self.style.SUCCESS("전체 부품 가격 리프레시 시작"))
        self.stdout.write(self.style.SUCCESS("=" * 60))

        # 카테고리 필터
        if category:
            categories = [(cat, model, name) for cat, model, name in _CATEGORY_MODELS if cat == category]
        else:
            categories = _CATEGORY_MODELS

        # 전체 통계
        total_parts = 0
        total_success = 0
        total_failed = 0
        total_skipped = 0

        # 카테고리별 처리
        for idx, (cat_key, model, cat_name) in enumerate(categories, 1):
            self.stdout.write(f"\n[{idx}/{len(categories)}] {cat_name} ({cat_key}) 카테고리 시작")
            self.stdout.write("-" * 60)

            # queryset 설정
            if no_reset:
                queryset = model.objects.all()
            else:
                # 가격 초기화
                self.stdout.write(f"  기존 가격 초기화...", ending=" ")
                queryset = model.objects.all()
                count = queryset.count()
                queryset.update(price_krw=None, price_source="", price_updated_at=None)
                self.stdout.write(self.style.SUCCESS(f"[{count}개 초기화]"))

            # 개수 제한
            if limit:
                queryset = queryset[:limit]

            count = queryset.count()
            self.stdout.write(f"  총 {count}개의 부품 처리")

            updated_count = 0
            failed_count = 0
            skipped_count = 0

            for part_idx, part in enumerate(queryset, 1):
                self.stdout.write(f"[{part_idx}/{count}] {part.name[:50]}...", ending=" ")

                # 카테고리 매핑: cooler 는 공랭/수랭 구분 필요
                if cat_key == "cooler":
                    cooler_category = "cooler_air" if hasattr(part, "cooling_type") and part.cooling_type == "공랭" else "cooler_liquid"
                else:
                    cooler_category = cat_key
                
                new_price = _fetch_danawa(part.name, category=cooler_category)

                if new_price is None:
                    self.stdout.write(self.style.WARNING("[실패]"))
                    failed_count += 1
                    continue

                # 가격 업데이트
                if no_reset:
                    # 기존 가격과 비교
                    if part.price_krw == new_price:
                        self.stdout.write(self.style.SUCCESS(f"[동일 {new_price:,}원]"))
                        skipped_count += 1
                        continue

                # 업데이트
                part.price_krw = new_price
                part.price_source = "danawa"
                part.price_updated_at = timezone.now()
                part.save(update_fields=["price_krw", "price_source", "price_updated_at"])

                self.stdout.write(self.style.SUCCESS(f"[{new_price:,}원]"))
                updated_count += 1

            # 카테고리 요약
            self.stdout.write(f"\n{cat_name} 카테고리 결과:")
            self.stdout.write(f"  - 업데이트: {updated_count}개")
            self.stdout.write(f"  - 실패: {failed_count}개")
            self.stdout.write(f"  - 동일: {skipped_count}개")
            self.stdout.write(f"  - 성공률: {updated_count / count * 100:.1f}%")

            total_parts += count
            total_success += updated_count
            total_failed += failed_count
            total_skipped += skipped_count

        # 전체 요약
        self.stdout.write(self.style.SUCCESS("\n" + "=" * 60))
        self.stdout.write(self.style.SUCCESS("전체 리프레시 완료"))
        self.stdout.write(self.style.SUCCESS("=" * 60))
        self.stdout.write(f"총 처리: {total_parts}개")
        self.stdout.write(f"성공: {total_success}개 ({total_success / total_parts * 100:.1f}%)")
        self.stdout.write(f"실패: {total_failed}개")
        self.stdout.write(f"동일: {total_skipped}개")

        if total_failed > 0:
            self.stdout.write(self.style.WARNING(f"\n[경고] {total_failed}개 부품은 가격을 찾지 못했습니다."))