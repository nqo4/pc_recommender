# 사용법:
#   python manage.py shell < catalog_cleanup_check.py
#
# 1) 먼저 이 파일 그대로 실행하면 카테고리별로 몇 개가 걸리는지, 어떤 상품인지 목록만 보여줍니다(삭제 안 함).
# 2) 개수 확인하고 실제로 지우고 싶으면, 아래 DRY_RUN을 False로 바꾸고 다시 실행하세요.

from apps.parts.models import PartCPU, PartGPU, PartMotherboard, PartRAM, PartStorage, PartPSU, PartCooler, PartCase

DRY_RUN = True  # 실제로 지우려면 False로 바꾸고 다시 실행

# apps/builds/services/external.py의 _ACCESSORY_KEYWORDS와 동일한 목록
KEYWORDS = [
    "브라켓", "거치대", "지지대", "받침대", "서포트", "홀더",
    "백플레이트", "커버", "스티커", "케이블", "쿨링 패드", "쿨링패드",
    "장식", "라디에이터 마운트", "마운트", "테스트", "샘플", "미니어처",
    "피규어", "키링", "스탠드", "파우치", "케이스만", "포장",
    "중고", "리퍼", "파손", "고장", "부품용", "as불가", "하자", "해외구매", "전시상품", "단종",
    "팬수리", "팬용", "냉각팬", "냉각 팬", "쿨링팬", "쿨링 팬", "교체용", "수리용",
]

CATEGORIES = [
    ("CPU", PartCPU), ("GPU", PartGPU), ("메인보드", PartMotherboard), ("RAM", PartRAM),
    ("저장장치", PartStorage), ("PSU", PartPSU), ("쿨러", PartCooler), ("케이스", PartCase),
]

total = 0
for label, model in CATEGORIES:
    q = None
    for kw in KEYWORDS:
        cond = model.objects.filter(name__icontains=kw)
        q = cond if q is None else (q | cond)
    matched = model.objects.filter(pk__in=q.values("pk")).distinct() if q is not None else model.objects.none()
    count = matched.count()
    if count:
        print(f"\n[{label}] {count}개 발견")
        for name in matched.values_list("name", flat=True)[:20]:
            print(f"  - {name}")
        if count > 20:
            print(f"  ... 외 {count - 20}개")
        total += count
        if not DRY_RUN:
            matched.delete()
            print(f"  -> 삭제 완료")

print(f"\n{'(DRY RUN, 삭제 안 함)' if DRY_RUN else '삭제 완료'} 총 {total}개")
