"""
[신설, 2026.07 실사용자 요청] 다나와 스크래핑(import_parts_from_danawa --category
ssd/hdd)을 완전히 대체한다. SSD/HDD 둘 다 같은 PartStorage 모델을 쓰므로 한
커맨드에서 두 카테고리를 순서대로 처리한다.

사용법:
    python manage.py load_storage_from_pipeline --sql-file /path/to/full_export.sql [--dry-run]
"""
import re

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import ProtectedError

from apps.parts.models import PartStorage
from apps.parts.services.pipeline_loader import load_products_and_latest_prices, load_spec_summary

_USED_KEYWORDS = ("중고", "리퍼", "리퍼비시", "as문의", "박스훼손")
_SERVER_KEYWORDS = ("서버용", "엔터프라이즈")
# *** 확정(2026.07, 실사용자 데이터에서 발견): ssd_products/hdd_products 테이블에
# SATA-USB 어댑터 같은 저장장치 액세서리가 섞여 있다(실제 용량이 없는데 스펙
# 텍스트의 다른 숫자를 용량으로 잘못 뽑는 사고가 있었음) — 이름으로 걸러낸다. ***
_ACCESSORY_KEYWORDS = (
    "어댑터", "컨버터", "케이스(외장)", "거치대", "인클로저", "브라켓", "독", "허브",
    "케이블", "짹", "잭", "라이저", "스탠드", "쿨링패드", "방열판", "히트싱크", "컨트롤러",
)
# *** 확정(2026.07, 실사용자가 재발견): 키워드를 계속 추가하는 대신, "USB로
# SATA/IDE를 연결하는" 부류(어댑터/컨트롤러/케이블 등 브릿지 장치 전부)를 패턴으로
# 한 번에 잡는다 — 실제 저장장치는 이름에 "USB"와 "SATA"/"IDE"가 함께 나오는
# 경우가 거의 없다(USB 외장하드는 "외장"이라는 단어가 따로 붙지, 이런 식으로
# 안 나온다). ***
_USB_BRIDGE_RE = re.compile(r"USB.{0,15}(SATA|IDE)|((SATA|IDE).{0,15}USB)", re.IGNORECASE)

_CAPACITY_GB_RE = re.compile(r"(\d+)\s?GB")
_CAPACITY_TB_RE = re.compile(r"(\d+(?:\.\d+)?)\s?TB")


def _extract_capacity_gb(text: str) -> int | None:
    tb_m = _CAPACITY_TB_RE.search(text)
    if tb_m:
        return round(float(tb_m.group(1)) * 1024)
    gb_m = _CAPACITY_GB_RE.search(text)
    if gb_m:
        return int(gb_m.group(1))
    return None


