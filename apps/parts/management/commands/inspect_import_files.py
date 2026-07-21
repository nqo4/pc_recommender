"""
CSV/엑셀 파일의 구조(컬럼명, 앞부분 몇 줄)를 미리 확인하기 위한 명령어.
벤치마크 점수 데이터를 임포트하는 스크립트를 만들기 전, 실제 파일 구조를
먼저 파악할 때 쓴다.

사용 예 (Windows에서는 경로를 큰따옴표로 감싸주세요):
  python manage.py inspect_import_files "C:/Users/GN/Downloads/CPU archive"
  python manage.py inspect_import_files "C:/Users/GN/Downloads/CPU archive/info.csv"
"""
import os

from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "지정한 폴더(또는 파일 하나)의 CSV/엑셀 구조(컬럼명, 상위 5행)를 출력한다."

    def add_arguments(self, parser):
        parser.add_argument("path", type=str, help="폴더 경로 또는 파일 경로")
        parser.add_argument("--rows", type=int, default=5, help="미리보기로 보여줄 행 수(기본 5)")

    def handle(self, *args, **options):
        path = options["path"]
        rows = options["rows"]

        if not os.path.exists(path):
            raise CommandError(f"경로를 찾을 수 없습니다: {path}")

        if os.path.isdir(path):
            files = [
                os.path.join(path, f) for f in os.listdir(path)
                if f.lower().endswith((".csv", ".xlsx", ".xls", ".tsv", ".json"))
            ]
            if not files:
                self.stdout.write(self.style.WARNING(f"{path} 안에서 csv/xlsx/xls/tsv/json 파일을 못 찾았습니다."))
                self.stdout.write("폴더 안의 전체 파일 목록:")
                for f in os.listdir(path):
                    self.stdout.write(f"  - {f}")
                return
        else:
            files = [path]

        for file_path in files:
            self.stdout.write(self.style.SUCCESS(f"\n{'=' * 70}\n파일: {file_path}\n{'=' * 70}"))
            try:
                self._inspect_file(file_path, rows)
            except Exception as exc:
                self.stdout.write(self.style.ERROR(f"  읽기 실패: {exc}"))

    def _inspect_file(self, file_path: str, rows: int):
        ext = os.path.splitext(file_path)[1].lower()

        if ext in (".csv", ".tsv"):
            import csv
            delimiter = "\t" if ext == ".tsv" else ","
            with open(file_path, encoding="utf-8-sig", newline="") as f:
                reader = csv.reader(f, delimiter=delimiter)
                header = next(reader, None)
                self.stdout.write(f"컬럼({len(header) if header else 0}개): {header}")
                for i, row in enumerate(reader):
                    if i >= rows:
                        break
                    self.stdout.write(f"  행{i + 1}: {row}")

        elif ext in (".xlsx", ".xls"):
            try:
                import openpyxl
            except ImportError:
                self.stdout.write(self.style.ERROR("  openpyxl이 설치되어 있지 않습니다: pip install openpyxl"))
                return
            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
            for sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                self.stdout.write(f"\n  [시트: {sheet_name}] (전체 {ws.max_row}행 x {ws.max_column}열)")
                for i, row in enumerate(ws.iter_rows(min_row=1, max_row=rows + 1, values_only=True)):
                    label = "헤더" if i == 0 else f"행{i}"
                    self.stdout.write(f"    {label}: {row}")

        elif ext == ".json":
            import json
            with open(file_path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                self.stdout.write(f"리스트, 총 {len(data)}개 항목")
                for item in data[:rows]:
                    self.stdout.write(f"  {item}")
            elif isinstance(data, dict):
                self.stdout.write(f"딕셔너리, 최상위 키: {list(data.keys())[:20]}")
        else:
            self.stdout.write(self.style.WARNING(f"  지원하지 않는 확장자: {ext}"))
