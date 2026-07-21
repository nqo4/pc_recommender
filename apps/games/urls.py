from django.urls import path, re_path
from .views import GameSearchView, ImageProxyView

urlpatterns = [
    path("games/search", GameSearchView.as_view(), name="game-search"),
    path("games/search/", GameSearchView.as_view(), name="game-search-slash"),
    # <path:...>로 받아야 base64 인코딩된 URL에 슬래시(/)가 섞여 있어도 라우팅이 깨지지 않는다.
    re_path(r"^images/proxy/(?P<encoded_url>.+)$", ImageProxyView.as_view(), name="image-proxy"),
]
