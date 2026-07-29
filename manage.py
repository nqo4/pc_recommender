#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
import sys


def main():
    # *** 확정(2026.07, 실사용자가 발견한 크래시 버그): Windows 콘솔의 기본 인코딩
    # (cp949, 한글 코드페이지)이 "—"(엠대시) 같은 유니코드 문자를 표현 못 해서,
    # 관리 커맨드가 그 문자를 출력하려는 순간 UnicodeEncodeError로 통째로
    # 멈춰버렸다(cooler 수집이 3047건째에서 멈춘 것처럼 보였던 진짜 원인).
    # 이번 세션에서 만든 여러 커맨드가 이모지(✓/⚠️/💳 등)와 특수문자를 꽤
    # 썼는데, 전부 같은 문제를 일으킬 수 있어서 문자 하나하나 찾아 고치는
    # 대신 여기서 한 번에 막는다 — stdout/stderr을 UTF-8로 강제하고, 그래도
    # 인코딩 못 하는 문자가 있으면 예외 대신 대체 문자로 바꿔서 계속 진행한다
    # (errors="replace" — 프로그램이 멈추는 것보다, 출력 한 글자가 깨지는 게 낫다). ***
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
