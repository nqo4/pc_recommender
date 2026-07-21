"""
is_mobile=True(노트북/스마트폰AP/워크스테이션 등)로 표시된 부품, 벤치마크
점수가 너무 낮은 부품, 가격이 아예 없는 부품을 실제로 삭제한다(프로토타입
단계에서 카탈로그 규모를 줄이기 위한 용도). CPU/GPU 공용 — 둘 다
is_mobile/benchmark_score 필드를 갖고 있다.

flag_mobile_parts로 is_mobile 표시를 먼저 해둔 것을 전제로 한다. 이미 어떤
견적(BuildSnapshot)에 실제로 쓰인 적 있는 부품은 참조 무결성 보호
(on_delete=PROTECT) 때문에 삭제가 자동으로 막힌다 — 이 경우 삭제하지 않고
표시만 유지한 채 건너뛴다(견적에서는 여전히 제외됨).

사용 예:
  python manage.py delete_low_value_parts --category cpu                                    # is_mobile만, 미리보기
  python manage.py delete_low_value_parts --category cpu --min-score 3000 --delete-no-price   # 미리보기
  python manage.py delete_low_value_parts --category cpu --min-score 3000 --delete-no-price --apply
"""
from django.core.management.base import BaseCommand
from django.db.models import ProtectedError, Q

from apps.parts.models import PartCPU, PartGPU

_CATEGORY_MODELS = {"cpu": PartCPU, "gpu": PartGPU}


class Command(BaseCommand):
    help = "is_mobile=True(및/또는 점수 미달, 가격 없음) CPU/GPU를 실제로 삭제한다."

    def add_arguments(self, parser):
        parser.add_argument("--category", type=str, required=True, choices=_CATEGORY_MODELS.keys())
        parser.add_argument("--apply", action="store_true", help="실제로 삭제(기본은 미리보기만)")
        parser.add_argument(
            "--min-score", type=int, default=None,
            help="이 점수 미만인 부품도 같이 삭제 대상에 포함(점수 없는 부품은 이 조건과 무관)",
        )
        parser.add_argument(
            "--delete-no-price", action="store_true",
            help="가격이 아예 없는(price_krw NULL) 부품도 삭제 대상에 포함 — 가격이 없으면 "
                 "점수와 무관하게 어차피 견적에서 선택될 일이 없어 죽은 데이터이기 때문이다.",
        )

    def handle(self, *args, **options):
        model = _CATEGORY_MODELS[options["category"]]
        total = model.objects.count()

        query = Q(is_mobile=True)
        reasons = ["is_mobile=True"]
        if options["min_score"] is not None:
            query |= Q(benchmark_score__lt=options["min_score"], benchmark_score__isnull=False)
            reasons.append(f"점수 {options['min_score']} 미만")
        if options["delete_no_price"]:
            query |= Q(price_krw__isnull=True)
            reasons.append("가격 없음")

        targets = model.objects.filter(query)
        target_count = targets.count()

        self.stdout.write(f"{options['category'].upper()} 전체: {total}개")
        self.stdout.write(f"삭제 대상({' 또는 '.join(reasons)}): {target_count}개")
        self.stdout.write(f"삭제 후 예상 남는 개수: {total - target_count}개")

        if not options["apply"]:
            self.stdout.write(self.style.WARNING("\n--apply 없이 실행해서 미리보기만 했습니다. 문제없으면 --apply로 다시 실행하세요."))
            return

        deleted = protected = 0
        for part in list(targets):
            try:
                part.delete()
                deleted += 1
            except ProtectedError:
                protected += 1
                self.stdout.write(f"  보호됨(이미 견적에 쓰인 적 있어 삭제 불가, is_mobile 표시만 유지): [{part.id}] {part.name}")

        self.stdout.write(self.style.SUCCESS(
            f"\n삭제 완료: {deleted}개 / 보호되어 유지: {protected}개 / 최종 개수: {model.objects.count()}개"
        ))
