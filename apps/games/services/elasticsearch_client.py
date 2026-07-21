"""
Elasticsearch 기반 게임명 검색 (SIR-001)
근거: 게임기반-PC사양추천-기획서.md 3장 아키텍처, 요구사항명세서 SIR-001

*** 설계 원칙 ***
- 한국어 전용 분석기(nori 등)는 플러그인 설치가 필요해 환경 이식성이 떨어진다.
  대신 edge_ngram(부분일치/자동완성용) + fuzziness(오타 보정용) 조합으로 별도
  플러그인 없이도 한글/영문 게임명 검색이 그럭저럭 되도록 설계했다.
- Elasticsearch가 꺼져 있거나 연결 실패해도 서비스 전체가 죽으면 안 되므로,
  이 모듈의 모든 함수는 예외를 삼키고 빈 결과/False를 반환한다.
  (실제 폴백 처리는 games/views.py에서 담당)
"""
import logging

from django.conf import settings

logger = logging.getLogger(__name__)

INDEX_NAME = getattr(settings, "ELASTICSEARCH_INDEX_GAMES", "games")

_client = None  # 지연 초기화(lazy singleton) — import 시점에 ES 연결을 시도하지 않는다


def get_client():
    """
    Elasticsearch 클라이언트를 반환한다. elasticsearch 패키지가 없거나
    ELASTICSEARCH_URL이 비어있으면 None을 반환한다(호출부에서 폴백 처리).
    """
    global _client
    if _client is not None:
        return _client

    es_url = getattr(settings, "ELASTICSEARCH_URL", "")
    if not es_url:
        return None

    try:
        from elasticsearch import Elasticsearch
    except ImportError:
        logger.warning("elasticsearch 패키지가 설치되어 있지 않습니다: pip install elasticsearch")
        return None

    try:
        _client = Elasticsearch(es_url, request_timeout=5)
        return _client
    except Exception as exc:  # noqa: BLE001 — ES 연결 실패는 서비스 중단 사유가 아니다
        logger.warning("Elasticsearch 연결 실패(%s): %s", es_url, exc)
        return None


INDEX_MAPPING = {
    "settings": {
        "analysis": {
            "tokenizer": {
                "edge_ngram_tokenizer": {
                    "type": "edge_ngram",
                    "min_gram": 1,
                    "max_gram": 20,
                    "token_chars": ["letter", "digit"],
                }
            },
            "analyzer": {
                # 색인 시: 부분 문자열까지 토큰으로 쪼개서 자동완성처럼 부분일치가 되게 한다.
                "autocomplete_index": {
                    "type": "custom",
                    "tokenizer": "edge_ngram_tokenizer",
                    "filter": ["lowercase"],
                },
                # 검색 시: 사용자가 입력한 문자열은 그대로(부분 쪼개기 없이) 소문자화만 한다.
                "autocomplete_search": {
                    "type": "custom",
                    "tokenizer": "standard",
                    "filter": ["lowercase"],
                },
            },
        }
    },
    "mappings": {
        "properties": {
            "game_id": {"type": "integer"},
            "steam_app_id": {"type": "keyword"},
            "title": {
                "type": "text",
                "analyzer": "autocomplete_index",
                "search_analyzer": "autocomplete_search",
            },
            "title_raw": {"type": "keyword"},  # 정확 일치/정렬용
        }
    },
}


def ensure_index(recreate: bool = False) -> bool:
    """인덱스가 없으면 만든다. recreate=True면 있어도 지우고 새로 만든다."""
    client = get_client()
    if client is None:
        return False
    try:
        exists = client.indices.exists(index=INDEX_NAME)
        if exists and recreate:
            client.indices.delete(index=INDEX_NAME)
            exists = False
        if not exists:
            client.indices.create(index=INDEX_NAME, body=INDEX_MAPPING)
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("Elasticsearch 인덱스 생성 실패: %s", exc)
        return False


def index_game(game) -> bool:
    """게임 하나를 색인(있으면 갱신, 없으면 생성)한다."""
    client = get_client()
    if client is None:
        return False
    try:
        client.index(
            index=INDEX_NAME,
            id=str(game.id),
            document={
                "game_id": game.id,
                "steam_app_id": game.steam_app_id,
                "title": game.title,
                "title_raw": game.title,
            },
        )
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("Elasticsearch 게임 색인 실패(id=%s): %s", game.id, exc)
        return False


def delete_game(game_id) -> bool:
    client = get_client()
    if client is None:
        return False
    try:
        client.delete(index=INDEX_NAME, id=str(game_id), ignore=[404])
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("Elasticsearch 게임 삭제 실패(id=%s): %s", game_id, exc)
        return False


def search_games(query: str, size: int = 20) -> list[int]:
    """
    검색어와 일치하는 게임의 game_id 목록을 관련도 순으로 반환한다.
    ES가 꺼져 있거나 오류가 나면 빈 리스트를 반환한다(호출부가 DB 검색으로 폴백).
    """
    client = get_client()
    if client is None or not query:
        return []
    try:
        resp = client.search(
            index=INDEX_NAME,
            size=size,
            query={
                "bool": {
                    "should": [
                        {"match": {"title": {"query": query}}},
                        {"match": {"title": {"query": query, "fuzziness": "AUTO"}}},
                    ]
                }
            },
        )
        return [hit["_source"]["game_id"] for hit in resp["hits"]["hits"]]
    except Exception as exc:  # noqa: BLE001
        logger.warning("Elasticsearch 검색 실패(query=%r): %s", query, exc)
        return []
