"""
[신설] Game/GameRequirement 테이블을 초기화한다.

*** 배경(2026.07): 예전엔 게임 검색 자동완성에 뜬 것만으로도(실제로 고르지
않아도) Game 레코드가 DB에 쌓였다(GameSearchView가 검색 결과를 그 자리에서
저장하던 방식). 이제는 실제로 "이 게임으로 견적을 만들어줘"라고 선택한
시점에만 저장되도록 바꿨는데, 그 전까지 검색만으로 쌓인 옛날 데이터를
한 번 정리할 필요가 있어서 이 커맨드를 만들었다. ***

BuildSessionGame(게임↔견적 세션 연결)은 CASCADE라 Game을 지우면 같이
지워진다 — 다만 그러면 그 게임이 포함된 과거 견적 이력의 "어떤 게임
때문에 이 견적이 나왔는지" 추적이 끊긴다는 점은 감안해야 한다(이 커맨드는
그 트레이드오프를 감수하고 완전히 밀어버리는 용도).

사용 예:
  python manage.py reset_games --dry-run   # 몇 개 지워질지만 먼저 확인
  python manage.py reset_games             # 실제로 삭제
"""
from django.core.management.base import BaseCommand

from apps.games.models import Game, GameRequirement
from apps.builds.models import BuildSessionGame


class Command(BaseCommand):
    help = "Game/GameRequirement/BuildSessionGame 데이터를 전부 초기화한다."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="삭제 없이 개수만 확인")

    def handle(self, *args, **options):
        game_count = Game.objects.count()
        req_count = GameRequirement.objects.count()
        link_count = BuildSessionGame.objects.count()

        self.stdout.write(f"Game: {game_count}개 / GameRequirement: {req_count}개 / BuildSessionGame(연결): {link_count}개")

        if options["dry_run"]:
            self.stdout.write(self.style.WARNING("(dry-run) 삭제하지 않았습니다. 실제로 지우려면 --dry-run 없이 다시 실행하세요."))
            return

        # BuildSessionGame -> GameRequirement -> Game 순서(참조 관계 안전하게)로 지운다.
        BuildSessionGame.objects.all().delete()
        GameRequirement.objects.all().delete()
        Game.objects.all().delete()

        self.stdout.write(self.style.SUCCESS(
            f"삭제 완료: Game {game_count}개, GameRequirement {req_count}개, BuildSessionGame {link_count}개"
        ))
        self.stdout.write("앞으로는 게임을 검색만 해서는 안 쌓이고, 실제로 골라서 견적을 생성할 때만 쌓입니다.")
