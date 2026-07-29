"""
[신설, 2026.07 대체매칭 로직 교체에 맞춰 갱신] 게임 요구사양 -> 카탈로그 매칭이 왜
실패하는지 단계별로 추적하는 진단 커맨드.

matched_cpu/matched_gpu가 계속 None으로 나올 때, 문제가 어디서 생기는지
(① Steam 원문 파싱 ② 후보 모델명 추출 ③ 카탈로그 직접 매칭 ④ 추정치 기반
대체 매칭 - 단종 캐시/다나와 스크래핑 → 우리 카탈로그와 같은 공식으로 점수
계산 → 카탈로그에서 그 점수 이상 최저가 탐색) 눈으로 확인할 수 있게 각 단계
결과를 그대로 출력한다.

*** BuildCores 대체매칭(fetch_buildcores_benchmark_score)은 목업이라 실제로는
항상 실패했었다. 2026.07부터 apps/builds/services/steam.py의 대체매칭이 자체
추정치(다나와 스크래핑 + benchmark_estimate 공식) 기반으로 바뀌었고, 이
진단 커맨드도 그에 맞춰 갱신했다. ***

사용 예:
  python manage.py debug_game_match "PUBG"
  python manage.py debug_game_match --app-id 578080
"""
from django.core.management.base import BaseCommand, CommandError

from apps.games.models import Game
from apps.parts.models import PartCPU, PartGPU, DiscontinuedPart
from apps.builds.services.steam import (
    fetch_appdetails, parse_requirements_html, extract_model_candidates,
    match_benchmark, match_benchmark_with_substitution, MATCH_CONFIDENCE_THRESHOLD,
    _estimate_reference_score, _SUBSTITUTION_REFERENCE_MATCH_CONFIDENCE,
)


