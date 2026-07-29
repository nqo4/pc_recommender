"""
[v3.0 신설, 2026.07 척도 통일 이후 갱신] PC 용도(목적) 6종 초기 데이터 시딩.

*** 확정(2026.07): 예전엔 cpu/gpu_benchmark_score_required를 전부 비워뒀다(TODO) —
실측(다나와 시네벤치)과 추정(estimate_cpu/gpu_benchmark_scores) 점수가 서로 다른
척도라 어느 쪽에 맞춰 기준값을 잡아야 할지 판단 자체가 불가능했기 때문이다
(apps/parts/services/benchmark_estimate.py 재보정 작업 참고 — 이제 두 척도가
같은 자릿수 범위로 통일됨). 이제 실제 참고치(9600X=16998, RTX 5070≈27000)를
기준으로 6개 용도에 대략적인 기준값을 채운다.

*** 여전히 손짐작 값이라는 한계는 남아있다 *** — "이 용도엔 이 정도 CPU/GPU가
필요하다"는 판단 자체는 정밀한 벤치마크 매핑표가 아니라 일반적인 통념 기준이다.
정확도를 높이려면 실제 카탈로그의 benchmark_score 분포를 확인해서 이 파일의
_PROFILES 값을 조정하는 걸 권장한다(update_or_create라 안전하게 재실행 가능).

실행: python manage.py seed_usage_profiles
"""
from django.core.management.base import BaseCommand

from apps.games.models import UsageProfile

# (code, display_name, description, cpu_score, gpu_score, ram_gb, ssd_gb, hdd_gb, rationale_notes)
# cpu_score/gpu_score는 이제 "실측 시네벤치R23/PassMark G3D 참고 스케일"로 통일된
# benchmark_score 기준이다(9600X≈17000, RTX 5070≈27000 정도가 참고 눈금).
_PROFILES = [
    (
        UsageProfile.Code.OFFICE, "문서작업/인터넷",
        "문서 작성, 웹 브라우징, 화상회의 등 사무·인터넷 용도",
        3000, 1000, 8, 256, None,
        "내장그래픽으로도 충분한 용도라 GPU 기준을 낮게 잡음(보급형 CPU 내장 그래픽도 통과하는 수준). "
        "TODO(확인 필요): 실제 카탈로그 분포 재확인 후 조정",
    ),
    (
        UsageProfile.Code.VIDEO_EDITING, "영상편집",
        "1080p~4K 영상 편집, 인코딩/렌더링을 포함한 영상 후반작업",
        15000, 20000, 32, 1024, 2048,
        "PugetBench Premiere Pro/DaVinci Resolve류 작업은 CPU/GPU 둘 다 상당한 성능을 요구. "
        "SSD는 작업 프로젝트용, HDD는 원본 촬영본 아카이브용으로 별도 배정. "
        "TODO(확인 필요): PugetBench 실제 점수 대비 매핑 재검토",
    ),
    (
        UsageProfile.Code.RENDERING_3D, "3D 렌더링/모델링",
        "Blender, Maya 등 3D 모델링·렌더링 작업",
        15000, 20000, 32, 1024, None,
        "Blender Cycles 등 GPU 렌더 비중이 큰 워크로드를 감안해 GPU 기준을 CPU와 비슷하게 잡음. "
        "TODO(확인 필요): Blender Benchmark 실측 점수 대비 매핑 재검토",
    ),
    (
        UsageProfile.Code.STREAMING, "방송/스트리밍",
        "게임 방송·인코딩을 동시에 처리하는 스트리밍 용도",
        18000, 15000, 32, 512, 4096,
        "게임 실행 + 실시간 인코딩을 동시에 하는 부하라 CPU 기준을 게임 단독보다 높게 잡음. "
        "HDD는 방송 다시보기(VOD) 로컬 저장용, 영상편집(2TB)보다 크게(4TB) 잡음. "
        "TODO(확인 필요): 인코딩 동시 부하 실측 기준 재검토",
    ),
    (
        UsageProfile.Code.DEVELOPMENT, "개발·컴파일",
        "IDE, 컨테이너, 대규모 프로젝트 컴파일 등 개발 환경",
        12000, 500, 32, 512, None,
        "컴파일은 멀티코어 CPU 의존도가 높고 GPU는 거의 안 씀(기준을 낮게 잡음). "
        "TODO(확인 필요): 코어수/멀티스레드 컴파일 벤치마크 기준 재검토",
    ),
    (
        UsageProfile.Code.GAMING, "게임",
        "특정 게임명 대신 범용적으로 '게임용 PC'를 원하는 경우",
        10000, 13000, 16, 2048, None,
        "실사용자 확정: '중상급 게이밍' 기준선(9600X~13600K급 CPU, RTX 5060 Ti 안팎 GPU 정도를 "
        "염두에 둔 값). SSD 2TB는 기본 SSD(1TB, _DEFAULT_MINIMUM_SSD_GB)에서 한 단계 올린 값 — "
        "최근 게임 용량이 커서 여러 개 설치하면 1TB로는 금방 참. "
        "TODO(확인 필요): 실제 카탈로그 분포 확인 후 미세 조정",
    ),
]


class Command(BaseCommand):
    help = "PC 용도(목적) 초기 데이터를 시딩한다(idempotent, 여러 번 실행 가능)."

    def handle(self, *args, **options):
        created_count = 0
        for code, display_name, description, cpu_score, gpu_score, ram_gb, ssd_gb, hdd_gb, notes in _PROFILES:
            _, created = UsageProfile.objects.update_or_create(
                code=code,
                defaults=dict(
                    display_name=display_name,
                    description=description,
                    cpu_benchmark_score_required=cpu_score,
                    gpu_benchmark_score_required=gpu_score,
                    ram_gb_required=ram_gb,
                    ssd_gb_required=ssd_gb,
                    hdd_gb_required=hdd_gb,
                    rationale_notes=notes,
                ),
            )
            created_count += int(created)

        self.stdout.write(self.style.SUCCESS(f"UsageProfile {len(_PROFILES)}개 확인(신규 {created_count}개)"))
        self.stdout.write(
            "참고: cpu/gpu_benchmark_score_required는 이제 채워져 있습니다(실측 시네벤치/PassMark 참고 "
            "스케일 기준). 다만 여전히 정밀한 매핑표가 아니라 통념 기준 손짐작 값이라, 실제 카탈로그 "
            "benchmark_score 분포를 보고 이 파일의 _PROFILES를 조정하는 걸 권장합니다."
        )
