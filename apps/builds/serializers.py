"""근거: API명세서.md 3.2~3.10 요청/응답 스키마"""
from rest_framework import serializers
from .models import BuildSession
from .services.budget import NEGOTIATION_ORDER
from apps.parts.serializers import BuildPartsSerializer


class BuildCreateRequestSerializer(serializers.Serializer):
    # [v3.0 변경] game_ids 단독 필수(min_length=1) → game_ids/usage_profile_ids 중
    # 최소 하나는 있어야 한다(기능2: 게임 대신 또는 함께 용도 입력 가능).
    game_ids = serializers.ListField(child=serializers.IntegerField(), required=False, default=list)
    usage_profile_ids = serializers.ListField(child=serializers.IntegerField(), required=False, default=list)
    budget_krw = serializers.IntegerField(min_value=1)
    placement_option = serializers.ChoiceField(choices=BuildSession.Placement.choices)
    rgb_option = serializers.ChoiceField(choices=BuildSession.RGBOption.choices)
    cooling_option = serializers.ChoiceField(choices=BuildSession.CoolingOption.choices)

    def validate(self, attrs):
        if not attrs.get("game_ids") and not attrs.get("usage_profile_ids"):
            raise serializers.ValidationError("game_ids 또는 usage_profile_ids 중 하나는 반드시 입력해야 합니다.")
        return attrs


class FrameUpgradeRequestSerializer(serializers.Serializer):
    monitor_refresh_rate_hz = serializers.IntegerField(min_value=30, max_value=360)


class CapacityUpgradeRequestSerializer(serializers.Serializer):
    # RAM/저장장치만 대상(확정, 2026.07 재확인). 메인보드는 일부러 뺐다 — 메인보드
    # 가격 차이는 전원부 품질/확장 슬롯/편의 기능(랜 속도, WiFi) 위주라 이 앱이
    # 측정하는 "성능"(벤치마크→FPS, RAM 속도, 저장장치 인터페이스)과 인과관계가
    # 없다. "더 비싼 메인보드 = 더 잘 돌아가는 게임"이 성립하지 않아 트랙A(호환성
    # 게이트) 밖에서 다룰 근거가 없다.
    target = serializers.ChoiceField(choices=["ram", "storage"])


class NegotiateRequestSerializer(serializers.Serializer):
    """
    [신설, 2026.07 실사용자 요청] 4.2 타협 — 예전엔 4단계를 자동으로 전부 훑었는데,
    이제 사용자가 "이 중 어떤 걸 포기할지" 직접 하나 고를 수 있다. stage를 안 보내면
    기존 동작(4단계 자동 순차 적용) 그대로 유지된다(하위 호환).
    """
    stage = serializers.ChoiceField(choices=NEGOTIATION_ORDER, required=False, allow_null=True, default=None)


class AIReviewApplyRequestSerializer(serializers.Serializer):
    """
    [수정, 2026.07] AI 종합 검수 (ai_review_feedback) 의 이슈 중 하나를 사용자가
    선택해서 적용할 때 쓴다. category 는 어느 부품을 바꿀지, choice 는 세 가지
    옵션 중 하나를 정한다:
    - cost_performance: 가성비 우선 (제안된 부품으로 변경)
    - performance: 성능용 우선 (현재 부품 유지)
    - keep_current: 현 부품 유지 (변경 없음)
    """
    category = serializers.ChoiceField(choices=["cpu", "gpu", "motherboard", "ram", "storage", "psu", "cooler", "case"])
    choice = serializers.ChoiceField(
        choices=[
            ("cost_performance", "가성비 우선 (제안된 부품으로 변경)"),
            ("performance", "성능용 우선 (현재 부품 유지)"),
            ("keep_current", "현 부품 유지 (변경 없음)"),
        ]
    )


class AddGameRequestSerializer(serializers.Serializer):
    game_id = serializers.IntegerField()


class SelectQuoteRequestSerializer(serializers.Serializer):
    """[v3.0 신설, SFR-007] 최초 결과 화면의 두 견적 카드 중 하나를 선택한다."""

    quote_type = serializers.ChoiceField(choices=["minimum", "budget_max"])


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


# ---------------------------------------------------------------------------
# [신설] 보유 부품 기반 견적 — 카테고리별 자유 텍스트 + 예산 입력, 매칭 확인 후 견적.
# ---------------------------------------------------------------------------

_OWNED_PART_CATEGORIES = ("cpu", "gpu", "motherboard", "ram", "storage", "psu", "cooler", "case")


class OwnedPartsResolveRequestSerializer(serializers.Serializer):
    """카테고리별로 사용자가 입력한 자유 텍스트(안 채운 칸은 빈 문자열/생략 = 새로 구매)."""
    cpu = serializers.CharField(required=False, allow_blank=True, default="")
    gpu = serializers.CharField(required=False, allow_blank=True, default="")
    motherboard = serializers.CharField(required=False, allow_blank=True, default="")
    ram = serializers.CharField(required=False, allow_blank=True, default="")
    storage = serializers.CharField(required=False, allow_blank=True, default="")
    psu = serializers.CharField(required=False, allow_blank=True, default="")
    cooler = serializers.CharField(required=False, allow_blank=True, default="")
    case = serializers.CharField(required=False, allow_blank=True, default="")
    budget_krw = serializers.IntegerField(min_value=0)


class OwnedPartCandidateSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    confidence = serializers.FloatField()
    source = serializers.ChoiceField(choices=["catalog", "discontinued"])


class OwnedPartResolveResultSerializer(serializers.Serializer):
    category = serializers.CharField()
    input = serializers.CharField(allow_blank=True)
    candidates = OwnedPartCandidateSerializer(many=True)
    needs_scrape = serializers.BooleanField()


class OwnedPartChoiceSerializer(serializers.Serializer):
    """사용자가 확인 화면에서 최종 선택한 값. 빈 칸/새로구매는 source=buy_new."""
    source = serializers.ChoiceField(choices=["catalog", "discontinued", "buy_new"])
    id = serializers.IntegerField(required=False)


class OwnedPartsConfirmRequestSerializer(serializers.Serializer):
    budget_krw = serializers.IntegerField(min_value=0)
    cpu = OwnedPartChoiceSerializer(required=False)
    gpu = OwnedPartChoiceSerializer(required=False)
    motherboard = OwnedPartChoiceSerializer(required=False)
    ram = OwnedPartChoiceSerializer(required=False)
    storage = OwnedPartChoiceSerializer(required=False)
    psu = OwnedPartChoiceSerializer(required=False)
    cooler = OwnedPartChoiceSerializer(required=False)
    case = OwnedPartChoiceSerializer(required=False)
