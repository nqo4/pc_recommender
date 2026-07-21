"""
근거: DB스키마설계서.md 3.1(game), 3.2(game_requirement)
관련 요구사항: SFR-001, SFR-002, SIR-001, DAR-001, DAR-004
"""
from django.db import models


class Game(models.Model):
    steam_app_id = models.CharField(max_length=32, unique=True)
    title = models.CharField(max_length=255)
    # SIR-001: Elasticsearch가 검색을 전담하지만, DB 자체 보조 검색/정렬용으로 정규화 필드를 둔다.
    title_normalized = models.CharField(max_length=255, blank=True, db_index=True)
    # *** 실제 DB 테이블에는 이미 header_image 컬럼(NOT NULL)이 있었는데 모델에 없어서
    # 새 게임 생성 시마다 IntegrityError가 나던 버그가 있었다. 모델에 반영하고,
    # 비워두면 Steam 헤더 이미지 URL로 자동 채워지도록 save()에서 기본값을 넣는다. ***
    header_image = models.CharField(max_length=500, blank=True, default="")
    # *** release_date도 header_image와 같은 상황이었다: 실제 DB에 이미 NOT NULL로
    # 있었는데 모델에는 없어서 IntegrityError가 났다. Steam storesearch 응답에는
    # 출시일이 안 들어있어 일단 빈 문자열 기본값으로 둔다(추후 appdetails 연동 시 채울 수 있음). ***
    release_date = models.CharField(max_length=100, blank=True, default="")
    # Steam storesearch 응답의 platforms 정보를 그대로 저장한다(신규 컬럼 — 실제 DB에
    # 미리 존재하지 않으므로 이번엔 일반적인 makemigrations/migrate로 충분하다).
    # UI에서 "이 게임은 Windows/Mac/Linux 중 어디서 도나"를 보여주는 용도이며,
    # 트랙A 호환성 검증이나 예산 분기 로직에는 관여하지 않는다.
    platform_windows = models.BooleanField(default=True)
    platform_mac = models.BooleanField(default=False)
    platform_linux = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "game"
        ordering = ["title"]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if not self.title_normalized:
            self.title_normalized = self.title.strip().lower()
        if not self.header_image and self.steam_app_id:
            self.header_image = f"https://cdn.akamai.steamstatic.com/steam/apps/{self.steam_app_id}/header.jpg"
        super().save(*args, **kwargs)


class GameRequirement(models.Model):
    class SpecTier(models.TextChoices):
        MINIMUM = "minimum", "최소사양"
        RECOMMENDED = "recommended", "추천사양"

    class MatchStatus(models.TextChoices):
        MATCHED = "matched", "매칭됨"
        UNMATCHED = "unmatched", "매칭 실패"
        MANUAL_REVIEW = "manual_review", "수동 검수 필요"
        SUBSTITUTED = "substituted", "대체 매칭(단종 제품 → BuildCores 스펙 기준 상위 제품)"

    game = models.ForeignKey(Game, related_name="requirements", on_delete=models.CASCADE)
    spec_tier = models.CharField(max_length=16, choices=SpecTier.choices)

    os_text = models.CharField(max_length=255, blank=True)
    cpu_text_raw = models.TextField(blank=True, help_text="Steam 원문 CPU 요구사항(비정형)")
    gpu_text_raw = models.TextField(blank=True, help_text="Steam 원문 GPU 요구사항(비정형)")

    # SFR-001: rapidfuzz 기반 벤치마크 매칭 결과
    matched_cpu = models.ForeignKey(
        "parts.PartCPU", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    matched_gpu = models.ForeignKey(
        "parts.PartGPU", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    ram_gb_required = models.IntegerField(null=True, blank=True)
    storage_gb_required = models.IntegerField(null=True, blank=True)
    directx_version = models.CharField(max_length=16, blank=True)

    match_confidence = models.DecimalField(max_digits=4, decimal_places=3, null=True, blank=True)
    match_status = models.CharField(
        max_length=16, choices=MatchStatus.choices, default=MatchStatus.UNMATCHED
    )

    parsed_at = models.DateTimeField(auto_now_add=True)
    # DAR-004: 게임 요구사양 원문은 60일 이상(패치 시 갱신) TTL
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "game_requirement"
        constraints = [
            models.UniqueConstraint(fields=["game", "spec_tier"], name="unique_game_spec_tier")
        ]

    def __str__(self):
        return f"{self.game.title} ({self.get_spec_tier_display()})"
