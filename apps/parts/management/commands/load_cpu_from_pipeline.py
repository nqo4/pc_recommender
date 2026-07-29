"""
[신설, 2026.07 실사용자 요청] 다나와 스크래핑(import_parts_from_danawa --category cpu)을
완전히 대체한다. 실사용자가 별도로 준비한 파이프라인(Danawa-Crawler + 상세페이지
스크래퍼 + OpenDB 매칭) MySQL 덤프 하나를 읽어서 PartCPU 카탈로그를 통째로 새로
구성한다.

*** 확정(2026.07): 상세페이지 스크래퍼가 최신 CPU에 대해서는 실제 시네벤치R23
점수(싱글/멀티)까지 긁어온다는 게 확인됐다 — 있으면 이걸 실측 benchmark_score로
쓰고(benchmark_is_estimated=False), 없는 구형 CPU만 기존 추정 공식으로 채운다. ***

사용법:
    python manage.py load_cpu_from_pipeline --sql-file /path/to/full_export.sql [--dry-run]
"""
import re

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.parts.models import PartCPU
from apps.parts.services.pipeline_loader import (
    load_products_and_latest_prices, load_match, load_opendb, load_spec_summary,
)
from apps.parts.services.benchmark_estimate import estimate_cpu_score
from apps.parts.services.brand_series_helper import get_or_create_manufacturer, get_or_create_series

_USED_KEYWORDS = ("중고", "리퍼", "as문의", "박스훼손")
_SERVER_KEYWORDS = ("EPYC", "Xeon", "제온", "스레드리퍼", "Threadripper", "서버용")

_CORE_RE = re.compile(r"(\d+)코어")
_THREAD_RE = re.compile(r"(\d+)스레드")
_SOCKET_RE = re.compile(r"소켓\s?([A-Za-z0-9\-\+]+)")
_CLOCK_RE = re.compile(r"([\d.]+)\s?GHz")


def _normalize_pipeline_socket(raw_socket: str) -> str:
    """
    '소켓775'/'소켓1151'처럼 인텔은 숫자만 있고, '소켓AM5'/'소켓TR4'처럼 AMD는
    이미 규격명이 붙어있다 — 인텔은 숫자로 시작할 때(순수 숫자 또는 OpenDB의
    "1151v2" 같은 버전 접미사 포함) "LGA " 접두어를 붙이고(기존 카탈로그·
    normalize_socket_names 커맨드가 쓰는 "LGA 1700" 표기와 맞춤), AMD류(AM4/AM5/
    TR4 등, 문자로 시작)는 그대로 둔다.
    """
    if not raw_socket:
        return ""
    raw_socket = raw_socket.strip()
    if raw_socket[0].isdigit():
        return f"LGA {raw_socket}"
    return raw_socket