class Command(BaseCommand):
    help = "새 파이프라인(OpenDB+다나와크롤러) 데이터로 PartStorage(SSD+HDD) 카탈로그를 통째로 새로 구성한다."

    def add_arguments(self, parser):
        parser.add_argument("--sql-file", required=True, help="full_export.sql 경로")
        parser.add_argument("--dry-run", action="store_true")

    def _load_one_category(self, sql, category, storage_type, stats, valid_pids):
        products = load_products_and_latest_prices(sql, category)
        specs = load_spec_summary(sql, category)
        self.stdout.write(f"[{storage_type}] 상품 {len(products)}건 / 상세스펙 {len(specs)}건 로드됨")

        for pid, product in products.items():
            name = product["name"]
            if any(kw in name for kw in _USED_KEYWORDS):
                stats["skipped_used"] += 1
                continue
            if any(kw in name for kw in _SERVER_KEYWORDS):
                stats["skipped_server"] += 1
                continue
            if any(kw in name for kw in _ACCESSORY_KEYWORDS) or _USB_BRIDGE_RE.search(name):
                stats["skipped_accessory"] += 1
                continue
            if product["price_krw"] is None:
                stats["skipped_no_price"] += 1
                continue

            spec = specs.get(pid, {"labeled": {}, "unlabeled": []})
            unlabeled_text = " ".join(spec["unlabeled"])

            capacity_gb = _extract_capacity_gb(unlabeled_text) or _extract_capacity_gb(product["option_name"])
            if not capacity_gb:
                stats["skipped_incomplete"] += 1
                continue

            interface = ""
            if storage_type == "SSD":
                if "M.2" in unlabeled_text or "NVMe" in unlabeled_text:
                    interface = "NVMe"
                elif "SATA" in unlabeled_text:
                    interface = "SATA"

            defaults = dict(
                name=name, manufacturer=product["manufacturer"], type=storage_type,
                interface=interface, capacity_gb=capacity_gb,
                price_krw=product["price_krw"], price_source="danawa_crawler_pipeline",
            )
            valid_pids.add(pid)
            if self.dry_run:
                if stats["created"] < 3:
                    self.stdout.write(f"  [미리보기:{storage_type}] {name} -> {defaults}")
                stats["created"] += 1
                continue

            _, was_created = PartStorage.objects.update_or_create(
                danawa_product_seq=pid, defaults=defaults,
            )
            stats["created"] += 1 if was_created else 0
            stats["updated"] += 0 if was_created else 1

    def handle(self, *args, **options):
        try:
            with open(options["sql_file"], encoding="utf-8") as f:
                sql = f.read()
        except FileNotFoundError:
            raise CommandError(f"파일을 찾을 수 없습니다: {options['sql_file']}")

        self.dry_run = options["dry_run"]
        stats = {
            "created": 0, "updated": 0, "skipped_used": 0, "skipped_server": 0,
            "skipped_accessory": 0, "skipped_no_price": 0, "skipped_incomplete": 0,
        }
        valid_pids = set()

        with transaction.atomic():
            self._load_one_category(sql, "ssd", "SSD", stats, valid_pids)
            self._load_one_category(sql, "hdd", "HDD", stats, valid_pids)

            # *** 신설(2026.07, 실사용자가 발견한 문제): 필터 키워드를 나중에
            # 추가해도(예: "케이블"), 이전 실행 때 이미 들어간 항목은
            # update_or_create가 건드리지 않아서 그대로 남아있었다 — "이번 실행에서
            # 조건을 통과한 것" 목록(valid_pids)에 없는, 이 파이프라인이 예전에
            # 만든 행은 지금은 필터에 안 맞는다는 뜻이므로 정리한다(과거 견적
            # 기록에서 참조 중이면 PROTECT로 안 지워지고 보존됨 — 안전). ***
            stale_qs = PartStorage.objects.filter(
                price_source="danawa_crawler_pipeline",
            ).exclude(danawa_product_seq__in=valid_pids).exclude(danawa_product_seq__isnull=True)
            # *** 확정(2026.07, 실사용자가 발견한 문제 - 재수정): 과거 견적 기록
            # 때문에 PROTECT로 삭제가 안 되는 항목은 그냥 놔두면 여전히 카탈로그에
            # "살아있는 상품"으로 남아서, 새 견적 생성 때 또 뽑힐 수 있다(실제로
            # 이 문제가 재현됐다 — 케이블이 계속 SSD로 뽑혔음). 지울 수 없으면
            # 대신 price_krw를 비워서 모든 신규 선택 쿼리(price_krw__isnull=False
            # 필터를 쓰는 곳 전부)에서 자동으로 후보 밖으로 밀려나게 한다 — 과거
            # 견적 기록 조회는 그대로 유지되면서, 새 견적엔 다시는 안 뽑힌다. ***
            pruned, pruned_protected, neutralized = 0, 0, 0
            if not self.dry_run:
                for part in list(stale_qs):
                    try:
                        part.delete()
                        pruned += 1
                    except ProtectedError:
                        pruned_protected += 1
                        part.price_krw = None
                        part.save(update_fields=["price_krw"])
                        neutralized += 1
            else:
                pruned = stale_qs.count()
                neutralized = 0

        self.stdout.write(self.style.SUCCESS(
            f"\n완료: 생성/대상 {stats['created']} / 갱신 {stats['updated']} / "
            f"중고제외 {stats['skipped_used']} / 서버용제외 {stats['skipped_server']} / "
            f"액세서리제외 {stats['skipped_accessory']} / "
            f"가격없음제외 {stats['skipped_no_price']} / 용량정보없음제외 {stats['skipped_incomplete']} / "
            f"더 이상 조건에 안 맞아 정리(prune)됨 {pruned}"
            + (f" / 과거 견적 기록 때문에 삭제 대신 가격 비움(신규 선택 제외) {neutralized}" if neutralized else "")
        ))
        if self.dry_run:
            self.stdout.write(self.style.WARNING("--dry-run 모드라 실제로 저장되지 않았습니다."))
