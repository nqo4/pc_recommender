from django.contrib import admin
from .models import Game, GameRequirement, UsageProfile


@admin.register(Game)
class GameAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "steam_app_id", "updated_at")
    search_fields = ("title", "steam_app_id")


@admin.register(GameRequirement)
class GameRequirementAdmin(admin.ModelAdmin):
    list_display = ("game", "spec_tier", "match_status", "parsed_at")
    list_filter = ("spec_tier", "match_status")


@admin.register(UsageProfile)
class UsageProfileAdmin(admin.ModelAdmin):
    list_display = (
        "display_name", "code", "cpu_benchmark_score_required",
        "gpu_benchmark_score_required", "ram_gb_required", "ssd_gb_required", "hdd_gb_required",
    )
