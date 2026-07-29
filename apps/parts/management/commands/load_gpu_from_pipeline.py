"""
[신설, 2026.07 실사용자 요청] 다나와 스크래핑(import_parts_from_danawa --category vga)을
완전히 대체한다. CPU와 같은 패턴 — 상세페이지 스크래퍼 + OpenDB 매칭(match_vga,
이번에 실사용자가 match_vga.py를 실행해서 새로 생겼다) MySQL 덤프를 읽어서
PartGPU 카탈로그를 통째로 새로 구성한다.

사용법:
    python manage.py load_gpu_from_pipeline --sql-file /path/to/full_export.sql [--dry-run]
"""
import re

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.parts.models import PartGPU
from apps.parts.services.pipeline_loader import (
    load_products_and_latest_prices, load_match, load_opendb, load_spec_summary,
)
from apps.parts.services.benchmark_estimate import estimate_gpu_score
from apps.parts.services.brand_series_helper import get_or_create_manufacturer, get_or_create_series

_USED_KEYWORDS = ("중고", "리퍼", "as문의", "박스훼손")
_MOBILE_KEYWORDS = ("Max-Q", "Mobile", "노트북", "모바일")

_LENGTH_RE = re.compile(r"([\d.]+)\s?mm")
_PSU_RE = re.compile(r"(\d+)\s?W\s?이상")
_ACTUAL_POWER_RE = re.compile(r"(\d+)\s?W")
_STREAM_RE = re.compile(r"(\d+)")
_CLOCK_MHZ_RE = re.compile(r"(\d+)\s?MHz")
_VRAM_RE = re.compile(r"(\d+)\s?GB")


def _detect_chipset_brand(name: str) -> str:
    if re.search(r"지포스|GeForce|NVIDIA", name, re.IGNORECASE):
        return "NVIDIA"
    if re.search(r"라데온|Radeon", name, re.IGNORECASE):
        return "AMD"
    if re.search(r"아크|Arc", name, re.IGNORECASE):
        return "Intel"
    return ""
_ACTUAL_POWER_TO_RECOMMENDED_PSU_MULTIPLIER = 2.2  # apps/builds/services/external.py와 동일 기준


