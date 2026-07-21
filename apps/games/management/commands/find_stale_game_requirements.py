"""
비정상적으로 낮은 벤치마크 점수(옛날 소규모 seed 데이터 시절의 매칭이 남아있는 것으로
추정)를 가진 GameRequirement를 찾는다. PassMark 실제 점수는 보통 수천~수만 단위라서,
그보다 훨씬 낮은 값은 요즘 카탈로그(609개, 실제 PassMark 점수) 기준으로 다시 매칭이
안 된 것일 가능성이 높다.

사용 예:
  python manage.py find_stale_game_requirements                # 목록만 출력
  python manage.py find_stale_game_requirements --threshold 500  # 임계값 직접 지정
  python manage.py find_stale_game_requirements --resync         # 찾은 것들을 그 자리에서 강제 재매칭
"""
from django.core.management.base import BaseCommand

from apps.games.models import Game, GameRequirement
from apps.builds.services.steam import sync_game_requirements

DEFAULT_THRESHOLD = 1000  # 이 밑이면 "옛날 seed 스케일(100~210)"로 의심


class Command(BaseCommand):
    help = "비정상적으로 낮은 벤치마크 점수로 매칭된 GameRequirement(오래된 seed 데이터 잔재로 추정)를 찾는다."

    def add_arguments(self, parser):
        parser.add_argument("--threshold", type=int, default=DEFAULT_THRESHOLD, help=f"이 점수 미만이면 의심(기본 {DEFAULT_THRESHOLD})")
        parser.add_argument("--resync", action="store_true", help="찾은 게임들을 그 자리에서 강제로 재매칭(sync_game_requirements force=True)")

    def handle(self, *args, **options):
        threshold = options["threshold"]
        reqs = GameRequirement.objects.filter(
            matched_cpu__isnull=False, matched_gpu__isnull=False,
        ).select_related("game", "matched_cpu", "matched_gpu")

        suspicious_game_ids = set()
        for r in reqs:
            cpu_score = r.matched_cpu.benchmark_score or 0
            gpu_score = r.matched_gpu.benchmark_score or 0
            if cpu_score < threshold or gpu_score < threshold:
                suspicious_game_ids.add(r.game_id)
                self.stdout.write(
                    f"[Game id={r.game_id}] {r.game.title!r} tier={r.spec_tier} | "
                    f"CPU={r.matched_cpu.name!r}(score={cpu_score}) | GPU={r.matched_gpu.name!r}(score={gpu_score})"
                )

        self.stdout.write(self.style.WARNING(
            f"\n의심되는 게임 {len(suspicious_game_ids)}개 (임계값 {threshold} 미만)"
        ))

        if options["resync"] and suspicious_game_ids:
            self.stdout.write("\n재매칭 시작...")
            for game_id in suspicious_game_ids:
                game = Game.objects.get(id=game_id)
                ok = sync_game_requirements(game, force=True)
                self.stdout.write(f"  [{game_id}] {game.title!r} -> {'성공' if ok else '실패'}")
            self.stdout.write(self.style.SUCCESS("재매칭 완료. find_stale_game_requirements를 다시 돌려서 확인해보세요."))
