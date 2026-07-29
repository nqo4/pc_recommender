from rest_framework import serializers
from .models import Game, GameRequirement, UsageProfile

# Steam은 app_id만 있으면 항상 이 규칙으로 헤더 이미지에 접근할 수 있어(추가 API 호출 불필요),
# 저장된 값이 비어있을 때만 이 템플릿으로 대체한다.
STEAM_HEADER_IMAGE_TEMPLATE = "https://cdn.akamai.steamstatic.com/steam/apps/{app_id}/header.jpg"


class GameSearchResultSerializer(serializers.ModelSerializer):
    """
    API명세서.md 3.1 게임 검색 응답 스키마

    *** 필드명 참고 ***
    프론트엔드(BuildCreate.tsx)가 이미지 필드명으로 `header_image`를, 플랫폼 지원 여부로
    `platforms: {windows, mac, linux}` 형태를 기대하고 있어서 그 모양대로 내려준다.
    """

    game_id = serializers.IntegerField(source="id", allow_null=True)
    image_url = serializers.SerializerMethodField()
    header_image = serializers.SerializerMethodField()
    platforms = serializers.SerializerMethodField()

    class Meta:
        model = Game
        fields = ["game_id", "steam_app_id", "title", "image_url", "header_image", "platforms", "release_date"]

    def get_image_url(self, obj: Game) -> str:
        return obj.header_image or STEAM_HEADER_IMAGE_TEMPLATE.format(app_id=obj.steam_app_id)

    def get_header_image(self, obj: Game) -> str:
        return obj.header_image or STEAM_HEADER_IMAGE_TEMPLATE.format(app_id=obj.steam_app_id)

    def get_platforms(self, obj: Game) -> dict:
        return {
            "windows": obj.platform_windows,
            "mac": obj.platform_mac,
            "linux": obj.platform_linux,
        }


class GameRequirementSerializer(serializers.ModelSerializer):
    class Meta:
        model = GameRequirement
        fields = [
            "id", "spec_tier", "os_text", "matched_cpu", "matched_gpu",
            "ram_gb_required", "storage_gb_required", "match_status", "match_confidence",
        ]


class UsageProfileSerializer(serializers.ModelSerializer):
    """[v3.0 신설] 기능2/기능5-2: PC 용도(목적) 목록 응답."""

    class Meta:
        model = UsageProfile
        fields = ["id", "code", "display_name", "description"]
