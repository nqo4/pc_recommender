"""
[신설, 2026.07 실사용자 제공 OpenDB 연동]

다나와 스크래핑만으로는 얻을 수 없는 L3 캐시·마이크로아키텍처 데이터를,
실사용자가 별도로 준비한 OpenDB(buildcores류 오픈 부품 스펙 DB) MySQL
덤프에서 가져와 기존 PartCPU 카탈로그에 채워 넣는다.

매칭 방식: danawa_product_seq(우리 카탈로그가 이미 저장하고 있는 다나와
실제 상품번호) == match_cpu.danawa_product_id — 둘 다 다나와 사이트의
진짜 상품코드라서 이름 유사도 매칭보다 훨씬 정확하다. match_confidence가
high/medium인 것만 채택한다(low/none은 신뢰 안 함 — view_cpu.sql에 명시된
원래 정책과 동일).

사용법:
    python manage.py enrich_cpu_from_opendb \
        --opendb-sql /path/to/opendb_load.sql \
        --match-sql /path/to/match_cpu_insert.sql \
        [--dry-run]

opendb_load.sql은 opendb_cpu 테이블(CREATE+INSERT)을 담고 있고,
match_cpu_insert.sql은 danawa_product_id <-> opendb_id 매칭 결과를 담고 있다
(둘 다 실사용자가 제공한 파일 — apps/parts/services/mysql_dump_parser.py로 파싱).
"""
import json

from django.core.management.base import BaseCommand, CommandError

from apps.parts.models import PartCPU
from apps.parts.services.mysql_dump_parser import extract_create_table_columns, extract_insert_rows


class Command(BaseCommand):
    help = "OpenDB MySQL 덤프에서 L3 캐시/마이크로아키텍처를 뽑아 PartCPU에 채워 넣는다."

    def add_arguments(self, parser):
        parser.add_argument("--opendb-sql", required=True, help="opendb_load.sql 경로")
        parser.add_argument("--match-sql", required=True, help="match_cpu_insert.sql 경로")
        parser.add_argument("--dry-run", action="store_true", help="실제로 저장하지 않고 결과만 미리 본다")

    def handle(self, *args, **options):
        try:
            with open(options["opendb_sql"], encoding="utf-8") as f:
                opendb_sql = f.read()
        except FileNotFoundError:
            raise CommandError(f"파일을 찾을 수 없습니다: {options['opendb_sql']}")
        try:
            with open(options["match_sql"], encoding="utf-8") as f:
                match_sql = f.read()
        except FileNotFoundError:
            raise CommandError(f"파일을 찾을 수 없습니다: {options['match_sql']}")

        opendb_cols = extract_create_table_columns(opendb_sql, "opendb_cpu")
        if not opendb_cols:
            raise CommandError("opendb_load.sql 안에서 opendb_cpu 테이블 정의를 못 찾았습니다.")
        opendb_rows = {row["opendb_id"]: row for row in extract_insert_rows(opendb_sql, "opendb_cpu", opendb_cols)}
        self.stdout.write(f"OpenDB CPU 스펙 {len(opendb_rows)}건 로드됨")

        match_cols = ["danawa_product_id", "opendb_id", "match_confidence", "match_method", "match_score"]
        match_rows = list(extract_insert_rows(match_sql, "match_cpu", match_cols))
        self.stdout.write(f"매칭 결과 {len(match_rows)}건 로드됨")

        updated, skipped_no_seq, skipped_low_confidence, skipped_no_l3 = 0, 0, 0, 0
        for match in match_rows:
            if match["match_confidence"] not in ("high", "medium"):
                skipped_low_confidence += 1
                continue
            opendb_row = opendb_rows.get(match["opendb_id"])
            if not opendb_row:
                continue

            danawa_seq = int(match["danawa_product_id"])
            cpu = PartCPU.objects.filter(danawa_product_seq=danawa_seq).first()
            if not cpu:
                skipped_no_seq += 1
                continue

            try:
                spec = json.loads(opendb_row.get("raw_json") or "{}")
            except json.JSONDecodeError:
                spec = {}
            l3 = spec.get("cache", {}).get("l3")
            microarch = opendb_row.get("microarchitecture") or spec.get("microarchitecture") or ""

            if l3 is None and not microarch:
                skipped_no_l3 += 1
                continue

            if not options["dry_run"]:
                cpu.l3_cache_mb = float(l3) if l3 is not None else cpu.l3_cache_mb
                cpu.microarchitecture = microarch or cpu.microarchitecture
                cpu.opendb_match_confidence = match["match_confidence"]
                cpu.save(update_fields=["l3_cache_mb", "microarchitecture", "opendb_match_confidence"])
            updated += 1
            if updated <= 5 or options["dry_run"]:
                self.stdout.write(f"  [{'미리보기' if options['dry_run'] else '갱신'}] {cpu.name} -> L3={l3}MB, {microarch}")

        self.stdout.write(self.style.SUCCESS(
            f"\n완료: 갱신 {updated} / 카탈로그에 없는 상품(danawa_product_seq 불일치) {skipped_no_seq} "
            f"/ 신뢰도 낮아 제외 {skipped_low_confidence} / L3·아키텍처 데이터 없음 {skipped_no_l3}"
        ))
        if options["dry_run"]:
            self.stdout.write(self.style.WARNING("--dry-run 모드라 실제로 저장되지 않았습니다."))
