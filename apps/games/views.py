"""
근거: API명세서.md 3.1 게임 검색
관련 요구사항: SIR-001(Elasticsearch 게임명 검색·매칭), SFR-002
"""
import logging
from rest_framework import generics
from rest_framework.views import APIView
from rest_framework.response import Response
from drf_spectacular.utils import extend_schema, OpenApiParameter
from .models import Game, UsageProfile
from .serializers import GameSearchResultSerializer, UsageProfileSerializer
from .services.elasticsearch_client import search_games
from apps.builds.services.steam import fetch_steam_search_suggestions
from apps.builds.services.external import resolve_game_alias, resolve_natural_language_game_query

logger = logging.getLogger(__name__)


class GameSearchView(generics.ListAPIView):
    """
    GET /api/v1/games/search?q={query}

    처리 순서(확정, SIR-001 구현 완료):
      1. **Elasticsearch 검색(1순위)** — 오타 보정(fuzziness)과 부분일치(edge_ngram)를 지원한다.
         ES가 꺼져 있거나 오류가 나면 예외 없이 빈 결과만 돌아오고 아래 2번으로 자동 폴백한다.
      2. ES 결과가 없으면 로컬 DB LIKE 검색 + Steam 실시간 검색(storesearch API)을 합친다.
      3. 그래도 결과가 없으면 — 입력을 "데바데" 같은 한글 줄임말/은어로 보고
         (a) 수동 별칭 테이블, (b) Gemini 순으로 정식 타이틀을 알아낸 뒤
         그 타이틀로 Steam을 다시 검색한다(자연어 기반 게임 검색).

    로컬 DB에 없던 게임이 검색에 나와도 더 이상 그 자리에서 저장하지 않는다
    (2026.07 확정, 실사용자 지적) — 예전엔 검색어를 한 글자 칠 때마다 뜨는
    자동완성 후보까지 전부 DB에 쌓여서, 실제로 고르지도 않은 게임이 테이블에
    잔뜩 쌓이는 문제가 있었다. 이제 검색 결과는 저장 안 된(unsaved) Game
    인스턴스로만 만들어서 보여주고, 실제로 "이 게임으로 견적을 만들어줘"라고
    선택했을 때(BuildCreateView)만 그 시점에 DB에 만든다.
    """

    serializer_class = GameSearchResultSerializer

    @extend_schema(parameters=[OpenApiParameter(name="q", description="검색어", required=True, type=str)])
    def get(self, request, *args, **kwargs):
        return self.list(request, *args, **kwargs)

    def _merge_steam_results(self, query: str, add) -> None:
        for item in fetch_steam_search_suggestions(query):
            app_id = str(item.get("id") or "").strip()
            name = (item.get("name") or "").strip()
            if not app_id or not name:
                continue

            # *** 확정(2026.07): DB에 이미 있으면(과거에 실제로 선택돼서 저장된 게임)
            # 그 실제 레코드를 그대로 쓰고, 없으면 저장하지 않은(unsaved) Game
            # 인스턴스만 임시로 만들어서 보여준다 — 검색만으로는 DB에 아무것도 안 남는다. ***
            game = Game.objects.filter(steam_app_id=app_id).first()
            if game is None:
                steam_platforms = item.get("platforms", {}) or {}
                game = Game(
                    steam_app_id=app_id,
                    title=name,
                    header_image=item.get("tiny_image", ""),
                    platform_windows=bool(steam_platforms.get("windows", True)),
                    platform_mac=bool(steam_platforms.get("mac", False)),
                    platform_linux=bool(steam_platforms.get("linux", False)),
                )
            add(game)

    def get_queryset(self):
        query = self.request.query_params.get("q", "").strip()
        if not query:
            return []

        local_matches: list = []
        seen_app_ids: set = set()

        # *** 중복 버그 수정 ***
        # 이전에는 Steam 쪽(known_app_ids)과 ES/DB 쪽(seen_ids)이 서로 다른 집합으로
        # 중복을 체크해서, Steam이 이미 추가한 게임을 ES/DB가 다시 추가하는 경우가
        # 있었다(프론트 콘솔의 "same key" 경고가 이 증상이었다). 이제 전부 이 _add
        # 하나로만 추가·중복체크한다.
        # *** 확정(2026.07): 검색 결과가 더 이상 항상 DB에 저장된 게 아니라서(저장
        # 안 된 Game 인스턴스는 id가 전부 None), id 대신 steam_app_id로 중복을 걸러야 한다. ***
        def _add(game: Game) -> None:
            if game.steam_app_id not in seen_app_ids:
                local_matches.append(game)
                seen_app_ids.add(game.steam_app_id)

        # 1. Steam 실시간 검색을 가장 먼저 확보한다(*** 이전 버그: ES/DB를 먼저 채우고
        #    Steam을 맨 나중에 붙이는 순서였는데, 결과를 20개로 자르는 시점에 ES/DB가
        #    이미 자리를 다 채워버려서 Steam이 실제로 찾아온 "새 게임"이 통째로 잘려나가는
        #    경우가 있었다. 이게 "이미 등록된 게임만 나온다(화이트리스트처럼 보인다)"는
        #    증상으로 나타났다. Steam은 결과 개수가 보통 많지 않아 먼저 넣어도 안전하다. ***)
        self._merge_steam_results(query, _add)

        # 2. Elasticsearch로 보강(오타 보정, 관련도 순)
        es_game_ids = search_games(query)
        if es_game_ids:
            games_by_id = Game.objects.in_bulk(es_game_ids)
            for gid in es_game_ids:
                game = games_by_id.get(gid)
                if game:
                    _add(game)

        # 3. 로컬 DB LIKE 검색으로 마저 보강
        for game in Game.objects.filter(title__icontains=query)[:20]:
            _add(game)

        # 4. 그래도 하나도 없으면 "배틀그라운드" 같은 한글 줄임말/은어로 보고 재해석한다.
        if not local_matches:
            resolved_title = resolve_game_alias(query) or resolve_natural_language_game_query(query)
            if resolved_title:
                self._merge_steam_results(resolved_title, _add)

        return local_matches[:20]

    def list(self, request, *args, **kwargs):
        queryset = self.get_queryset()
        serializer = self.get_serializer(queryset, many=True)
        return Response({"success": True, "data": {"results": serializer.data}, "error": None})


