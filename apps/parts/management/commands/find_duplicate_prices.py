"""
서로 다른 부품 여러 개가 정확히 똑같은 가격(원 단위까지)으로 저장되어 있으면
의심스러운 것으로 본다 — 실제 시장에서 서로 다른 상품이 우연히 원 단위까지
가격이 일치할 확률은 거의 없다. 보통 검색 매칭이 "그럴듯한 아무 상품"으로
잘못 수렴했다는 신호다(예: 오래된 GPU 7개가 전부 28,800원으로 잘못 매칭됨).

사용 예:
  python manage.py find_duplicate_prices                       # 미리보기만
  python manage.py find_duplicate_prices --min-count 3          # 3개 이상 겹치면 의심(기본값)
  python manage.py find_duplicate_prices --reset                # 실제로 NULL 처리
  python manage.py find_duplicate_prices --reset --resync       # NULL 처리 후 바로 재조회
"""
from collections import defaultdict

from django.core.management.base import BaseCommand

from apps.parts.models import (
    PartCPU, PartGPU, PartMotherboard, PartRAM, PartStorage, PartPSU, PartCooler, PartCase,
)
from apps.builds.services.external import fetch_price_with_fallback

_CATEGORY_MODELS = {
    "cpu": PartCPU, "gpu": PartGPU, "motherboard": PartMotherboard, "ram": PartRAM,
    "storage": PartStorage, "psu": PartPSU, "cooler": PartCooler, "case": PartCase,
}


class Command(BaseCommand):
    help = "서로 다른 부품이 정확히 같은 가격으로 겹치는 경우(오매칭 의심)를 찾아서 초기화한다."

    def add_arguments(self, parser):
        parser.add_argument("--min-count", type=int, default=3, help="이 개수 이상 겹치면 의심(기본 3)")
        parser.add_argument("--reset", action="store_true", help="의심되는 것들을 price_krw=NULL로 초기화")
        parser.add_argument("--resync", action="store_true", help="--reset과 같이 써서 초기화 후 바로 재조회 시도")
        parser.add_argument("--category", type=str, choices=_CATEGORY_MODELS.keys(), help="특정 카테고리만")

    def handle(self, *args, **options):
        categories = [options["category"]] if options["category"] else list(_CATEGORY_MODELS.keys())
        min_count = options["min_count"]
        total_found = total_reset = total_resynced = 0

        for category in categories:
            model = _CATEGORY_MODELS[category]
            price_groups = defaultdict(list)
            for part in model.objects.filter(price_krw__isnull=False):
                price_groups[part.price_krw].append(part)

            suspicious = {price: parts for price, parts in price_groups.items() if len(parts) >= min_count}
            if not suspicious:
                continue

            self.stdout.write(f"\n=== {category.upper()} ===")
            for price, parts in sorted(suspicious.items(), key=lambda x: -len(x[1])):
                self.stdout.write(f"  {price:,}원 -> {len(parts)}개 부품이 겹침:")
                for part in parts:
                    self.stdout.write(f"    [{part.id}] {part.name}")
                    total_found += 1

                if options["reset"]:
                    for part in parts:
                        part.price_krw = None
                        part.price_source = ""
                        part.save(update_fields=["price_krw", "price_source"])
                        total_reset += 1

                        if options["resync"]:
                            new_price, source = fetch_price_with_fallback(part.name)
                            if new_price is not None:
                                part.price_krw = new_price
                                part.price_source = source
                                part.save(update_fields=["price_krw", "price_source"])
                                total_resynced += 1
                                self.stdout.write(f"      -> 재조회 성공: {new_price:,}원 ({source})")
                            else:
                                self.stdout.write(f"      -> 재조회 실패, NULL로 유지")

        self.stdout.write(self.style.WARNING(f"\n중복 의심 {total_found}건 발견"))
        if options["reset"]:
            self.stdout.write(self.style.SUCCESS(f"{total_reset}건 초기화"))
        if options["resync"]:
            self.stdout.write(self.style.SUCCESS(f"{total_resynced}건 재조회 성공"))
