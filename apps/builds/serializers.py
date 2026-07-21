"""근거: API명세서.md 3.2~3.10 요청/응답 스키마"""
from rest_framework import serializers
from .models import BuildSession
from apps.parts.serializers import BuildPartsSerializer


class BuildCreateRequestSerializer(serializers.Serializer):
    game_ids = serializers.ListField(child=serializers.IntegerField(), min_length=1)
    budget_krw = serializers.IntegerField(min_value=1)
    placement_option = serializers.ChoiceField(choices=BuildSession.Placement.choices)
    rgb_option = serializers.ChoiceField(choices=BuildSession.RGBOption.choices)
    cooling_option = serializers.ChoiceField(choices=BuildSession.CoolingOption.choices)


class FrameUpgradeRequestSerializer(serializers.Serializer):
    monitor_refresh_rate_hz = serializers.IntegerField(min_value=30, max_value=360)


class CapacityUpgradeRequestSerializer(serializers.Serializer):
    target = serializers.ChoiceField(choices=["ram", "storage"])


class AddGameRequestSerializer(serializers.Serializer):
    game_id = serializers.IntegerField()


class BuildResultSerializer(serializers.Serializer):
    """API명세서.md 3.2 응답 스키마(성공 케이스)"""

    build_session_id = serializers.IntegerField()
    status = serializers.CharField()
    budget_krw = serializers.IntegerField()
    total_price_krw = serializers.IntegerField(required=False)
    shortfall_krw = serializers.IntegerField(required=False)
    parts = BuildPartsSerializer(required=False)
    message = serializers.CharField(required=False)
    minimum_spec_price_krw = serializers.IntegerField(required=False)