class Command(BaseCommand):
    help = "새 파이프라인(OpenDB+다나와크롤러) 데이터로 PartGPU 카탈로그를 통째로 새로 구성한다."

    def add_arguments(self, parser):
        parser.add_argument("--sql-file", required=True, help="full_export.sql 경로")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        try:
            with open(options["sql_file"], encoding="utf-8") as f:
                sql = f.read()
        except FileNotFoundError:
            raise CommandError(f"파일을 찾을 수 없습니다: {options['sql_file']}")

        products = load_products_and_latest_prices(sql, "vga")
        matches = load_match(sql, "vga")
        opendb = load_opendb(sql, "opendb_gpu")
        specs = load_spec_summary(sql, "vga")
        self.stdout.write(
            f"상품 {len(products)}건 / 매칭 {len(matches)}건 / OpenDB 스펙 {len(opendb)}건 "
            f"/ 상세스펙 {len(specs)}건 로드됨"
        )

        created, updated, skipped_used, skipped_mobile, skipped_no_price, skipped_incomplete = 0, 0, 0, 0, 0, 0

        with transaction.atomic():
            for pid, product in products.items():
                name = product["name"]
                if any(kw in name for kw in _USED_KEYWORDS):
                    skipped_used += 1
                    continue
                if any(kw in name for kw in _MOBILE_KEYWORDS):
                    skipped_mobile += 1
                    continue
                if product["price_krw"] is None:
                    skipped_no_price += 1
                    continue

                spec = specs.get(pid, {"labeled": {}, "unlabeled": []})
                labeled = spec["labeled"]
                unlabeled_text = " ".join(spec["unlabeled"])

                length_m = _LENGTH_RE.search(labeled.get("가로(길이)", ""))
                length_mm = round(float(length_m.group(1))) if length_m else None

                # 파워: 다나와가 "OOOW 이상"을 직접 알려주면 그대로 쓰고, 없으면
                # 사용전력 실측치×2.2로 추정한다(apps/builds/services/external.py와 동일 정책).
                psu_m = _PSU_RE.search(unlabeled_text)
                recommended_psu_w = int(psu_m.group(1)) if psu_m else None
                if recommended_psu_w is None:
                    power_m = _ACTUAL_POWER_RE.search(labeled.get("사용전력", ""))
                    if power_m:
                        recommended_psu_w = round(int(power_m.group(1)) * _ACTUAL_POWER_TO_RECOMMENDED_PSU_MULTIPLIER)

                stream_m = _STREAM_RE.search(labeled.get("스트림 프로세서", ""))
                stream_count = int(stream_m.group(1)) if stream_m else None
                boost_m = _CLOCK_MHZ_RE.search(labeled.get("부스트클럭", ""))
                boost_clock_mhz = int(boost_m.group(1)) if boost_m else None
                vram_m = _VRAM_RE.search(name)
                vram_gb = int(vram_m.group(1)) if vram_m else None

                match = matches.get(pid)
                opendb_row = opendb.get(match["opendb_id"]) if match else None
                if opendb_row:
                    length_mm = length_mm or (round(float(opendb_row["length_mm"])) if opendb_row.get("length_mm") else None)
                    boost_clock_mhz = boost_clock_mhz or (
                        int(opendb_row["core_boost_clock"]) if opendb_row.get("core_boost_clock") else None
                    )
                    vram_gb = vram_gb or (round(float(opendb_row["memory_gb"])) if opendb_row.get("memory_gb") else None)
                    if stream_count is None:
                        core_count = opendb_row.get("_spec", {}).get("core_count")
                        stream_count = int(core_count) if core_count else None

                if not length_mm or not stream_count or not boost_clock_mhz:
                    # 트랙A 조건6(길이)에 필수인 length_mm, 벤치마크 추정에 필요한
                    # stream/clock이 없으면 이 GPU는 뺀다.
                    skipped_incomplete += 1
                    continue

                benchmark_score = estimate_gpu_score(stream_count, boost_clock_mhz, name)

                # *** 신설: GPU는 브랜드가 둘이다 — 칩셋 제조사(NVIDIA/AMD/Intel, 이름
                # 패턴으로 판별)와 보드 파트너(GIGABYTE/MSI 등, 다나와 원문 표기). ***
                chipset_brand = get_or_create_manufacturer(_detect_chipset_brand(name))
                board_partner = get_or_create_manufacturer(product["manufacturer"])
                series = None
                if opendb_row and opendb_row.get("series") and chipset_brand:
                    series = get_or_create_series(chipset_brand, "gpu", opendb_row["series"])

                defaults = dict(
                    name=name, manufacturer=product["manufacturer"],
                    chipset_brand=chipset_brand, board_partner=board_partner, series=series,
                    vram_gb=vram_gb, length_mm=length_mm, recommended_psu_w=recommended_psu_w,
                    benchmark_score=benchmark_score, benchmark_is_estimated=True,
                    stream_processor_count=stream_count, boost_clock_mhz=boost_clock_mhz,
                    is_mobile=False, price_krw=product["price_krw"], price_source="danawa_crawler_pipeline",
                )
                if options["dry_run"]:
                    if created < 5:
                        self.stdout.write(f"  [미리보기] {name} -> {defaults}")
                    created += 1
                    continue

                _, was_created = PartGPU.objects.update_or_create(
                    danawa_product_seq=pid, defaults=defaults,
                )
                created += 1 if was_created else 0
                updated += 0 if was_created else 1

        self.stdout.write(self.style.SUCCESS(
            f"\n완료: 생성/대상 {created} / 갱신 {updated} / 중고제외 {skipped_used} / "
            f"모바일제외 {skipped_mobile} / 가격없음제외 {skipped_no_price} / 필수데이터부족제외 {skipped_incomplete}"
        ))
        if options["dry_run"]:
            self.stdout.write(self.style.WARNING("--dry-run 모드라 실제로 저장되지 않았습니다."))
