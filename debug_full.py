from apps.parts.models import PartCPU, PartGPU, PartMotherboard, PartCase, PartRAM, PartPSU, PartCooler

gpu = PartGPU.objects.filter(name__icontains="GTX 760").first()
print(f"목표 GPU: {gpu.name if gpu else None!r} benchmark_score={gpu.benchmark_score if gpu else None} price_krw={gpu.price_krw if gpu else None}")

cpu_qs = PartCPU.objects.filter(benchmark_score__gte=3569, price_krw__isnull=False, is_mobile=False)
gpu_qs = PartGPU.objects.filter(benchmark_score__gte=(gpu.benchmark_score or 0) if gpu else 0, price_krw__isnull=False, is_mobile=False)
mb_qs = PartMotherboard.objects.filter(price_krw__isnull=False)
case_qs = PartCase.objects.filter(price_krw__isnull=False)
ram_qs = PartRAM.objects.filter(capacity_gb__gte=8, price_krw__isnull=False)
psu_qs = PartPSU.objects.filter(price_krw__isnull=False)
cooler_qs = PartCooler.objects.filter(price_krw__isnull=False, cooling_type="공랭")

print(f"\ncpu_qs (score>=3569, 가격O): {cpu_qs.count()}개")
print(f"gpu_qs (score>=목표, 가격O): {gpu_qs.count()}개")
print(f"motherboard_qs (가격O): {mb_qs.count()}개")
print(f"case_qs (가격O): {case_qs.count()}개")
print(f"ram_qs (8GB이상, 가격O): {ram_qs.count()}개")
print(f"psu_qs (가격O): {psu_qs.count()}개")
print(f"cooler_qs (공랭, 가격O): {cooler_qs.count()}개")

print("\n=== 메인보드 form_factor별 개수 ===")
from django.db.models import Count
for row in mb_qs.values("form_factor").annotate(c=Count("id")):
    print(f"  {row['form_factor']!r} -> {row['c']}개")

print("\n=== 케이스 supported_form_factors 샘플 5개 ===")
for c in case_qs[:5]:
    print(f"  [{c.id}] {c.name}: {c.supported_form_factors}")
