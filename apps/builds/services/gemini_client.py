"""
Gemini 2.5 Flash Lite 저수준 호출 헬퍼
근거: 게임기반-PC사양추천-기획서.md 3.1(Gemini 호출 방식 세부 설계)

*** 이 개발 환경에는 GEMINI_API_KEY가 없어 실제 호출을 확인하지 못했다. ***
*** get_client()가 None을 반환하면 상위 함수들이 알아서 폴백 처리한다.  ***
"""
import logging

from django.conf import settings

logger = logging.getLogger(__name__)

GEMINI_MODEL = "gemini-2.5-flash-lite"

_client = None  # 지연 초기화(lazy singleton)


def get_client():
    """
    google-genai 클라이언트를 반환한다. 패키지 미설치, API 키 없음, 초기화 실패 시 None.
    """
    global _client
    if _client is not None:
        return _client

    api_key = getattr(settings, "GEMINI_API_KEY", "")
    if not api_key:
        return None

    try:
        from google import genai
    except ImportError:
        logger.warning("google-genai 패키지가 설치되어 있지 않습니다: pip install google-genai")
        return None

    try:
        _client = genai.Client(api_key=api_key)
        return _client
    except Exception as exc:  # noqa: BLE001 — Gemini 초기화 실패는 서비스 중단 사유가 아니다
        logger.warning("Gemini 클라이언트 생성 실패: %s", exc)
        return None


def generate(
    prompt: str,
    *,
    temperature: float,
    max_output_tokens: int,
    json_output: bool = False,
) -> str | None:
    """
    프롬프트 하나를 Gemini에 보내고 텍스트 응답을 반환한다.
    실패(클라이언트 없음/타임아웃/API 오류)하면 None을 반환하며,
    호출부가 재시도하거나 폴백 처리하도록 맡긴다(3.1 설계).
    """
    client = get_client()
    if client is None:
        return None

    try:
        from google.genai import types

        config = types.GenerateContentConfig(
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            response_mime_type="application/json" if json_output else "text/plain",
        )
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
            config=config,
        )
        return response.text
    except Exception as exc:  # noqa: BLE001
        logger.warning("Gemini 호출 실패: %s", exc)
        return None
