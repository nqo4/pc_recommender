"""
게임 제목으로 검색해서, 매칭되는 Game row와 그 GameRequirement(최소/추천 사양의
매칭된 CPU/GPU 및 벤치마크 점수)를 그대로 출력한다. 다중 게임 견적에서 "최댓값
선택"이 실제로 어떤 데이터를 놓고 비교하는지 확인할 때 쓴다.

사용 예:
  python manage.py check_game_requirements "ELDEN RING"
  python manage.py check_game_requirements "BATTLEGROUNDS"
"""
from django.core.management.base import BaseCommand

from apps.games.models import Game, GameRequirement


class Command(BaseCommand):
    help = "게임명으로 검색해 Game row와 GameRequirement(매칭된 CPU/GPU, 벤치마크 점수)를 출력한다."

    def add_arguments(self, parser):
        parser.add_argument("title_query", type=str)

    def handle(self, *args, **options):
        query = options["title_query"]
        games = Game.objects.filter(title__icontains=query)
        self.stdout.write(f"검색어: {query!r} -> 매칭된 Game row {games.count()}개")

        for g in games:
            self.stdout.write(f"\n[Game id={g.id}] title={g.title!r} steam_app_id={g.steam_app_id}")
            reqs = GameRequirement.objects.filter(game=g).select_related("matched_cpu", "matched_gpu")
            if not reqs.exists():
                self.stdout.write("  (GameRequirement 없음)")
                continue
            for r in reqs:
                cpu_name = r.matched_cpu.name if r.matched_cpu else None
                cpu_score = r.matched_cpu.benchmark_score if r.matched_cpu else None
                gpu_name = r.matched_gpu.name if r.matched_gpu else None
                gpu_score = r.matched_gpu.benchmark_score if r.matched_gpu else None
                self.stdout.write(
                    f"  tier={r.spec_tier} | CPU={cpu_name!r}(score={cpu_score}) | "
                    f"GPU={gpu_name!r}(score={gpu_score}) | expires_at={r.expires_at}"
                )
                self.stdout.write(f"    Steam 원문 CPU: {r.cpu_text_raw!r}")
                self.stdout.write(f"    Steam 원문 GPU: {r.gpu_text_raw!r}")
                self.stdout.write(f"    match_confidence={r.match_confidence} | match_status={r.match_status}")
