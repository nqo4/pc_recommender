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
    # [신설, 2026.07] PC 용도별 SSD+HDD 조합 저장 기능 — HDD가 필요 없는 용도(대부분)는
    # null로 나온다(견적에 HDD를 안 넣었다는 뜻이지 데이터 누락이 아니다).
    storage_hdd = PartStorageSerializer(required=False, allow_null=True)
    psu = PartPSUSerializer()
    cooler = PartCoolerSerializer()
    case = PartCaseSerializer()
