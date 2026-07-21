"""
Elasticsearch 게임 검색 인덱스를 (재)생성하고, DB에 있는 게임 전체를 색인한다.

사용 예:
  python manage.py rebuild_search_index
  python manage.py rebuild_search_index --recreate   # 인덱스를 지우고 새로 만듦
"""
from django.core.management.base import BaseCommand, CommandError

from apps.games.models import Game
from apps.games.services.elasticsearch_client import ensure_index, index_game, get_client


class Command(BaseCommand):
    help = "Elasticsearch 게임 검색 인덱스를 생성하고 DB의 게임을 전부 색인한다."

    def add_arguments(self, parser):
        parser.add_argument("--recreate", action="store_true", help="기존 인덱스를 지우고 새로 만든다")

    def handle(self, *args, **options):
        if get_client() is None:
            raise CommandError(
                "Elasticsearch에 연결할 수 없습니다. .env의 ELASTICSEARCH_URL 설정과 "
                "Elasticsearch 서버 실행 여부를 확인해주세요."
            )

        if not ensure_index(recreate=options["recreate"]):
            raise CommandError("인덱스 생성/확인에 실패했습니다.")
        self.stdout.write(self.style.SUCCESS("인덱스 준비 완료"))

        games = Game.objects.all()
        total = games.count()
        indexed = 0
        for game in games:
            if index_game(game):
                indexed += 1

        self.stdout.write(self.style.SUCCESS(f"색인 완료: {indexed}/{total}개"))
