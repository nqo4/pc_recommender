"""
[신설] PassMark 등 실제 벤치마크 점수가 없는 GPU(특히 RTX 50 시리즈처럼 너무 최신이라
PassMark 무료/구형 아카이브에 아예 없는 카드)를 위해, 다나와 목록에서 받아온
스펙(스트림 프로세서 수 × 부스트클럭)으로 "추정 점수"를 계산해 채운다.

*** 정확도에 대한 중요한 한계 ***
이 점수는 실제 벤치마크가 아니라 스펙 기반 어림값이다. 세대별 배율 등 계산식
자체는 apps/parts/services/benchmark_estimate.py에 있다(스크립트 파일 상단
주석에 한계 설명이 자세히 있음) — 이 모듈은 apps/builds/services/steam.py의
게임 요구사양 대체매칭에서도 똑같이 재사용되므로, 계산식을 고치려면 거기서
고쳐야 두 군데가 같이 반영된다.

기존 benchmark_score가 있는 GPU(예: import_benchmark_scores로 이미 채운 것)는
절대 덮어쓰지 않는다 — --overwrite-existing을 명시해야 한다.

사용 예:
  python manage.py estimate_gpu_benchmark_scores --dry-run
  python manage.py estimate_gpu_benchmark_scores
"""
from django.core.management.base import BaseCommand

from apps.parts.models import PartGPU
from apps.parts.services.benchmark_estimate import estimate_gpu_score, gpu_generation_multiplier


class Command(BaseCommand):
    help = "다나와 스펙(스트림프로세서×부스트클럭)으로 GPU benchmark_score 추정치를 채운다."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument(
            "--overwrite-existing", action="store_true",
            help="이미 benchmark_score가 있는 GPU도 덮어쓴다(기본은 비어있는 것만 채움)",
        )

    def handle(self, *args, **options):
        queryset = PartGPU.objects.all() if options["overwrite_existing"] else PartGPU.objects.filter(benchmark_score__isnull=True)
        candidates = queryset.exclude(stream_processor_count__isnull=True).exclude(boost_clock_mhz__isnull=True)

        skipped_no_spec = queryset.count() - candidates.count()
        if skipped_no_spec:
            self.stdout.write(self.style.WARNING(
                f"스트림프로세서/부스트클럭 정보가 없어 추정 불가능한 GPU {skipped_no_spec}개는 건너뜁니다."
            ))

        updated = 0
        for gpu in candidates:
            score = estimate_gpu_score(gpu.stream_processor_count, gpu.boost_clock_mhz, gpu.name)
            multiplier = gpu_generation_multiplier(gpu.name)
            self.stdout.write(
                f"  {gpu.name} -> 스트림프로세서{gpu.stream_processor_count} × "
                f"클럭{gpu.boost_clock_mhz}MHz × 세대배율{multiplier} = 추정점수 {score} "
                f"{'(dry-run)' if options['dry_run'] else ''}"
            )
            if not options["dry_run"]:
                gpu.benchmark_score = score
                gpu.benchmark_is_estimated = True
                gpu.save(update_fields=["benchmark_score", "benchmark_is_estimated"])
            updated += 1

        self.stdout.write(self.style.SUCCESS(f"\nGPU 추정 점수 {'계산' if options['dry_run'] else '저장'}: {updated}개"))
