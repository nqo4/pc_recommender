"""
Django settings for pc_recommender project.
근거: 게임기반-PC사양추천-기획서.md 3장(시스템 아키텍처), DB스키마설계서.md
"""
import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# .env 파일을 os.environ으로 로드한다.
# (이 줄이 빠지면 .env를 아무리 수정해도 아래 os.environ.get()들이 전부 기본값만 읽는다 — 실제 발생했던 버그)
load_dotenv(BASE_DIR / ".env")

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-secret-key-change-in-production")
DEBUG = os.environ.get("DJANGO_DEBUG", "True") == "True"
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "*").split(",")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",  # ArrayField 등 postgres 전용 필드 사용 (DB스키마설계서 3.9, 3.10)
    "rest_framework",
    "drf_spectacular",  # QUR-001: API 문서 자동화
    "apps.games",
    "apps.parts",
    "apps.builds",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# ECR-002: PostgreSQL 주 데이터베이스 (+ pgvector 확장은 기능7 Text-to-Build 단계에서 필요)
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("DB_NAME", "pc_recommender"),
        "USER": os.environ.get("DB_USER", "postgres"),
        "PASSWORD": os.environ.get("DB_PASSWORD", "postgres"),
        "HOST": os.environ.get("DB_HOST", "localhost"),
        "PORT": os.environ.get("DB_PORT", "5432"),
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "ko-kr"
TIME_ZONE = "Asia/Seoul"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- DRF / API 명세서.md 1장(공통 응답 포맷) 관련 설정 ---
REST_FRAMEWORK = {
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "EXCEPTION_HANDLER": "config.exceptions.custom_exception_handler",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "게임 기반 PC 사양 추천 시스템 API",
    "DESCRIPTION": "API명세서.md 기준 자동 생성 스키마",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

# --- 외부 API 연동 키 (SER-001: 환경변수로 관리, 소스코드에 값 직접 기입 금지) ---
STEAM_API_KEY = os.environ.get("STEAM_API_KEY", "")
DANAWA_SCRAPER_USER_AGENT = os.environ.get("DANAWA_SCRAPER_USER_AGENT", "")
NAVER_SHOPPING_CLIENT_ID = os.environ.get("NAVER_SHOPPING_CLIENT_ID", "")
NAVER_SHOPPING_CLIENT_SECRET = os.environ.get("NAVER_SHOPPING_CLIENT_SECRET", "")
# BuildCores는 REST API가 아니라 OpenDB(GitHub) 미러링 방식이라 인증이 필수는 아니다.
# 다만 GitHub API 호출 한도가 낮아(비인증 60회/시간) 미러링 시 rate limit에 걸릴 수 있어
# 개인 GitHub Personal Access Token을 선택적으로 쓸 수 있게 남겨둔다.
BUILDCORES_GITHUB_TOKEN = os.environ.get("BUILDCORES_GITHUB_TOKEN", "")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")

# --- SIR-001: Elasticsearch 게임명 검색 ---
# 비워두면(기본값) Elasticsearch 없이도 동작한다(games/views.py가 DB+Steam 검색으로 폴백).
ELASTICSEARCH_URL = os.environ.get("ELASTICSEARCH_URL", "http://localhost:9200")
ELASTICSEARCH_INDEX_GAMES = "games"

# --- 가격 소스 우선순위 ---
# *** 확정(2026.07, 다나와 단일소스 전환): 네이버쇼핑 폴백을 제거하고 다나와
# 스크래핑 단일 소스로 전환한다. 컴퓨존을 대체/보완 소스로 검토 중이며, 다나와
# 단독 매칭 실패율이 실제로 높게 나오면(기획서 9장 리스크로 기록됨) 컴퓨존
# 스크래퍼를 우선순위 높여서 추가할 예정이다. ***
PRICE_SOURCE_PRIORITY = ["danawa"]
SPEC_SOURCE_PRIORITY = ["buildcores", "naver_shopping", "danawa", "mediawiki"]

# --- DAR-004 캐시 TTL 정책 (초 단위) ---
CACHE_TTL_PRICE_SECONDS = 60 * 60 * 24            # 가격: 1일 이내
CACHE_TTL_BENCHMARK_SECONDS = 60 * 60 * 24 * 60    # 벤치마크/성능: 30~90일 → 중간값 60일로 기본 설정
CACHE_TTL_GAME_REQUIREMENT_SECONDS = 60 * 60 * 24 * 60  # 게임 요구사양: 60일 이상
