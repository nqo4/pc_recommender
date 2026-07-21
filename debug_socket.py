from apps.parts.models import PartCPU, PartMotherboard

cpu = PartCPU.objects.filter(name__icontains="i3-4170").first()
if cpu:
    print(f"CPU: {cpu.name!r} socket={cpu.socket!r} benchmark_score={cpu.benchmark_score} spec_source={cpu.spec_source}")
else:
    print("i3-4170 CPU를 카탈로그에서 못 찾음")

print("\n=== 이 소켓과 정확히 일치하는 메인보드 개수 ===")
if cpu:
    matching_mb = PartMotherboard.objects.filter(socket=cpu.socket)
    print(f"socket={cpu.socket!r} 정확 일치 메인보드: {matching_mb.count()}개")

print("\n=== 카탈로그에 있는 메인보드 소켓 종류(유니크) 상위 20개 ===")
from django.db.models import Count
sockets = PartMotherboard.objects.values("socket").annotate(c=Count("id")).order_by("-c")[:20]
for s in sockets:
    print(f"  {s['socket']!r} -> {s['c']}개")
