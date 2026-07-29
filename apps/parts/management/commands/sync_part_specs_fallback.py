"""
[v3.0] BuildCores OpenDB(주 소스, sync_buildcores_opendb)가 매칭하지 못한
부품에 한해, 다나와 상세페이지(보완) → MediaWiki(최후 보조) 순으로 스펙을
채운다. 근거: 기획서 기능4, SIR-004.

*** 중요: 다나와 상세페이지 스펙 파싱은 이 개발 환경에서 검증하지 못한
best-effort 코드다(apps/builds/services/external.py 상단 경고 참고).
--dry-run으로 먼저 결과를 사람이 확인하고 실제 반영할 것을 강력히 권장한다. ***

선택 기준: spec_source가 "buildcores"가 아닌(=아직 신뢰 가능한 주 소스로
채워지지 않은) 부품만 대상으로 한다. gpu/case/psu/cooler만 지원한다
(cpu/motherboard/ram은 BuildCores 커버리지가 상대적으로 넓고, 특히 CPU는
모델 접미사 오매칭 위험이 커서 이번 범위에서는 제외 — 기존 확정 사항 유지).

사용 예:
  python manage.py sync_part_specs_fallback --category gpu --dry-run
  python manage.py sync_part_specs_fallback --category gpu,case,psu,cooler
"""
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.builds.services.external import fetch_spec_with_fallback
from apps.parts.models import PartGPU, PartCase, PartPSU, PartCooler

_CATEGORY_MODELS = {
    "gpu": PartGPU, "case": PartCase, "psu": PartPSU, "cooler": PartCooler,
}


class Command(BaseCommand):
    help = "BuildCores가 매칭 못한 부품의 스펙을 다나와(보완)/MediaWiki(최후 보조)로 채운다."

    def add_arguments(self, parser):
        parser.add_argument(
            "--category", type=str, default="gpu,case,psu,cooler",
            help="쉼표로 구분(지원: gpu, case, psu, cooler)",
        )
        parser.add_argument("--dry-run", action="store_true", help="저장하지 않고 결과만 출력")
        parser.add_argument("--limit", type=int, default=None, help="테스트용으로 처리 개수를 제한")

    def handle(self, *args, **options):
        categories = [c.strip().lower() for c in options["category"].split(",") if c.strip()]
        dry_run = options["dry_run"]

        for category in categories:
            model = _CATEGORY_MODELS.get(category)
            if not model:
                self.stdout.write(self.style.WARNING(f"지원하지 않는 카테고리: {category} (gpu/case/psu/cooler만 가능)"))
                continue
            self._process_category(category, model, dry_run, options["limit"])

    def _process_category(self, category, model, dry_run, limit):
        self.stdout.write(f"\n=== {category.upper()} ===")
        qs = model.objects.exclude(spec_source="buildcores")
        if limit:
            qs = qs[:limit]

        danawa_hits = mediawiki_hits = misses = 0
        for part in qs:
            spec, source = fetch_spec_with_fallback(part.name, category)
            if not spec:
                misses += 1
                continue

            if source == "danawa":
                danawa_hits += 1
                self.stdout.write(f"  [다나와] {part.name} -> {spec} {'(dry-run)' if dry_run else ''}")
                if not dry_run:
                    update_fields = ["spec_source", "updated_at"]
                    for field_name, value in spec.items():
                        setattr(part, field_name, value)
                        update_fields.append(field_name)
                    part.spec_source = "danawa"
                    part.save(update_fields=list(set(update_fields)))
            elif source == "mediawiki":
                mediawiki_hits += 1
                # 구조화된 수치가 아니라 참고 텍스트이므로 필드를 자동으로 채우지 않는다.
                # 사람이 확인할 수 있도록 로그로만 남긴다(수동 검수 대상).
                self.stdout.write(self.style.WARNING(
                    f"  [MediaWiki 참고, 수동검수 필요] {part.name}: {spec.get('reference_text', '')[:100]}..."
                ))

        self.stdout.write(self.style.SUCCESS(
            f"{category.upper()}: 다나와 보완 {danawa_hits} / MediaWiki 참고(수동검수) {mediawiki_hits} / 실패 {misses}"
        ))
