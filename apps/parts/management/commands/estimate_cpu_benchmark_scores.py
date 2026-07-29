"""
[신설] GPU와 같은 이유(estimate_gpu_benchmark_scores 참고) — PassMark/시네벤치 등
실제 벤치마크 점수가 없는 CPU를 위해, 다나와 스펙(코어 수 × 클럭)으로 "추정 점수"를
계산해 채운다. 게임 요구사양 매칭의 대체매칭(apps/builds/services/steam.py)도
이제 이 추정치를 그대로 재사용한다 — 계산식은 apps/parts/services/benchmark_estimate.py
에 있고, 정확도 한계(인텔 P/E 하이브리드 보정, 세대배율이 실측 아닌 손짐작 값이라는 점
등)도 그 파일에 설명해뒀다.

기존 benchmark_score가 있는 CPU는 절대 덮어쓰지 않는다 — --overwrite-existing을
명시해야 한다.

사용 예:
  python manage.py estimate_cpu_benchmark_scores --dry-run
  python manage.py estimate_cpu_benchmark_scores
"""
from django.core.management.base import BaseCommand

from apps.parts.models import PartCPU
from apps.parts.services.benchmark_estimate import (
    cpu_effective_cores, cpu_generation_multiplier, estimate_cpu_score,
)


class Command(BaseCommand):
    help = "다나와 스펙(코어 수 × 클럭, P/E 가중 보정)으로 CPU benchmark_score 추정치를 채운다."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument(
            "--overwrite-existing", action="store_true",
            help="이미 benchmark_score가 있는 CPU도 덮어쓴다(기본은 비어있는 것만 채움)",
        )

    def handle(self, *args, **options):
        queryset = PartCPU.objects.all() if options["overwrite_existing"] else PartCPU.objects.filter(benchmark_score__isnull=True)
        candidates = queryset.exclude(boost_clock_ghz__isnull=True).exclude(socket="")

        skipped = queryset.count() - candidates.count()
        if skipped:
            self.stdout.write(self.style.WARNING(
                f"클럭/소켓 정보가 없어 추정 불가능한 CPU {skipped}개는 건너뜁니다."
            ))

        updated = 0
        for cpu in candidates:
            effective = cpu_effective_cores(cpu.cores, cpu.p_cores, cpu.e_cores)
            if effective is None:
                continue
            score = estimate_cpu_score(effective, cpu.boost_clock_ghz, cpu.socket)
            multiplier = cpu_generation_multiplier(cpu.socket)
            core_desc = (
                f"P{cpu.p_cores}+E{cpu.e_cores}(유효 {effective:.1f})" if cpu.p_cores is not None
                else f"{cpu.cores}코어"
            )
            self.stdout.write(
                f"  {cpu.name} -> {core_desc} × 클럭{cpu.boost_clock_ghz}GHz × "
                f"소켓배율{multiplier}({cpu.socket}) = 추정점수 {score} "
                f"{'(dry-run)' if options['dry_run'] else ''}"
            )
            if not options["dry_run"]:
                cpu.benchmark_score = score
                cpu.benchmark_is_estimated = True
                cpu.save(update_fields=["benchmark_score", "benchmark_is_estimated"])
            updated += 1

        self.stdout.write(self.style.SUCCESS(f"\nCPU 추정 점수 {'계산' if options['dry_run'] else '저장'}: {updated}개"))
