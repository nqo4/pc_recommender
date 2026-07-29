"""
카테고리별로 "이 정도면 말이 안 되는" 최소 가격 밑으로 저장된 부품을 찾는다.
대량 등록 시 원본 달러 가격이 원화로 안 바뀐 채 남아있거나(예: CPU가 349원),
스크래핑/파싱 과정에서 잘못된 값이 들어간 경우를 잡기 위한 용도다.

사용 예:
  python manage.py find_invalid_prices                # 목록만 출력
  python manage.py find_invalid_prices --reset         # 찾은 것들을 price_krw=NULL로 초기화
  python manage.py find_invalid_prices --reset --resync  # 초기화 후 바로 재조회까지 시도
"""
from django.core.management.base import BaseCommand

from apps.parts.models import (
    PartCPU, PartGPU, PartMotherboard, PartRAM, PartStorage, PartPSU, PartCooler, PartCase,
)
from apps.builds.services.external import fetch_price_with_fallback

# 카테고리별 "이 밑이면 비정상"으로 보는 최소 가격(원). 실제 최저가 제품보다
# 넉넉히 낮게 잡아서, 진짜 저가 제품까지 오탐하지 않도록 여유를 뒀다.
# *** 확정(2026.07): GPU가 3만원이면 걸러질 줄 알았는데, 실제로는 1~2만원대
# GPU가 계속 나왔다 — 한국 시장에서는 아무리 오래된 GPU라도 보통 10만원 밑으로는
# 잘 안 팔린다는 점을 감안해 기준을 현실적으로 올렸다. 다른 카테고리도 같이 재점검. ***
MIN_REASONABLE_PRICE_KRW = {
    "cpu": 30_000,
    "gpu": 100_000,
    "motherboard": 40_000,
    "ram": 15_000,
    "storage": 15_000,
    "psu": 30_000,
    "cooler": 10_000,
    "case": 30_000,
}

_CATEGORY_MODELS = {
    "cpu": PartCPU, "gpu": PartGPU, "motherboard": PartMotherboard, "ram": PartRAM,
    "storage": PartStorage, "psu": PartPSU, "cooler": PartCooler, "case": PartCase,
}


class Command(BaseCommand):
    help = "카테고리별 최소 가격 밑으로 저장된(비정상으로 의심되는) 부품을 찾는다."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="찾은 것들의 price_krw를 NULL로 초기화")
        parser.add_argument("--resync", action="store_true", help="--reset과 같이 써서 초기화 후 바로 재조회 시도")
        parser.add_argument("--category", type=str, choices=_CATEGORY_MODELS.keys(), help="특정 카테고리만")

    def handle(self, *args, **options):
        total_found = total_reset = total_resynced = 0

        categories = [options["category"]] if options["category"] else list(_CATEGORY_MODELS.keys())
        for category in categories:
            model = _CATEGORY_MODELS[category]
            min_price = MIN_REASONABLE_PRICE_KRW[category]
            filters = {"price_krw__isnull": False, "price_krw__lt": min_price}
            # is_mobile 필드는 CPU/GPU에만 있다(노트북/스마트폰AP/가상CPU 등 배제 대상).
            # True로 표시된 건 어차피 견적에서 항상 제외되므로 가격 검색 대상에서도 뺀다.
            if category in ("cpu", "gpu"):
                filters["is_mobile"] = False
            suspects = model.objects.filter(**filters)
            if not suspects.exists():
                continue

            self.stdout.write(f"\n=== {category.upper()} (최소 기준 {min_price:,}원 미만) ===")
            for part in suspects:
                self.stdout.write(f"  [{part.id}] {part.name} -> {part.price_krw:,}원")
                total_found += 1

            if options["reset"]:
                for part in suspects:
                    part.price_krw = None
                    part.price_source = ""
                    part.save(update_fields=["price_krw", "price_source"])
                    total_reset += 1

                    if options["resync"]:
                        price, source = fetch_price_with_fallback(part.name)
                        if price is not None:
                            part.price_krw = price
                            part.price_source = source
                            part.save(update_fields=["price_krw", "price_source"])
                            total_resynced += 1
                            self.stdout.write(f"    [{category.upper()}][{part.id}] {part.name} -> 재조회 성공: {price:,}원 ({source})")
                        else:
                            self.stdout.write(f"    [{category.upper()}][{part.id}] {part.name} -> 재조회 실패, NULL로 유지")

        self.stdout.write(self.style.WARNING(f"\n비정상 가격 {total_found}건 발견"))
        if options["reset"]:
            self.stdout.write(self.style.SUCCESS(f"{total_reset}건 초기화 완료"))
        if options["resync"]:
            self.stdout.write(self.style.SUCCESS(f"{total_resynced}건 재조회 성공"))
