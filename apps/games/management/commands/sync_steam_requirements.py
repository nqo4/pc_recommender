"""
기능1/4.1 수동 테스트용 명령어.

사용 예:
  python manage.py sync_steam_requirements --app-id 1245620 --title "ELDEN RING"
  python manage.py sync_steam_requirements --game-id 3 --force
"""
from django.core.management.base import BaseCommand, CommandError

from apps.games.models import Game, GameRequirement
from apps.builds.services.steam import sync_game_requirements


class Command(BaseCommand):
    help = "지정한 게임의 Steam 요구사양을 실제로 조회·파싱·매칭해 GameRequirement에 저장한다."

    def add_arguments(self, parser):
        parser.add_argument("--app-id", type=str, help="Steam App ID (게임이 DB에 없으면 새로 생성)")
        parser.add_argument("--title", type=str, default="", help="--app-id와 함께 사용, 게임명(신규 생성 시)")
        parser.add_argument("--game-id", type=int, help="이미 DB에 있는 Game의 PK")
        parser.add_argument("--force", action="store_true", help="캐시가 유효해도 강제로 다시 조회")

    def handle(self, *args, **options):
        if options["game_id"]:
            game = Game.objects.filter(id=options["game_id"]).first()
            if not game:
                raise CommandError(f"game-id={options['game_id']}에 해당하는 게임이 없습니다.")
        elif options["app_id"]:
            game, created = Game.objects.get_or_create(
                steam_app_id=options["app_id"],
                defaults={"title": options["title"] or f"Unknown({options['app_id']})"},
            )
            if created:
                self.stdout.write(f"신규 게임 생성: {game.title} (app_id={game.steam_app_id})")
        else:
            raise CommandError("--app-id 또는 --game-id 중 하나는 필요합니다.")

        self.stdout.write(f"'{game.title}'(app_id={game.steam_app_id}) 요구사양 동기화 시작...")
        ok = sync_game_requirements(game, force=options["force"])

        if not ok:
            self.stdout.write(self.style.WARNING("동기화 실패 또는 일부만 완료됨 — 로그를 확인하세요."))
            return

        for tier in [GameRequirement.SpecTier.MINIMUM, GameRequirement.SpecTier.RECOMMENDED]:
            req = GameRequirement.objects.filter(game=game, spec_tier=tier).first()
            if not req:
                self.stdout.write(self.style.WARNING(f"[{tier}] 데이터 없음"))
                continue
            self.stdout.write(
                f"[{tier}] CPU={req.cpu_text_raw!r} → matched={req.matched_cpu} "
                f"| GPU={req.gpu_text_raw!r} → matched={req.matched_gpu} "
                f"| RAM={req.ram_gb_required}GB | Storage={req.storage_gb_required}GB "
                f"| confidence={req.match_confidence} | status={req.match_status}"
            )

        self.stdout.write(self.style.SUCCESS("완료"))