class Command(BaseCommand):
    help = "새 파이프라인(OpenDB+다나와크롤러) 데이터로 PartCPU 카탈로그를 통째로 새로 구성한다."

    def add_arguments(self, parser):
        parser.add_argument("--sql-file", required=True, help="full_export.sql 경로")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        try:
            with open(options["sql_file"], encoding="utf-8") as f:
                sql = f.read()
        except FileNotFoundError:
            raise CommandError(f"파일을 찾을 수 없습니다: {options['sql_file']}")

        products = load_products_and_latest_prices(sql, "cpu")
        matches = load_match(sql, "cpu")
        opendb = load_opendb(sql, "opendb_cpu")
        specs = load_spec_summary(sql, "cpu")
        self.stdout.write(
            f"상품 {len(products)}건 / 매칭 {len(matches)}건 / OpenDB 스펙 {len(opendb)}건 "
            f"/ 상세스펙 {len(specs)}건 로드됨"
        )

        created, updated, skipped_used, skipped_server, skipped_no_price, real_benchmark = 0, 0, 0, 0, 0, 0

        with transaction.atomic():
            for pid, product in products.items():
                name = product["name"]
                if any(kw in name for kw in _USED_KEYWORDS):
                    skipped_used += 1
                    continue
                if any(kw in name for kw in _SERVER_KEYWORDS):
                    skipped_server += 1
                    continue
                if product["price_krw"] is None:
                    skipped_no_price += 1
                    continue

                spec = specs.get(pid, {"labeled": {}, "unlabeled": []})
                labeled = spec["labeled"]
                unlabeled_text = " ".join(spec["unlabeled"])

                socket = ""
                m = _SOCKET_RE.search(unlabeled_text)
                if m:
                    socket = _normalize_pipeline_socket(m.group(1))
                cores_m = _CORE_RE.search(unlabeled_text)
                cores = int(cores_m.group(1)) if cores_m else None
                threads_m = _THREAD_RE.search(unlabeled_text)
                threads = int(threads_m.group(1)) if threads_m else None
                base_clock_m = _CLOCK_RE.search(labeled.get("기본 클럭", ""))
                base_clock = float(base_clock_m.group(1)) if base_clock_m else None
                boost_clock_m = _CLOCK_RE.search(labeled.get("최대 클럭", ""))
                boost_clock = float(boost_clock_m.group(1)) if boost_clock_m else None

                l3_text = labeled.get("L3 캐시", "")
                l3_m = re.search(r"([\d.]+)\s?MB", l3_text)
                l3_cache = float(l3_m.group(1)) if l3_m else None

                match = matches.get(pid)
                opendb_row = opendb.get(match["opendb_id"]) if match else None
                microarch = ""
                if opendb_row:
                    socket = socket or _normalize_pipeline_socket(opendb_row.get("socket") or "")
                    cores = cores or (int(opendb_row["cores_total"]) if opendb_row.get("cores_total") else None)
                    threads = threads or (int(opendb_row["threads"]) if opendb_row.get("threads") else None)
                    base_clock = base_clock or (float(opendb_row["base_clock"]) if opendb_row.get("base_clock") else None)
                    boost_clock = boost_clock or (float(opendb_row["boost_clock"]) if opendb_row.get("boost_clock") else base_clock)
                    microarch = opendb_row.get("microarchitecture") or ""
                    if l3_cache is None:
                        l3_opendb = opendb_row.get("_spec", {}).get("cache", {}).get("l3")
                        l3_cache = float(l3_opendb) if l3_opendb is not None else None
                boost_clock = boost_clock or base_clock

                if not socket or not cores or not boost_clock:
                    # 트랙A 소켓 매칭(조건1)에 필수인 값들이 없으면 이 CPU는 카탈로그에서 뺀다
                    # (호환성 판단 자체가 불가능한 상품).
                    continue

                # *** 실측 시네벤치R23(멀티) 점수가 있으면 그걸 그대로 쓰고, 없으면(주로
                # 구형 CPU) 기존 추정 공식으로 채운다. ***
                cinebench_text = labeled.get("시네벤치R23(멀티)", "")
                cinebench_m = re.match(r"([\d,]+)", cinebench_text)
                if cinebench_m:
                    benchmark_score = int(cinebench_m.group(1).replace(",", ""))
                    is_estimated = False
                    real_benchmark += 1
                else:
                    benchmark_score = estimate_cpu_score(cores, boost_clock, socket)
                    is_estimated = True

                # *** 신설: 브랜드는 다나와 원문 표기(product["manufacturer"])로
                # get_or_create, 시리즈는 OpenDB가 이미 분리해둔 series 컬럼을
                # 신뢰도 있는 매칭이 된 경우에만 쓴다(상품명 정규식 추출은 브랜드마다
                # 표기가 달라 오분류 위험이 큼). ***
                brand = get_or_create_manufacturer(product["manufacturer"])
                series = None
                if opendb_row and opendb_row.get("series") and brand:
                    series = get_or_create_series(brand, "cpu", opendb_row["series"])

                defaults = dict(
                    name=name, manufacturer=product["manufacturer"], brand=brand, series=series, socket=socket,
                    cores=cores, threads=threads,
                    base_clock_ghz=base_clock, boost_clock_ghz=boost_clock,
                    benchmark_score=benchmark_score, benchmark_is_estimated=is_estimated,
                    l3_cache_mb=l3_cache, microarchitecture=microarch,
                    opendb_match_confidence=match["confidence"] if match else "",
                    price_krw=product["price_krw"], price_source="danawa_crawler_pipeline",
                    is_mobile=False,
                )
                if options["dry_run"]:
                    if created < 5:
                        self.stdout.write(f"  [미리보기] {name} -> {defaults}")
                    created += 1
                    continue

                _, was_created = PartCPU.objects.update_or_create(
                    danawa_product_seq=pid, defaults=defaults,
                )
                created += 1 if was_created else 0
                updated += 0 if was_created else 1

        self.stdout.write(self.style.SUCCESS(
            f"\n완료: 생성/대상 {created} / 갱신 {updated} / 중고제외 {skipped_used} / "
            f"서버용제외 {skipped_server} / 가격없음제외 {skipped_no_price} / "
            f"실측 시네벤치 적용 {real_benchmark}건"
        ))
        if options["dry_run"]:
            self.stdout.write(self.style.WARNING("--dry-run 모드라 실제로 저장되지 않았습니다."))
