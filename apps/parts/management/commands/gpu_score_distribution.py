"""
GPU 카탈로그의 benchmark_score 분포를 보여준다. "점수가 너무 낮아서 실제로는
절대 추천될 일 없는 GPU"를 어느 선에서 잘라낼지 판단하기 위한 용도다.
"""
from django.core.management.base import BaseCommand

from apps.parts.models import PartGPU


class Command(BaseCommand):
    help = "GPU benchmark_score 분포(백분위수)를 출력한다."

    def handle(self, *args, **options):
        scores = sorted(
            PartGPU.objects.filter(is_mobile=False, benchmark_score__isnull=False)
            .values_list("benchmark_score", flat=True)
        )
        total = len(scores)
        self.stdout.write(f"점수 있는 GPU(is_mobile 제외): {total}개\n")

        percentiles = [1, 5, 10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 99, 100]
        for p in percentiles:
            idx = min(total - 1, int(total * p / 100))
            self.stdout.write(f"  {p:3d}% 지점 -> 점수 {scores[idx]:>8,}  (이 이하 GPU {idx+1}개)")

        self.stdout.write("\n=== 대표적인 컷오프 후보별 예상 결과 ===")
        for cutoff in [500, 1000, 2000, 3000, 5000]:
            remaining = sum(1 for s in scores if s >= cutoff)
            self.stdout.write(f"  점수 {cutoff:>5,} 미만 제외 -> {total - remaining}개 삭제, {remaining}개 남음")
