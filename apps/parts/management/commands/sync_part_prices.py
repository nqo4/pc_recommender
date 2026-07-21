"""
전체(또는 지정 카테고리) 부품 카탈로그의 가격을 일괄 갱신한다.
근거: 기능4(가격 조회 체인), DAR-004(가격 TTL 1일 이내)

사용 예:
  python manage.py sync_part_prices                      # 전체 카테고리, TTL 이내는 스킵
  python manage.py sync_part_prices --category cpu        # CPU만
  python manage.py sync_part_prices --force                # TTL 무시하고 전부 재조회
  python manage.py sync_part_prices --has-price-only        # 이미 가격이 있는 것만 재조회
"""
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.builds.services.external import fetch_price_with_fallback
from apps.parts.models import (
    PartCPU, PartGPU, PartMotherboard, PartRAM, PartStorage, PartPSU, PartCooler, PartCase,
)

_CATEGORY_MODELS = {
    "cpu": PartCPU, "gpu": PartGPU, "motherboard": PartMotherboard, "ram": PartRAM,
    "storage": PartStorage, "psu": PartPSU, "cooler": PartCooler, "case": PartCase,
}


class Command(BaseCommand):
    help = (
        "전체(또는 지정 카테고리) 부품의 가격을 "
        "다나와 → 네이버쇼핑 순으로 갱신한다."
    )

    def add_arguments(self, parser):
        parser.add_argument("--category", type=str, choices=_CATEGORY_MODELS.keys(), help="특정 카테고리만 갱신")
        parser.add_argument("--force", action="store_true", help="TTL(1일)이 안 지났어도 강제로 재조회")
        parser.add_argument(
            "--has-price-only", action="store_true",
            help="이미 price_krw가 채워진 부품만 대상으로 한다(가격이 아예 없던 부품은 건너뜀)",
        )
        parser.add_argument("--limit", type=int, help="카테고리별로 최대 이 개수만 처리(테스트용)")

    def handle(self, *args, **options):
        categories = [options["category"]] if options["category"] else list(_CATEGORY_MODELS.keys())
        now = timezone.now()
        price_ttl = timedelta(seconds=settings.CACHE_TTL_PRICE_SECONDS)  # DAR-004: 1일 이내

        grand_total = grand_success = grand_fail = grand_skip = 0

        for category in categories:
            model = _CATEGORY_MODELS[category]
            queryset = model.objects.all()
            if options["has_price_only"]:
                queryset = queryset.filter(price_krw__isnull=False)
            # is_mobile 필드는 CPU/GPU에만 있다 — 노트북/스마트폰AP/가상CPU 등은
            # 애초에 견적에서 항상 제외되므로 가격 재조회 대상에서도 뺀다(시간 절약).
            if category in ("cpu", "gpu"):
                queryset = queryset.filter(is_mobile=False)
            if options["limit"]:
                queryset = queryset[: options["limit"]]
            total = success = fail = skip = 0

            self.stdout.write(f"\n=== {category.upper()} (대상 {len(queryset)}개) ===")

            for part in queryset:
                total += 1
                already_fresh = (
                    part.price_krw is not None
                    and part.price_updated_at
                    and (now - part.price_updated_at) < price_ttl
                )
                if not options["force"] and already_fresh:
                    skip += 1
                    continue

                price, source = fetch_price_with_fallback(part.name)
                if price is not None:
                    part.price_krw = price
                    part.price_source = source
                    part.price_updated_at = now
                    part.save(update_fields=["price_krw", "price_source", "price_updated_at"])
                    success += 1
                    self.stdout.write(f"  성공: {part.name} -> {price:,}원 ({source})")
                else:
                    part.price_fetch_failed_count = (part.price_fetch_failed_count or 0) + 1
                    part.save(update_fields=["price_fetch_failed_count"])
                    fail += 1
                    self.stdout.write(self.style.WARNING(f"  실패: {part.name} -> 모든 소스에서 못 찾음"))

            self.stdout.write(f"  소계 -> 성공 {success} / 실패 {fail} / 스킵(TTL 이내) {skip} / 총 {total}")
            grand_total += total
            grand_success += success
            grand_fail += fail
            grand_skip += skip

        self.stdout.write(self.style.SUCCESS(
            f"\n전체 완료: 성공 {grand_success} / 실패 {grand_fail} / 스킵 {grand_skip} / 총 {grand_total}"
        ))