class ImageProxyView(APIView):
    """
    프론트엔드가 Steam 이미지를 <img src>로 직접 못 불러올 때(CORS/핫링크 제한 등)
    대비한 이미지 프록시. base64로 인코딩된 원본 이미지 URL을 받아 서버가 대신
    요청해서 그대로 돌려준다.

    GET /api/v1/images/proxy/{base64_encoded_url}

    보안: 아무 URL이나 프록시하면 오픈 프록시가 되므로, 허용된 이미지 호스트만 통과시킨다.
    """

    _ALLOWED_IMAGE_HOSTS = {
        "cdn.akamai.steamstatic.com",
        "steamcdn-a.akamaihd.net",
        "shared.akamai.steamstatic.com",
    }

    def get(self, request, encoded_url):
        import base64
        from urllib.parse import urlparse
        import requests as _requests
        from django.http import HttpResponse, HttpResponseBadRequest

        try:
            padded = encoded_url + "=" * (-len(encoded_url) % 4)
            raw_url = base64.b64decode(padded).decode("utf-8")
        except Exception:
            return HttpResponseBadRequest("잘못된 이미지 요청입니다.")

        host = urlparse(raw_url).hostname or ""
        if host not in self._ALLOWED_IMAGE_HOSTS:
            return HttpResponseBadRequest("허용되지 않은 이미지 소스입니다.")

        # *** Steam API 호출 때와 같은 이유: 기본 User-Agent("python-requests/x.x")로
        # 요청하면 Steam CDN이 차단하는 경우가 있어 브라우저처럼 보이는 헤더를 명시한다. ***
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            ),
            "Referer": "https://store.steampowered.com/",
        }
        try:
            resp = _requests.get(raw_url, headers=headers, timeout=5)
            resp.raise_for_status()
        except _requests.RequestException as exc:
            logger.warning("이미지 프록시 실패(url=%s): %s", raw_url, exc)
            return HttpResponse(status=502)

        return HttpResponse(resp.content, content_type=resp.headers.get("Content-Type", "image/jpeg"))


class UsageProfileListView(generics.ListAPIView):
    """
    GET /api/v1/games/usage-profiles — [v3.0 신설] 기능2/기능5-2

    PC 용도(목적) 5종 목록. 게임명 대신(또는 함께) 선택할 수 있는 입력값을
    프론트엔드가 체크박스 등으로 보여줄 때 쓴다.
    """

    queryset = UsageProfile.objects.all()
    serializer_class = UsageProfileSerializer
    pagination_class = None
