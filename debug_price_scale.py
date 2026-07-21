from apps.parts.models import PartCPU, PartGPU, PartMotherboard, PartRAM, PartStorage, PartPSU, PartCooler, PartCase

models = {
    "CPU": PartCPU, "GPU": PartGPU, "메인보드": PartMotherboard, "RAM": PartRAM,
    "저장장치": PartStorage, "PSU": PartPSU, "쿨러": PartCooler, "케이스": PartCase,
}

for label, model in models.items():
    total = model.objects.count()
    has_price = model.objects.filter(price_krw__isnull=False).count()
    print(f"{label:8s}: 전체 {total:5d}개 | 가격 있음 {has_price:5d}개 | 비율 {has_price/total*100 if total else 0:.1f}%")
