from django.contrib import admin
from .models import BuildSession, BuildSessionGame, BuildSnapshot


class BuildSnapshotInline(admin.TabularInline):
    model = BuildSnapshot
    extra = 0
    readonly_fields = ("step_type", "total_price_krw", "is_current", "created_at")


@admin.register(BuildSession)
class BuildSessionAdmin(admin.ModelAdmin):
    list_display = ("id", "status", "budget_krw", "placement_option", "rgb_option", "cooling_option", "created_at")
    list_filter = ("status", "placement_option", "rgb_option", "cooling_option")
    inlines = [BuildSnapshotInline]


@admin.register(BuildSessionGame)
class BuildSessionGameAdmin(admin.ModelAdmin):
    list_display = ("build_session", "game", "added_via", "added_at")


@admin.register(BuildSnapshot)
class BuildSnapshotAdmin(admin.ModelAdmin):
    list_display = ("build_session", "step_type", "total_price_krw", "is_current", "created_at")
    list_filter = ("step_type", "is_current")
