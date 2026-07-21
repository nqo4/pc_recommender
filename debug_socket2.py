from apps.parts.models import PartCPU, PartMotherboard, PartRAM

cpu = PartCPU.objects.filter(name__icontains="i3-4170 @").first()
print(f"CPU: {cpu.name!r} socket={cpu.socket!r} benchmark_score={cpu.benchmark_score} price_krw={cpu.price_krw}")

matching_mb = PartMotherboard.objects.filter(socket=cpu.socket)
print(f"\n이 소켓과 정확히 일치하는 메인보드: {matching_mb.count()}개")
for mb in matching_mb[:10]:
    print(f"  [{mb.id}] {mb.name} ram_type={mb.ram_type!r} price_krw={mb.price_krw}")

print("\n=== 이 메인보드들의 ram_type과 일치하는 RAM 존재 여부 ===")
for mb in matching_mb[:10]:
    ram_count = PartRAM.objects.filter(ddr_type=mb.ram_type, price_krw__isnull=False).count()
    print(f"  메인보드[{mb.id}] ram_type={mb.ram_type!r} -> 가격있는 RAM {ram_count}개")

print("\n=== CPU 자체에 price_krw가 있는지 ===")
print(f"  price_krw={cpu.price_krw}")
