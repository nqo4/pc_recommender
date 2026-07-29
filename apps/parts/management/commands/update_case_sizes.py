"""
[신설] 다나와 "케이스 크기" 필터 (빅타워/미들타워/미니타워/풀타워) 별로 케이스를
수집하여 case_size 필드를 채운다.

다나와 API 에서 "케이스 크기" 속성 필터를 적용하면 해당 크기만 조회된다.
각 크기별로 분류해서 수집해야 올바른 case_size 가 저장된다.

사용 예:
  python manage.py import_cases_by_size --size big_tower --pages 5 --dry-run
  python manage.py import_cases_by_size --size all --pages 10
"""
import time

from django.core.management.base import BaseCommand

from apps.parts.models import PartCase
from apps.builds.services.external import (
    fetch_danawa_category_page, parse_danawa_category_products,
    parse_case_spec_tokens, resolve_manufacturer_key,
    _ACCESSORY_KEYWORDS_RE,
    DANAWA_CATEGORY_PARAMS,
)


# 다나와 "케이스 크기" 필터 속성 파라미터 (브라우저 개발자도구로 확인)
# attribute[]=890|XXX|4015|S  형식 (XXX: 크기별 코드)
# 빅타워/미들타워/미니타워/풀타워 각각의 attribute 코드 필요
# (아직 실측 확인 전, 다나와 UI 에서 확인 필요)
_CASE_SIZE_ATTRIBUTES = {
    "big_tower": "890|688|4015|S",      # 빅타워
    "middle_tower": "890|689|4015|S",   # 미들타워
    "mini_tower": "890|690|4015|S",     # 미니타워
    "full_tower": "890|691|4015|S",     # 풀타워
}


def fetch_danawa_case_size_page(size: str, page: int = 1, limit: int = 90) -> dict | None:
    """
    다나와에서 특정 케이스 크기만 필터링해서 조회한다.
    """
    params = DANAWA_CATEGORY_PARAMS.get("case")
    if not params:
        return None

    import requests
    from apps.builds.services.external import _BROWSER_HEADERS, REQUEST_TIMEOUT_SECONDS, DANAWA_CATEGORY_LIST_URL

    form_data = {
        "marketPlaceSeq": 29,
        "page": page,
        "productListType": "LIST",
        "cartDisplayYN": "Y",
        "compareList": "",
        "registerSectionSeq": 142,
        "serviceSectionSeq": params["serviceSectionSeq"],
        "categorySeq1": params["categorySeq1"],
        "categorySeq2": params["categorySeq2"],
        "category1": params["category1"],
        "category2": params["category2"],
        "order": "1|2,2|2",
        "limit": limit,
        "searchText": "", "includeKeyword": "", "excludeKeyword": "",
        "minPrice": "", "maxPrice": "",
        "attribute[]": _CASE_SIZE_ATTRIBUTES.get(size, ""),
    }

    headers = {
        **_BROWSER_HEADERS,
        "X-Requested-With": "XMLHttpRequest",
        "Referer": (
            f"https://shop.danawa.com/main/?controller=goods&methods=index"
            f"&productRegisterAreaGroupSeq={params['category1']}&serviceSectionSeq={params['serviceSectionSeq']}"
        ),
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    }

    try:
        resp = requests.post(
            DANAWA_CATEGORY_LIST_URL, data=form_data, headers=headers, timeout=REQUEST_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        payload = resp.json()
        
        search_list = payload.get("goodsData", {}).get("searchList", [])
        total_count = payload.get("goodsData", {}).get("totalCount")
        
        import logging
        logger = logging.getLogger(__name__)
        logger.warning(
            "다나와 케이스 크기 조회: size=%r page=%d 이번상품수=%d 전체=%s",
            size, page, len(search_list), total_count,
        )
        return payload
    except Exception as exc:
        import logging
        logging.getLogger(__name__).warning("다나와 케이스 크기 조회 실패 (size=%r, page=%d): %s", size, page, exc)
        return None


class Command(BaseCommand):
    help = "다나와 '케이스 크기' 필터별로 케이스를 수집하여 case_size 필드를 채운다."

    def add_arguments(self, parser):
        parser.add_argument(
            "--size", 
            type=str, 
            default="all",
            choices=["all", "big_tower", "middle_tower", "mini_tower", "full_tower"],
            help="수집할 케이스 크기 (all=전체 크기 순차 수집)"
        )
        parser.add_argument("--pages", type=int, default=1, help="수집할 페이지 수")
        parser.add_argument("--limit", type=int, default=90, help="페이지당 상품 수")
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--sleep", type=float, default=1.0, help="페이지 요청 사이 대기 시간 (초)")

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        size_filter = options["size"]
        
        if size_filter == "all":
            sizes = ["big_tower", "middle_tower", "mini_tower", "full_tower"]
        else:
            sizes = [size_filter]

        total_updated = 0
        total_skipped = 0

        for size in sizes:
            self.stdout.write(self.style.SUCCESS(f"\n=== 케이스 크기: {size} ==="))
            
            for page in range(1, options["pages"] + 1):
                payload = fetch_danawa_case_size_page(size, page=page, limit=options["limit"])
                if payload is None:
                    self.stdout.write(self.style.WARNING(f"  {page}페이지 조회 실패, 건너뜀"))
                    continue

                products = parse_danawa_category_products(payload)
                if not products:
                    self.stdout.write(self.style.WARNING(f"  {page}페이지에서 케이스를 찾지 못했습니다"))
                    break

                for product in products:
                    if _ACCESSORY_KEYWORDS_RE.search(product["name"]):
                        total_skipped += 1
                        continue

                    spec = parse_case_spec_tokens(product["spec_tokens"])
                    
                    if "case_size" not in spec or spec["case_size"] is None:
                        self.stdout.write(self.style.WARNING(
                            f"  [건너뜀: 파싱 실패] {product['name']}"
                        ))
                        total_skipped += 1
                        continue

                    existing = PartCase.objects.filter(danawa_product_seq=product["danawa_product_seq"]).first()
                    if not existing:
                        total_skipped += 1
                        continue

                    old_size = existing.case_size
                    new_size = spec["case_size"]

                    if old_size == new_size:
                        continue

                    self.stdout.write(
                        f"  [업데이트] {product['name']}: {old_size} -> {new_size}"
                    )

                    if not dry_run:
                        existing.case_size = new_size
                        existing.save()
                    
                    total_updated += 1

                time.sleep(options["sleep"])

        self.stdout.write(self.style.SUCCESS(
            f"\n=== 완료 ===\n총 갱신: {total_updated} / 건너뜀: {total_skipped} (dry-run: {dry_run})"
        ))