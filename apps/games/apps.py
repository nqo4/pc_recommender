from django.apps import AppConfig


class GamesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.games"
    label = "games"

    def ready(self):
        from . import signals  # noqa: F401 — 시그널 등록을 위해 임포트만 하면 된다
