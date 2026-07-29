"""
근거: DB스키마설계서.md 3.12(build_session), 3.13(build_session_game), 3.14(build_snapshot)
관련 요구사항: SFR-006(예산 비교 분기 처리), SFR-002, SFR-005
"""
from django.db import models
from apps.games.models import Game
from apps.parts.models import (
    PartCPU, PartGPU, PartMotherboard, PartRAM, PartStorage, PartPSU, PartCooler, PartCase,
)


class BuildSession(models.Model):
    class Status(models.TextChoices):
        IN_PROGRESS = "in_progress", "진행중"
        COMPLETED = "completed", "완료"
        NO_MATCH = "no_match", "상품없음"

    class Placement(models.TextChoices):
        DESK_TOP = "책상 위", "책상 위"
        DESK_UNDER = "책상 아래", "책상 아래"
        ANY = "상관없음", "상관없음"
        MINI_PC = "미니 PC", "미니 PC"

    class RGBOption(models.TextChoices):
        VIVID = "화려", "화려"
        NORMAL = "보통", "보통"
        NONE = "없음", "없음"

    class CoolingOption(models.TextChoices):
        LIQUID = "수랭", "수랭"
        AIR = "공랭", "공랭"

    budget_krw = models.PositiveIntegerField()
    placement_option = models.CharField(max_length=16, choices=Placement.choices)
    rgb_option = models.CharField(max_length=16, choices=RGBOption.choices)
    cooling_option = models.CharField(max_length=16, choices=CoolingOption.choices)
    monitor_refresh_rate_hz = models.IntegerField(null=True, blank=True)  # 5.1 프레임 추가 시 입력
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.IN_PROGRESS)
    games = models.ManyToManyField(Game, through="BuildSessionGame", related_name="build_sessions")
    # [v3.0 신설] 게임명 대신(또는 함께) 선택 가능한 PC 용도(목적). 게임과 달리
    # "나중에 추가"하는 기능(5.3에 대응하는 것)은 기획서에 없어 through 없이
    # 단순 M2M로 둔다 — 세션 생성 시점에만 정해진다.
    usage_profiles = models.ManyToManyField(
        "games.UsageProfile", blank=True, related_name="build_sessions"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "build_session"

    def __str__(self):
        return f"BuildSession#{self.id} ({self.status})"

    @property
    def current_snapshot(self):
        return self.snapshots.filter(is_current=True).first()


class BuildSessionGame(models.Model):
    class AddedVia(models.TextChoices):
        INITIAL = "initial", "최초 선택"
        ADD_GAME = "5.3_add_game", "게임 추가(5.3)"

    build_session = models.ForeignKey(BuildSession, on_delete=models.CASCADE)
    game = models.ForeignKey(Game, on_delete=models.CASCADE)
    added_via = models.CharField(max_length=16, choices=AddedVia.choices)
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "build_session_game"
        constraints = [
            models.UniqueConstraint(fields=["build_session", "game"], name="unique_session_game")
        ]


class BuildSnapshot(models.Model):
    """
    기능6(예산 비교 분기)의 각 단계 결과를 이력으로 남긴다.
    '직전 선택으로 되돌리기'는 is_current 플래그만 옮기면 되도록 설계했다.
    """

    class StepType(models.TextChoices):
        INITIAL = "initial", "초기 추천"
        BUDGET_MAX_SELECTED = "budget_max_selected", "예산 내 최대 견적 선택"  # [v3.0 신설]
        ADD_BUDGET = "4.1_add_budget", "금액 추가"
        NEGOTIATE = "4.2_negotiate", "예산 타협"
        FRAME = "5.1_frame", "프레임 추가"
        CAPACITY = "5.2_capacity", "용량 업그레이드"
        ADD_GAME = "5.3_add_game", "게임 추가"
        REVERT = "revert", "되돌리기"

    build_session = models.ForeignKey(BuildSession, related_name="snapshots", on_delete=models.CASCADE)
    step_type = models.CharField(max_length=24, choices=StepType.choices)

    cpu = models.ForeignKey(PartCPU, null=True, on_delete=models.PROTECT, related_name="+")
    gpu = models.ForeignKey(PartGPU, null=True, on_delete=models.PROTECT, related_name="+")
    motherboard = models.ForeignKey(PartMotherboard, null=True, on_delete=models.PROTECT, related_name="+")
    ram = models.ForeignKey(PartRAM, null=True, on_delete=models.PROTECT, related_name="+")
    storage = models.ForeignKey(PartStorage, null=True, on_delete=models.PROTECT, related_name="+")
    # [신설, 2026.07] 용도별 SSD+HDD 조합 저장 기능 — storage는 주 저장장치(SSD 우선),
    # 이 필드는 선택적 보조 저장장치(주로 HDD, 대용량 아카이브용)다.
    storage_hdd = models.ForeignKey(PartStorage, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    psu = models.ForeignKey(PartPSU, null=True, on_delete=models.PROTECT, related_name="+")
    cooler = models.ForeignKey(PartCooler, null=True, on_delete=models.PROTECT, related_name="+")
    case = models.ForeignKey(PartCase, null=True, on_delete=models.PROTECT, related_name="+")

    # *** 신설(2026.07, 실사용자가 발견한 버그): 예전엔 GPU 업그레이드(5.1)를 시도할
    # 때마다 "지금 GPU"의 FPS를 Gemini에 매번 새로 물어봤다 — Gemini는 순수 계산이
    # 아니라 호출마다 답이 조금씩 달라질 수 있어서(temperature=0.2), 1단계에서
    # "146"으로 보여줬던 값이 2단계에서 같은 GPU를 다시 물어보니 "85"로 나오는
    # 식의 앞뒤 안 맞는 결과가 실제로 있었다. 이제 한 번 계산한 FPS를 스냅샷에
    # 저장해두고, 다음 단계의 "현재 FPS"는 새로 안 묻고 이 값을 그대로 이어받는다
    # — "이전 단계의 이후 FPS = 다음 단계의 이전 FPS"가 항상 보장된다. ***
    estimated_fps = models.IntegerField(null=True, blank=True)

    # *** 신설(2026.07, 실사용자 요청): 개별 호환성 검사(트랙A)로는 못 잡는
    # "가격 대비 성능 불균형"(고가 CPU에 저가 쿨러, 메인보드/RAM 등급 불일치,
    # 필요 이상으로 비싼 케이스 등)이나 게임별 특수 요구사항(L3 캐시 민감 게임 등)을
    # Gemini로 종합 검수한다. 견적 생성/업그레이드마다 자동으로 실행되고, 최종
    # 확정 전에 반드시 한 번은 거쳐야 한다(검수 자체가 필수 — 지적된 걸 전부
    # 고칠 필요는 없고, "확인은 했다"가 조건). ***
    class AIReviewStatus(models.TextChoices):
        NOT_REVIEWED = "not_reviewed", "검수 전"
        NO_ISSUES = "no_issues", "문제 없음"
        HAS_ISSUES = "has_issues", "개선 여지 있음"

    ai_review_status = models.CharField(
        max_length=16, choices=AIReviewStatus.choices, default=AIReviewStatus.NOT_REVIEWED,
    )
    ai_review_feedback = models.JSONField(null=True, blank=True)
    # [신설, 2026.07 실사용자 요청] 최초 견적/예산 내 최대 견적처럼 사용자가 아직
    # 손대지 않은 "기준 견적"에서는 반필수(critical) 이슈를 사용자가 보기 전에
    # 자동으로 반영한다 — 뭐가 왜 자동으로 바뀌었는지 투명하게 보여주기 위한 기록.
    ai_auto_applied_changes = models.JSONField(default=list, blank=True)

    total_price_krw = models.PositiveIntegerField()
    estimated_fps_summary = models.JSONField(null=True, blank=True)  # Gemini FPS 계산 결과 캐시
    explanation_text = models.TextField(blank=True)  # Gemini 견적 해설 문구
    # 트랙A 조건10(RAM↔쿨러 히트싱크 간섭) 보조 판단(기획서 v3.0 확정): BuildCores에
    # 관련 치수 데이터가 없어 트랙A가 "데이터 없으면 통과"로 처리하는 경우에 한해,
    # Gemini가 생성한 참고용 경고 문구를 담는다. 실제 호환성 판정에는 관여하지
    # 않는다(트랙A는 여전히 AI를 쓰지 않는 결정론적 필터 — apps/builds/services/track_a.py 참고).
    ram_cooler_clearance_advisory = models.TextField(blank=True)
    is_current = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "build_snapshot"
        indexes = [models.Index(fields=["build_session", "is_current"])]
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.build_session_id}-{self.step_type}-{self.total_price_krw}"

    def as_parts_dict(self):
        return {
            "cpu": self.cpu, "gpu": self.gpu, "motherboard": self.motherboard,
            "ram": self.ram, "storage": self.storage, "storage_hdd": self.storage_hdd, "psu": self.psu,
            "cooler": self.cooler, "case": self.case,
        }
