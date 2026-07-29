"""
[신설] 대량 카탈로그 수집(import_parts_from_danawa)에 제외 키워드 필터가 없었던
시기에 이미 들어가버린 액세서리/중고·리퍼·파손/해외구매·전시상품/단종 상품을
찾아서 정리하는 일회성 커맨드. 필터 자체는 이미 import_parts_from_danawa.py에
추가됐으니, 앞으로 새로 수집하는 건 걸러지고, 이 커맨드는 "이미 들어간 옛날
오염 데이터"만 청소한다.

사용 예:
  python manage.py cleanup_excluded_parts              # 기본은 목록만 보여줌(삭제 안 함)
  python manage.py cleanup_excluded_parts --delete      # 실제로 삭제
  python manage.py cleanup_excluded_parts --category cpu --delete   # 카테고리 하나만
"""
from django.core.management.base import BaseCommand

from apps.parts.models import (
    PartCPU, PartGPU, PartMotherboard, PartRAM, PartStorage, PartPSU, PartCooler, PartCase,
)
from apps.builds.services.external import _ACCESSORY_KEYWORDS_RE

_CATEGORY_MODELS = {
    "cpu": ("CPU", PartCPU), "gpu": ("GPU", PartGPU), "motherboard": ("메인보드", PartMotherboard),
    "ram": ("RAM", PartRAM), "storage": ("저장장치", PartStorage), "psu": ("PSU", PartPSU),
    "cooler": ("쿨러", PartCooler), "case": ("케이스", PartCase),
}


class Command(BaseCommand):
    help = "제외 키워드(액세서리/중고·리퍼·파손/해외구매·전시상품/단종)가 포함된 카탈로그 상품을 찾아 정리한다."

    def add_arguments(self, parser):
        parser.add_argument("--delete", action="store_true", help="실제로 삭제한다(기본은 목록만 출력)")
        parser.add_argument("--category", choices=list(_CATEGORY_MODELS), help="특정 카테고리만 대상으로 한다")

    def handle(self, *args, **options):
        targets = [_CATEGORY_MODELS[options["category"]]] if options["category"] else list(_CATEGORY_MODELS.values())

        total = 0
        for label, model in targets:
            matched_ids = [
                obj.id for obj in model.objects.only("id", "name")
                if _ACCESSORY_KEYWORDS_RE.search(obj.name)
            ]
            if not matched_ids:
                continue

            queryset = model.objects.filter(id__in=matched_ids)
            self.stdout.write(f"\n[{label}] {queryset.count()}개 발견")
            for name in queryset.values_list("name", flat=True)[:20]:
                self.stdout.write(f"  - {name}")
            remaining = queryset.count() - 20
            if remaining > 0:
                self.stdout.write(f"  ... 외 {remaining}개")

            total += queryset.count()
            if options["delete"]:
                queryset.delete()
                self.stdout.write(self.style.SUCCESS("  -> 삭제 완료"))

        if total == 0:
            self.stdout.write(self.style.SUCCESS("제외 키워드가 포함된 상품이 없습니다."))
        else:
            self.stdout.write(
                self.style.SUCCESS(f"\n총 {total}개 " + ("삭제 완료" if options["delete"] else "발견(삭제하려면 --delete 추가)"))
            )
