"""
[신설, 2026.07] 척도 재보정 이전에 이미 저장된 "추정 점수"를 찾아서 새 공식으로
다시 계산하고, benchmark_is_estimated 플래그를 소급 적용한다.

*** 배경: 다나와 실측 시네벤치R23 점수(예: 9600X=16998)와, estimate_cpu_benchmark_scores
가 예전 공식으로 계산한 추정 점수(같은 9600X 스펙 기준 겨우 324)가 같은
benchmark_score 필드에 척도가 완전히 다른 채로 섞여 있었다(실사용자 발견).
benchmark_is_estimated 필드를 이번에 신설했지만, 이미 써버린 예전 값들에는
소급 적용이 안 돼 있어서 이 커맨드로 한 번 정리한다. ***

CPU: 실측 점수(다나와 시네벤치R23)는 사실상 항상 수천~수만 단위인 반면, 예전
추정 공식의 최댓값은 대략 1000 근처였다 — 그래서 "benchmark_score가 낮은 값"을
예전 추정치로 보는 휴리스틱을 쓴다(--cpu-threshold로 조정 가능).

GPU: 이 프로젝트는 실제 PassMark 데이터를 가져온 적이 없다(사용자가 스펙 추정
방식을 택함) — 그래서 GPU는 현재 benchmark_score가 있는 것 전부가 추정치라고
보고 일괄 재계산한다(임계값 필요 없음). 나중에 실제 PassMark를 가져오게 되면
이 가정이 깨지니 그때는 이 커맨드를 다시 손봐야 한다.

사용 예:
  python manage.py recalibrate_estimated_benchmarks --dry-run
  python manage.py recalibrate_estimated_benchmarks
"""
from django.core.management.base import BaseCommand

from apps.parts.models import PartCPU, PartGPU
from apps.parts.services.benchmark_estimate import (
    cpu_effective_cores, estimate_cpu_score, estimate_gpu_score,
)


class Command(BaseCommand):
    help = "척도 재보정 전에 저장된 추정 벤치마크 점수를 새 공식으로 재계산하고 태깅한다."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument(
            "--cpu-threshold", type=int, default=3000,
            help="이 값 미만인 CPU benchmark_score는 예전 추정치로 간주한다(기본 3000)",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        cpu_threshold = options["cpu_threshold"]

        # --- CPU: 임계값 미만인 것만 "예전 추정치"로 간주 ---
        cpu_candidates = PartCPU.objects.filter(
            benchmark_score__isnull=False, benchmark_score__lt=cpu_threshold,
            boost_clock_ghz__isnull=False,
        ).exclude(socket="")
        cpu_updated = 0
        for cpu in cpu_candidates:
            effective = cpu_effective_cores(cpu.cores, cpu.p_cores, cpu.e_cores)
            if effective is None:
                continue
            new_score = estimate_cpu_score(effective, cpu.boost_clock_ghz, cpu.socket)
            self.stdout.write(f"  [CPU] {cpu.name}: {cpu.benchmark_score} -> {new_score} {'(dry-run)' if dry_run else ''}")
            if not dry_run:
                cpu.benchmark_score = new_score
                cpu.benchmark_is_estimated = True
                cpu.save(update_fields=["benchmark_score", "benchmark_is_estimated"])
            cpu_updated += 1

        # --- GPU: 지금까지 benchmark_score가 있는 건 전부 추정치라고 간주(PassMark 안 씀) ---
        gpu_candidates = PartGPU.objects.filter(
            benchmark_score__isnull=False, stream_processor_count__isnull=False, boost_clock_mhz__isnull=False,
        )
        gpu_updated = 0
        for gpu in gpu_candidates:
            new_score = estimate_gpu_score(gpu.stream_processor_count, gpu.boost_clock_mhz, gpu.name)
            self.stdout.write(f"  [GPU] {gpu.name}: {gpu.benchmark_score} -> {new_score} {'(dry-run)' if dry_run else ''}")
            if not dry_run:
                gpu.benchmark_score = new_score
                gpu.benchmark_is_estimated = True
                gpu.save(update_fields=["benchmark_score", "benchmark_is_estimated"])
            gpu_updated += 1

        self.stdout.write(self.style.SUCCESS(
            f"\nCPU {cpu_updated}개, GPU {gpu_updated}개 {'재계산 예정' if dry_run else '재계산 및 태깅 완료'}"
        ))
