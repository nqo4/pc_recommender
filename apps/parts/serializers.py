from rest_framework import serializers
from .models import (
    PartCPU, PartGPU, PartRAM, PartStorage,
    PartMotherboard, PartPSU, PartCooler, PartCase,
)


class PartCPUSerializer(serializers.ModelSerializer):
    class Meta:
        model = PartCPU
        fields = ["id", "name", "socket", "benchmark_score", "price_krw"]


class PartGPUSerializer(serializers.ModelSerializer):
    class Meta:
        model = PartGPU
        fields = ["id", "name", "vram_gb", "length_mm", "recommended_psu_w", "benchmark_score", "price_krw"]


class PartRAMSerializer(serializers.ModelSerializer):
    class Meta:
        model = PartRAM
        fields = ["id", "name", "ddr_type", "capacity_gb", "price_krw"]


class PartStorageSerializer(serializers.ModelSerializer):
    class Meta:
        model = PartStorage
        fields = ["id", "name", "type", "capacity_gb", "price_krw"]


class PartMotherboardSerializer(serializers.ModelSerializer):
    class Meta:
        model = PartMotherboard
        fields = ["id", "name", "socket", "ram_type", "form_factor", "price_krw"]


class PartPSUSerializer(serializers.ModelSerializer):
    class Meta:
        model = PartPSU
        fields = ["id", "name", "wattage_w", "length_mm", "price_krw"]


class PartCoolerSerializer(serializers.ModelSerializer):
    class Meta:
        model = PartCooler
        fields = ["id", "name", "cooling_type", "height_mm", "radiator_size_mm", "price_krw"]


class PartCaseSerializer(serializers.ModelSerializer):
    class Meta:
        model = PartCase
        fields = ["id", "name", "supported_form_factors", "max_gpu_length_mm", "price_krw"]


class BuildPartsSerializer(serializers.Serializer):
    """API명세서.md 3.2 응답의 parts 객체 형태를 그대로 재현"""

    cpu = PartCPUSerializer()
    gpu = PartGPUSerializer()
    motherboard = PartMotherboardSerializer()
    ram = PartRAMSerializer()
    storage = PartStorageSerializer()
    psu = PartPSUSerializer()
    cooler = PartCoolerSerializer()
    case = PartCaseSerializer()
