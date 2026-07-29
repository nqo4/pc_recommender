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
        # 최소사양 폐기(2026.07 확정): 더 이상 조회·저장하지 않는다. 기존 DB 행/제약조건
        # 호환을 위해 choice 자체는 남겨두되(마이그레이션 불필요), sync_game_requirements는
        # RECOMMENDED만 채우고 예산/타협 로직도 전부 추천사양 기준으로 동작한다.
        MINIMUM = "minimum", "최소사양(미사용)"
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


class UsageProfile(models.Model):
    """
    [v3.0 신설] PC 용도(목적) 입력 — 기능2, 기능5-2.
    게임명 대신(또는 함께) 선택 가능한 입력값. Steam 파싱 없이 큐레이션된
    고정 사양이므로 GameRequirement처럼 raw_text/match_status 같은 파싱
    관련 필드는 두지 않는다. 게임 요구사양과 완전히 동일한 4개 필드
    (cpu/gpu 벤치마크 점수, ram/storage 용량)를 가지므로, 게임+용도를
    함께 선택했을 때 기존 merge_game_requirements(최댓값 통합) 로직을
    그대로 재사용할 수 있다.
    """

    class Code(models.TextChoices):
        OFFICE = "office", "문서작업/인터넷"
        VIDEO_EDITING = "video_editing", "영상편집"
        RENDERING_3D = "3d_rendering", "3D 렌더링/모델링"
        STREAMING = "streaming", "방송/스트리밍"
        DEVELOPMENT = "development", "개발·컴파일"
        GAMING = "gaming", "게임"  # [신설, 2026.07] 게임명 검색 대신 "게임"이라는 범용 용도로도 선택 가능하게

    class DataSource(models.TextChoices):
        RESEARCH = "research", "자체 리서치"
        PUBLIC_BENCHMARK = "public_benchmark", "공개 벤치마크 참고(PugetBench 등)"

    code = models.CharField(max_length=32, choices=Code.choices, unique=True)
    display_name = models.CharField(max_length=100)
    description = models.TextField(blank=True)

    # GameRequirement의 matched_cpu/matched_gpu(실제 부품 FK) 대신, 큐레이션된
    # 벤치마크 점수 하한을 직접 저장한다(파싱 대상이 아니므로 매칭 과정이 없다).
    cpu_benchmark_score_required = models.IntegerField(null=True, blank=True)
    gpu_benchmark_score_required = models.IntegerField(null=True, blank=True)
    ram_gb_required = models.IntegerField(null=True, blank=True)
    # *** 확정(2026.07, 실사용자 지적): 예전엔 storage_gb_required 하나로만 저장장치
    # 용량을 요구했는데, "게임 요구사양(대개 낮게 잡힘 또는 아예 없음)만 있으면
    # 카탈로그 전체에서 가장 싼(예: 64GB) 저장장치가 그대로 뽑히는" 문제가 있었다.
    # PC 용도별로 SSD/HDD 요구 용량을 따로 두면, "이 용도라면 보통 이 정도는
    # 있어야 한다"는 현실적인 하한을 걸 수 있다. ***
    ssd_gb_required = models.IntegerField(null=True, blank=True)
    hdd_gb_required = models.IntegerField(null=True, blank=True)

    data_source = models.CharField(max_length=20, choices=DataSource.choices, default=DataSource.RESEARCH)
    rationale_notes = models.TextField(blank=True, help_text="예: 'Blender Benchmark 상위 20% CPU 점수 기준'")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "usage_profile"
        ordering = ["code"]

    def __str__(self):
        return self.display_name
