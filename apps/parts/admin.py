from django.contrib import admin
from .models import (
    PartCPU, PartGPU, PartRAM, PartStorage,
    PartMotherboard, PartPSU, PartCooler, PartCase, BenchmarkFpsReference,
)


@admin.register(PartCPU)
class PartCPUAdmin(admin.ModelAdmin):
    list_display = ("name", "socket", "benchmark_score", "price_krw", "price_source")
    list_filter = ("socket", "manufacturer")
    search_fields = ("name",)


@admin.register(PartGPU)
class PartGPUAdmin(admin.ModelAdmin):
    list_display = ("name", "length_mm", "recommended_psu_w", "price_krw", "price_source")
    search_fields = ("name",)


@admin.register(PartRAM)
class PartRAMAdmin(admin.ModelAdmin):
    list_display = ("name", "ddr_type", "capacity_gb", "heatsink_height_mm", "price_krw")


@admin.register(PartStorage)
class PartStorageAdmin(admin.ModelAdmin):
    list_display = ("name", "type", "capacity_gb", "price_krw")


@admin.register(PartMotherboard)
class PartMotherboardAdmin(admin.ModelAdmin):
    list_display = ("name", "socket", "ram_type", "form_factor", "price_krw")
    list_filter = ("socket", "ram_type", "form_factor")


@admin.register(PartPSU)
class PartPSUAdmin(admin.ModelAdmin):
    list_display = ("name", "wattage_w", "length_mm", "form_factor", "price_krw")


@admin.register(PartCooler)
class PartCoolerAdmin(admin.ModelAdmin):
    list_display = ("name", "cooling_type", "height_mm", "radiator_size_mm", "ram_clearance_mm", "has_rgb")
    list_filter = ("cooling_type", "has_rgb")


@admin.register(PartCase)
class PartCaseAdmin(admin.ModelAdmin):
    list_display = ("name", "supported_form_factors", "max_gpu_length_mm", "has_rgb_panel")
    list_filter = ("has_rgb_panel",)


@admin.register(BenchmarkFpsReference)
class BenchmarkFpsReferenceAdmin(admin.ModelAdmin):
    list_display = ("cpu", "gpu", "game", "resolution", "estimated_fps", "data_source")
    list_filter = ("resolution", "data_source")
