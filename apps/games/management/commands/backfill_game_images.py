"""
기존에 이미 DB에 저장된 게임들의 header_image/release_date를 Steam appdetails API로
다시 채운다. 검색으로 처음 생성됐을 때는 tiny_image(썸네일)만 들어가 있거나 아예
비어있을 수 있어서, 더 정확한 값으로 보정하는 용도다.

사용 예:
  python manage.py backfill_game_images
  python manage.py backfill_game_images --force   # 이미 채워진 것도 강제로 다시 조회
"""
from django.core.management.base import BaseCommand

from apps.games.models import Game
from apps.builds.services.steam import fetch_appdetails


class Command(BaseCommand):
    help = "기존 게임들의 header_image/release_date를 Steam appdetails API로 다시 채운다."

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="이미 값이 있어도 강제로 다시 조회")

    def handle(self, *args, **options):
        games = Game.objects.all()
        if not options["force"]:
            # 헤더 이미지가 우리 쪽 기본 템플릿(header.jpg)으로만 채워진 것도 "정확한 값이
            # 아직 없다"고 보고 다시 시도 대상에 포함한다(진짜로 appdetails에서 온 값인지 모르므로).
            games = games.filter(release_date="")

        total = games.count()
        self.stdout.write(f"대상 게임 {total}개")

        updated = failed = skipped = 0
        for i, game in enumerate(games, start=1):
            if i % 20 == 0:
                self.stdout.write(f"  ... 진행 {i}/{total}", ending="\r")

            data = fetch_appdetails(game.steam_app_id)

            if not data:
                failed += 1
                continue

            update_fields = []
            header_image = data.get("header_image")
            if header_image and header_image != game.header_image:
                game.header_image = header_image
                update_fields.append("header_image")

            release_date_info = data.get("release_date")
            if isinstance(release_date_info, dict):
                release_date_str = release_date_info.get("date", "")
                if release_date_str and release_date_str != game.release_date:
                    game.release_date = release_date_str[:100]
                    update_fields.append("release_date")

            if update_fields:
                game.save(update_fields=update_fields)
                updated += 1
                self.stdout.write(f"  [{game.id}] {game.title} -> 갱신됨 ({', '.join(update_fields)})")
            else:
                skipped += 1

        self.stdout.write(self.style.SUCCESS(
            f"\n완료: 갱신 {updated} / 변경없음 {skipped} / 실패(Steam 응답 없음) {failed} / 총 {total}"
        ))
