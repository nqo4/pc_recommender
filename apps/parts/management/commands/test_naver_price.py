"""
네이버쇼핑 가격 조회 로직 수동 테스트용 명령어.

사용 예:
  python manage.py test_naver_price "GIGABYTE B650M AORUS ELITE WIFI"
  python manage.py test_naver_price --part-id 1 --category cpu
"""
from django.core.management.base import BaseCommand, CommandError

from apps.builds.services.external import (
    _build_query_variants, _search_naver_shopping, _select_best_naver_match, _clean_naver_title,
)
from apps.parts.models import PartCPU, PartGPU, PartMotherboard, PartRAM, PartStorage, PartPSU, PartCooler, PartCase

_CATEGORY_MODELS = {
    "cpu": PartCPU, "gpu": PartGPU, "motherboard": PartMotherboard, "ram": PartRAM,
    "storage": PartStorage, "psu": PartPSU, "cooler": PartCooler, "case": PartCase,
}


class Command(BaseCommand):
    help = "네이버쇼핑 가격 조회(검색어 축약 + 제목 유사도 매칭)를 부품명 하나로 직접 테스트한다."

    def add_arguments(self, parser):
        parser.add_argument("name", nargs="?", type=str, help="직접 검색할 부품명")
        parser.add_argument("--part-id", type=int, help="DB에 있는 부품 PK (--category와 함께 사용)")
        parser.add_argument("--category", type=str, choices=_CATEGORY_MODELS.keys())

    def handle(self, *args, **options):
        if options["part_id"]:
            if not options["category"]:
                raise CommandError("--part-id를 쓰려면 --category도 함께 지정해야 합니다.")
            model = _CATEGORY_MODELS[options["category"]]
            part = model.objects.filter(id=options["part_id"]).first()
            if not part:
                raise CommandError("해당 부품을 찾을 수 없습니다.")
            part_name = part.name
        elif options["name"]:
            part_name = options["name"]
        else:
            raise CommandError("부품명을 직접 입력하거나 --part-id/--category를 지정하세요.")

        self.stdout.write(f"검색 대상 부품명: {part_name!r}")
        self.stdout.write("-" * 60)

        for query in _build_query_variants(part_name):
            self.stdout.write(f"[검색어 시도] {query!r}")
            items = _search_naver_shopping(query)
            self.stdout.write(f"  → 결과 {len(items)}건")
            for item in items[:5]:
                title = _clean_naver_title(item.get("title", ""))
                self.stdout.write(f"    - {title} | {item.get('lprice')}원 | {item.get('mallName')}")

            best = _select_best_naver_match(part_name, items)
            if best:
                title = _clean_naver_title(best.get("title", ""))
                self.stdout.write(self.style.SUCCESS(
                    f"  ✅ 채택: {title} | {best.get('lprice')}원"
                ))
                return
            self.stdout.write("  (신뢰도 임계값을 넘는 결과 없음, 다음 검색어로 재시도)")
            self.stdout.write("")

        self.stdout.write(self.style.WARNING("모든 검색어 시도에서 신뢰할 만한 가격을 찾지 못했습니다."))
