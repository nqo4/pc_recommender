"""
Steam 요구사양 텍스트 하나(예: "AMD RYZEN 3 3300X")를 카탈로그와 직접 매칭시켜서
실제 신뢰도 점수를 그대로 보여준다. 임계값이 적절한지 확인/조정할 때 쓴다.

사용 예:
  python manage.py test_part_match "AMD RYZEN 3 3300X" --category cpu
  python manage.py test_part_match "NVIDIA GEFORCE GTX 1070 8 GB" --category gpu
"""
from django.core.management.base import BaseCommand

from apps.builds.services.steam import extract_model_candidates, match_benchmark
from apps.parts.models import PartCPU, PartGPU


class Command(BaseCommand):
    help = "Steam 요구사양 텍스트를 카탈로그와 직접 매칭시켜 실제 신뢰도 점수를 보여준다."

    def add_arguments(self, parser):
        parser.add_argument("text", type=str)
        parser.add_argument("--category", type=str, choices=["cpu", "gpu"], required=True)

    def handle(self, *args, **options):
        text = options["text"]
        model = PartCPU if options["category"] == "cpu" else PartGPU
        candidates = extract_model_candidates(text)
        self.stdout.write(f"입력 텍스트: {text!r}")
        self.stdout.write(f"분리된 후보: {candidates}")

        for candidate in candidates:
            matched, confidence = match_benchmark([candidate], model.objects.all())
            name = matched.name if matched else None
            self.stdout.write(f"  후보 {candidate!r} -> 최고 매칭 {name!r} (신뢰도={confidence:.3f})")
