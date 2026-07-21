"""
PostgreSQL 테이블의 실제 컬럼 구조를 그대로 출력한다.
Django 모델과 실제 DB 스키마가 어긋났을 때(예: 모델에 없는 컬럼이 DB에 이미 있는 경우)
확인 용도로 쓴다.

사용 예:
  python manage.py inspect_table game
  python manage.py inspect_table part_cpu
"""
from django.core.management.base import BaseCommand
from django.db import connection


class Command(BaseCommand):
    help = "지정한 테이블의 실제 컬럼(이름/타입/NULL허용/기본값)을 출력한다."

    def add_arguments(self, parser):
        parser.add_argument("table_name", type=str)

    def handle(self, *args, **options):
        table_name = options["table_name"]
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT column_name, data_type, is_nullable, column_default "
                "FROM information_schema.columns "
                "WHERE table_name = %s "
                "ORDER BY ordinal_position",
                [table_name],
            )
            rows = cursor.fetchall()

        if not rows:
            self.stdout.write(self.style.WARNING(f"'{table_name}' 테이블을 찾을 수 없습니다."))
            return

        self.stdout.write(f"=== {table_name} 테이블 컬럼 ({len(rows)}개) ===")
        for column_name, data_type, is_nullable, column_default in rows:
            nullable = "NULL 허용" if is_nullable == "YES" else "NOT NULL"
            default = f", 기본값={column_default}" if column_default else ""
            self.stdout.write(f"  {column_name:<25} {data_type:<20} {nullable}{default}")
