"""
카탈로그에 섞여 있는 노트북 전용 GPU("GeForce GTX 1070 with Max-Q Design",
"GeForce GTX 1070 (Mobile)" 등)를 이름 패턴으로 찾아 is_mobile=True로 표시한다.
데스크탑 견적에는 애초에 안 어울리는 부품이라 표시해두고 항상 제외한다.

사용 예:
  python manage.py flag_mobile_gpus            # 목록만 출력
  python manage.py flag_mobile_gpus --apply     # 실제로 is_mobile=True 저장
"""
import re

from django.core.management.base import BaseCommand

from apps.parts.models import PartGPU

# 대소문자 무시, 단어 경계 기준으로 매칭한다("Mobile"이 이름 일부에 우연히 낀 경우 방지).
_MOBILE_PATTERNS = [
    r"\bmobile\b",
    r"\bmax-?q\b",
    r"\bnotebook\b",
    r"\blaptop\b",
    r"\bfor laptops\b",
]
_MOBILE_RE = re.compile("|".join(_MOBILE_PATTERNS), re.IGNORECASE)


class Command(BaseCommand):
    help = "이름 패턴으로 노트북 전용 GPU를 찾아 is_mobile=True로 표시한다."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="실제로 is_mobile=True를 저장(기본은 미리보기만)")

    def handle(self, *args, **options):
        candidates = [gpu for gpu in PartGPU.objects.filter(is_mobile=False) if _MOBILE_RE.search(gpu.name)]

        self.stdout.write(f"노트북용으로 의심되는 GPU {len(candidates)}개")
        for gpu in candidates:
            self.stdout.write(f"  [{gpu.id}] {gpu.name}")

        if options["apply"] and candidates:
            for gpu in candidates:
                gpu.is_mobile = True
                gpu.save(update_fields=["is_mobile"])
            self.stdout.write(self.style.SUCCESS(f"\n{len(candidates)}개를 is_mobile=True로 표시했습니다."))
        elif candidates:
            self.stdout.write(self.style.WARNING("\n--apply 없이 실행해서 미리보기만 했습니다. 문제없으면 --apply로 다시 실행하세요."))
