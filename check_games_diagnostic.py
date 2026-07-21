"""
두 게임(엘든링, 배그)의 실제 GameRequirement 데이터를 확인하는 진단 스크립트.
사용법: python manage.py shell < check_games.py
"""
from apps.games.models import Game, GameRequirement

for title_query in ["ELDEN RING", "BATTLEGROUNDS"]:
    print(f"\n{'='*70}")
    print(f"검색어: {title_query!r}")
    games = Game.objects.filter(title__icontains=title_query)
    print(f"매칭된 Game row 개수: {games.count()}")
    for g in games:
        print(f"\n  [Game id={g.id}] title={g.title!r} steam_app_id={g.steam_app_id}")
        reqs = GameRequirement.objects.filter(game=g).select_related("matched_cpu", "matched_gpu")
        for r in reqs:
            cpu_name = r.matched_cpu.name if r.matched_cpu else None
            cpu_score = r.matched_cpu.benchmark_score if r.matched_cpu else None
            gpu_name = r.matched_gpu.name if r.matched_gpu else None
            gpu_score = r.matched_gpu.benchmark_score if r.matched_gpu else None
            print(f"    tier={r.spec_tier} | CPU={cpu_name!r}(score={cpu_score}) | GPU={gpu_name!r}(score={gpu_score}) | expires_at={r.expires_at}")