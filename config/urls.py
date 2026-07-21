"""
근거: API명세서.md 2장(엔드포인트 요약), 1.1(Base URL /api/v1/)
"""
from django.contrib import admin
from django.urls import path, include
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", include("apps.games.urls")),
    path("api/v1/", include("apps.builds.urls")),
    # QUR-001: API 문서 자동화
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
]
