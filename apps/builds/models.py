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
    psu = models.ForeignKey(PartPSU, null=True, on_delete=models.PROTECT, related_name="+")
    cooler = models.ForeignKey(PartCooler, null=True, on_delete=models.PROTECT, related_name="+")
    case = models.ForeignKey(PartCase, null=True, on_delete=models.PROTECT, related_name="+")

    total_price_krw = models.PositiveIntegerField()
    estimated_fps_summary = models.JSONField(null=True, blank=True)  # Gemini FPS 계산 결과 캐시
    explanation_text = models.TextField(blank=True)  # Gemini 견적 해설 문구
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
            "ram": self.ram, "storage": self.storage, "psu": self.psu,
            "cooler": self.cooler, "case": self.case,
        }
