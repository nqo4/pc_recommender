"""
다나와 스크래핑 로직 수동 테스트용 명령어.

사용 예:
  python manage.py test_danawa_price "RTX 5080"
  python manage.py test_danawa_price --part-id 1 --category gpu
"""
import re
from django.core.management.base import BaseCommand, CommandError

import requests
from bs4 import BeautifulSoup
from rapidfuzz import fuzz

from apps.parts.models import PartCPU, PartGPU, PartMotherboard, PartRAM, PartStorage, PartPSU, PartCooler, PartCase

DANAWA_SEARCH_URL = "https://search.danawa.com/dsearch.php"
BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}

DANAWA_MATCH_CONFIDENCE_THRESHOLD = 0.55  # 외부.py 와 동일한 값

_DANAWA_EXCLUDE_KEYWORDS = ["해외구매", "중고", "단종", "리퍼", "전시상품"]
_DANAWA_EXCLUDE_RE = re.compile("|".join(_DANAWA_EXCLUDE_KEYWORDS))

_ACCESSORY_KEYWORDS = [
    "브라켓", "거치대", "지지대", "받침대", "서포트", "홀더",
    "백플레이트", "커버", "스티커", "케이블", "쿨링패드", "쿨링패드",
    "장식", "라디에이터 마운트", "마운트", "테스트", "샘플", "미니어처",
    "피규어", "키링", "스탠드", "파우치", "케이스만", "포장",
]
_ACCESSORY_KEYWORDS_RE = re.compile("|".join(re.escape(k) for k in _ACCESSORY_KEYWORDS))

_PRICE_DIGITS_RE = re.compile(r"[\d,]+")

_CATEGORY_MODELS = {
    "cpu": PartCPU, "gpu": PartGPU, "motherboard": PartMotherboard, "ram": PartRAM,
    "storage": PartStorage, "psu": PartPSU, "cooler": PartCooler, "case": PartCase,
}


class Command(BaseCommand):
    help = "다나와 스크래핑 가격 조회를 부품명으로 직접 테스트한다."

    def add_arguments(self, parser):
        parser.add_argument("name", nargs="?", type=str, help="직접 검색할 부품명")
        parser.add_argument("--part-id", type=int, help="DB 에 있는 부품 PK (--category 와 함께 사용)")
        parser.add_argument("--category", type=str, choices=_CATEGORY_MODELS.keys())

    def handle(self, *args, **options):
        if options["part_id"]:
            if not options["category"]:
                raise CommandError("--part-id 를 쓰려면 --category 도 함께 지정해야 합니다.")
            model = _CATEGORY_MODELS[options["category"]]
            part = model.objects.filter(id=options["part_id"]).first()
            if not part:
                raise CommandError("해당 부품을 찾을 수 없습니다.")
            part_name = part.name
        elif options["name"]:
            part_name = options["name"]
        else:
            raise CommandError("부품명을 직접 입력하거나 --part-id/--category 를 지정하세요.")

        self.stdout.write(f"검색 대상 부품명: {part_name!r}")
        self.stdout.write("-" * 60)

        params = {"query": part_name}
        try:
            resp = requests.get(DANAWA_SEARCH_URL, params=params, headers=BROWSER_HEADERS, timeout=10)
            resp.raise_for_status()
        except requests.RequestException as exc:
            self.stdout.write(self.style.ERROR(f"다나와 검색 실패: {exc}"))
            return

        soup = BeautifulSoup(resp.text, "html.parser")
        items = soup.select("ul.product_list li.prod_item")
        
        if not items:
            self.stdout.write(self.style.WARNING("검색 결과 목록을 찾지 못했습니다."))
            return

        self.stdout.write(f"총 {len(items)}개의 검색 결과 found\n")
        
        best_price, best_score = None, 0.0
        
        for idx, item in enumerate(items[:10], 1):
            name_el = item.select_one("p.prod_name a")
            price_sect_el = item.select_one("p.price_sect")
            if not name_el or not price_sect_el:
                continue

            title = name_el.get_text(strip=True)
            excluded = _DANAWA_EXCLUDE_RE.search(title)
            is_accessory = _ACCESSORY_KEYWORDS_RE.search(title)
            
            if excluded or is_accessory:
                reason = "중고/단종 등 제외 키워드" if excluded else "액세서리 의심"
                self.stdout.write(f"[{idx}] SKIP ({reason}): {title[:60]}...")
                continue

            strong_el = price_sect_el.select_one("strong")
            if not strong_el:
                continue
            
            price_text = strong_el.get_text(strip=True)
            price_digits = _PRICE_DIGITS_RE.search(price_text)
            if not price_digits:
                continue
            try:
                price = int(price_digits.group().replace(",", ""))
            except ValueError:
                continue
            if price <= 0:
                continue

            score = fuzz.token_set_ratio(part_name, title) / 100
            
            status = "✅" if score >= DANAWA_MATCH_CONFIDENCE_THRESHOLD else "⚠️"
            self.stdout.write(f"[{idx}] {status} 신뢰도: {score:.2f} | 가격: {price:,}원")
            self.stdout.write(f"    제목: {title[:80]}")
            
            if score > best_score:
                best_score, best_price = score, price

        self.stdout.write("-" * 60)
        if best_price:
            self.stdout.write(f"\n최고 매칭: 신뢰도 {best_score:.2f} | 가격: {best_price:,}원")
            if best_score >= DANAWA_MATCH_CONFIDENCE_THRESHOLD:
                self.stdout.write(self.style.SUCCESS(f"✅ 채택 가능 (임계값 {DANAWA_MATCH_CONFIDENCE_THRESHOLD} 이상)"))
            else:
                self.stdout.write(self.style.WARNING(f"❌ 임계값 미만 (임계값: {DANAWA_MATCH_CONFIDENCE_THRESHOLD})"))
        else:
            self.stdout.write(self.style.WARNING("\n유효한 결과를 찾지 못했습니다."))