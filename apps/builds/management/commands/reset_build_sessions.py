"""
[신설] BuildSession/BuildSnapshot(견적 세션·이력)을 전부 초기화한다.

*** 배경(2026.07): 카탈로그 오염 데이터(M.2 SSD 방열판이 "쿨러"로 잘못 분류된 것
등)를 cleanup_excluded_parts로 지우려는데, BuildSnapshot이 PROTECT FK로 그
부품을 참조하고 있어서 삭제가 막히는 경우가 있다 — 개발/테스트 중 쌓인 견적
이력이 실제 카탈로그 정리를 막는 상황이라 이 커맨드로 먼저 이력을 치운다. ***

BuildSessionGame(세션↔게임 연결)은 BuildSession 삭제 시 CASCADE로 같이 지워진다.

사용 예:
  python manage.py reset_build_sessions --dry-run
  python manage.py reset_build_sessions
"""
from django.core.management.base import BaseCommand

from apps.builds.models import BuildSession, BuildSnapshot


class Command(BaseCommand):
    help = "BuildSession/BuildSnapshot 견적 이력을 전부 초기화한다."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="삭제 없이 개수만 확인")

    def handle(self, *args, **options):
        session_count = BuildSession.objects.count()
        snapshot_count = BuildSnapshot.objects.count()

        self.stdout.write(f"BuildSession: {session_count}개 / BuildSnapshot: {snapshot_count}개")

        if options["dry_run"]:
            self.stdout.write(self.style.WARNING("(dry-run) 삭제하지 않았습니다. 실제로 지우려면 --dry-run 없이 다시 실행하세요."))
            return

        # BuildSnapshot이 BuildSession을 FK로 물고 있으므로 세션을 지우면 CASCADE로
        # 스냅샷도 같이 지워진다(BuildSnapshot.build_session은 on_delete=CASCADE).
        BuildSession.objects.all().delete()

        self.stdout.write(self.style.SUCCESS(
            f"삭제 완료: BuildSession {session_count}개, BuildSnapshot {snapshot_count}개"
        ))
        self.stdout.write("이제 카탈로그 오염 데이터(cleanup_excluded_parts 등)를 다시 정리해보세요.")