class Command(BaseCommand):
    help = "게임 요구사양 -> CPU/GPU 카탈로그 매칭 파이프라인을 단계별로 추적한다."

    def add_arguments(self, parser):
        parser.add_argument("query", nargs="?", type=str, help="게임 제목(DB에 이미 있는 게임)")
        parser.add_argument("--app-id", type=str, help="Steam App ID로 직접 조회(DB에 없어도 됨)")

    def handle(self, *args, **options):
        app_id = options.get("app_id")
        if not app_id:
            query = options.get("query")
            if not query:
                raise CommandError("게임 제목 또는 --app-id 중 하나는 필요합니다.")
            game = Game.objects.filter(title__icontains=query).first()
            if not game:
                raise CommandError(f"DB에서 '{query}'를 찾지 못했습니다. --app-id로 직접 시도해보세요.")
            app_id = game.steam_app_id
            self.stdout.write(f"게임: {game.title} (app_id={app_id})")

        self.stdout.write("\n① Steam appdetails 조회 중...")
        data = fetch_appdetails(app_id)
        if not data:
            self.stdout.write(self.style.ERROR("  Steam API 호출 실패 - 네트워크/App ID를 확인하세요."))
            return

        requirements_html = data.get("pc_requirements", {})
        recommended_html = requirements_html.get("recommended", "") if isinstance(requirements_html, dict) else ""
        if not recommended_html:
            self.stdout.write(self.style.WARNING("  추천 사양 HTML이 비어있습니다(이 게임은 최소 사양만 제공할 수도 있음)."))
            return

        labels = parse_requirements_html(recommended_html)
        cpu_text_raw = labels.get("processor", "")
        gpu_text_raw = labels.get("graphics", "")
        self.stdout.write(f"\n② 파싱된 원문")
        self.stdout.write(f"  CPU 원문: {cpu_text_raw!r}")
        self.stdout.write(f"  GPU 원문: {gpu_text_raw!r}")

        for label, raw_text, model, category in (
            ("CPU", cpu_text_raw, PartCPU, "CPU"), ("GPU", gpu_text_raw, PartGPU, "GPU"),
        ):
            self.stdout.write(f"\n=== {label} ===")
            candidates = extract_model_candidates(raw_text)
            self.stdout.write(f"③ 추출된 후보 모델명: {candidates}")
            if not candidates:
                self.stdout.write(self.style.WARNING("  후보를 하나도 못 뽑았습니다 - 원문 표기가 예상 패턴과 다를 수 있습니다."))
                continue

            queryset = model.objects.filter(is_mobile=False)
            direct_match, direct_confidence = match_benchmark(candidates, queryset)
            self.stdout.write(
                f"④ 카탈로그 직접 매칭: {getattr(direct_match, 'name', None)} "
                f"(신뢰도 {direct_confidence:.2f}, 임계값 {MATCH_CONFIDENCE_THRESHOLD})"
            )

            if direct_confidence >= MATCH_CONFIDENCE_THRESHOLD:
                self.stdout.write(self.style.SUCCESS("  → 직접 매칭 성공, 대체 매칭 불필요."))
                continue

            self.stdout.write(
                f"⑤ 신뢰도 미달 - 추정치 기반 대체 매칭 시도 중"
                f"(다나와 검색 완화 임계값 {_SUBSTITUTION_REFERENCE_MATCH_CONFIDENCE})..."
            )
            for candidate in candidates:
                category_key = category.lower()
                cache_hit = DiscontinuedPart.objects.filter(
                    category=category_key, source_query__iexact=candidate,
                ).first()
                if cache_hit:
                    self.stdout.write(f"  '{candidate}' → 캐시 히트(이미 스크래핑된 단종 부품, 재사용)")
                else:
                    self.stdout.write(f"  '{candidate}' → 캐시에 없음, 다나와에서 새로 검색합니다...")

                ref_score = _estimate_reference_score(candidate, category)
                if ref_score is None:
                    if cache_hit:
                        self.stdout.write(
                            f"    → 참고 점수를 못 구함. 매칭된 상품: '{cache_hit.name}', "
                            f"저장된 스펙: {cache_hit.specs}"
                        )
                    else:
                        self.stdout.write("    → 참고 점수를 못 구함(다나와에서 못 찾았거나 스펙 파싱 실패)")
                    from apps.builds.services.external import debug_fetch_raw_spec_tokens
                    raw = debug_fetch_raw_spec_tokens(candidate)
                    self.stdout.write(f"    [원본 확인] URL: {raw['detail_url']}")
                    self.stdout.write(f"    [원본 확인] 상세 스펙 원문: {raw['raw_spec_line']!r}")
                    self.stdout.write(f"    [원본 확인] 토큰 목록: {raw['tokens']}")
                    continue
                self.stdout.write(f"    → 추정 참고 점수: {ref_score}")
                covered = queryset.filter(benchmark_score__gte=ref_score).count()
                self.stdout.write(f"    카탈로그에 이 점수 이상인 {label}: {covered}개 "
                                   f"(전체 {queryset.count()}개 중 benchmark_score 있는 건 "
                                   f"{queryset.exclude(benchmark_score__isnull=True).count()}개)")
                if covered == 0:
                    self.stdout.write(self.style.WARNING(
                        "    → 대체 매칭 실패 이유: 카탈로그에 이 점수 이상인 부품이 없음"
                        "(benchmark_score 커버리지 부족 가능성 - estimate_cpu/gpu_benchmark_scores를 먼저 돌려보세요)"
                    ))

            final_match, final_confidence, substituted = match_benchmark_with_substitution(
                candidates, queryset, category=category,
            )
            if final_match:
                self.stdout.write(self.style.SUCCESS(
                    f"  최종 결과: {final_match.name} (대체매칭={substituted}, 신뢰도={final_confidence:.2f})"
                ))
            else:
                self.stdout.write(self.style.ERROR("  최종 결과: 매칭 실패(None) - 위 이유들 중 하나입니다."))
