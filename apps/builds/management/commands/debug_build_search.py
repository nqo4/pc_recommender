"""
[신설] "견적 생성" 버튼이 "생성 중..."에서 안 멈추는지 확인하는 진단 커맨드.
BuildCreateView와 정확히 같은 순서(게임 요구사양 병합 → target_cpu/gpu 결정 →
최소 견적 탐색 → 예산 내 최대 견적 탐색)를 그대로 밟으면서 각 단계 소요 시간과
탐색 진단(diagnostics)을 출력한다.

사용 예:
  python manage.py debug_build_search "PUBG" --budget 2000000
"""
import time

from django.core.management.base import BaseCommand, CommandError

from apps.games.models import Game, GameRequirement
from apps.parts.models import PartCPU, PartGPU
from apps.builds.views import _merge_target_requirements, _best_combo_for, _budget_max_combo_for, _select_storage_combo


class Command(BaseCommand):
    help = "견적 생성 탐색(최소/최대 견적)의 각 단계 소요 시간을 실측한다."

    def add_arguments(self, parser):
        parser.add_argument("query", type=str, help="게임 제목(DB에 이미 있는 게임)")
        parser.add_argument("--budget", type=int, default=2000000)
        parser.add_argument("--placement", type=str, default="상관없음")
        parser.add_argument("--rgb", type=str, default="상관없음")
        parser.add_argument("--cooling", type=str, default="공랭")

    def handle(self, *args, **options):
        query = options["query"]
        budget = options["budget"]

        game = Game.objects.filter(title__icontains=query).first()
        if not game:
            raise CommandError(f"DB에서 '{query}'를 찾지 못했습니다.")
        self.stdout.write(f"게임: {game.title}")

        gr = GameRequirement.objects.filter(
            game=game, spec_tier="recommended", matched_cpu__isnull=False, matched_gpu__isnull=False,
        ).first()
        if not gr:
            raise CommandError("matched_cpu/matched_gpu가 없습니다 — debug_game_match로 먼저 확인하세요.")
        self.stdout.write(f"matched_cpu: {gr.matched_cpu.name} (점수 {gr.matched_cpu.benchmark_score})")
        self.stdout.write(f"matched_gpu: {gr.matched_gpu.name} (점수 {gr.matched_gpu.benchmark_score})")

        cpu_score, gpu_score, ram_gb_required, ssd_gb_required, hdd_gb_required = _merge_target_requirements([game], [])
        self.stdout.write(f"\n요구 CPU 점수: {cpu_score} / GPU 점수: {gpu_score} / RAM {ram_gb_required}GB 이상")

        target_cpu = PartCPU.objects.filter(benchmark_score__gte=cpu_score, is_mobile=False).order_by("benchmark_score").first()
        target_gpu = PartGPU.objects.filter(benchmark_score__gte=gpu_score, is_mobile=False).order_by("benchmark_score").first()
        if not target_cpu or not target_gpu:
            raise CommandError("요구 성능을 만족하는 CPU/GPU가 카탈로그에 없습니다.")
        self.stdout.write(f"target_cpu: {target_cpu.name} / target_gpu: {target_gpu.name}")

        self.stdout.write("\n① 최소 견적 탐색 중...")
        t0 = time.time()
        best, diag = _best_combo_for(target_cpu, target_gpu, options["cooling"], options["placement"], options["rgb"], ram_gb_required=ram_gb_required)
        t1 = time.time()
        self.stdout.write(f"   소요 시간: {t1 - t0:.2f}초")
        self.stdout.write(f"   결과: {best.total_price_krw if best else None}")
        self.stdout.write(f"   진단: {diag}")
        if not best:
            return

        self.stdout.write("\n② 저장장치 선택 중...")
        t0 = time.time()
        ssd, hdd = _select_storage_combo(ssd_gb_required, hdd_gb_required)
        t1 = time.time()
        self.stdout.write(f"   소요 시간: {t1 - t0:.2f}초 / SSD: {ssd.name if ssd else None} / HDD: {hdd.name if hdd else None}")
        storage_price = ((ssd.price_krw or 0) if ssd else 0) + ((hdd.price_krw or 0) if hdd else 0)

        self.stdout.write(f"\n③ 예산 내 최대 견적 탐색 중(예산 {budget:,}원)...")
        t0 = time.time()
        budget_max, diag2 = _budget_max_combo_for(
            target_cpu, target_gpu, options["cooling"], options["placement"], options["rgb"],
            budget_krw=budget, storage_price_krw=storage_price, ram_gb_required=ram_gb_required,
        )
        t1 = time.time()
        self.stdout.write(f"   소요 시간: {t1 - t0:.2f}초")
        self.stdout.write(f"   결과: {budget_max.total_price_krw if budget_max else None}")
        self.stdout.write(f"   진단: {diag2}")

        self.stdout.write(self.style.SUCCESS("\n전체 완료."))
