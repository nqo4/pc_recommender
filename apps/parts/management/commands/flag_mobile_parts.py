"""
카탈로그에 섞여 있는 노트북 전용 부품(CPU/GPU)을 이름 패턴으로 찾아
is_mobile=True로 표시한다. flag_mobile_gpus의 후속(CPU까지 같이 처리)이다.

사용 예:
  python manage.py flag_mobile_parts             # 목록만 출력(CPU+GPU 둘 다)
  python manage.py flag_mobile_parts --apply      # 실제로 is_mobile=True 저장
  python manage.py flag_mobile_parts --category cpu   # CPU만
"""
import re

from django.core.management.base import BaseCommand

from apps.parts.models import PartCPU, PartGPU

# 공통: "Mobile", "Max-Q", "Notebook", "Laptop" 같은 명시적 표기(대소문자 무시, 단어 경계 기준)
_EXPLICIT_KEYWORDS_RE = re.compile(
    r"\bmobile\b|\bmax-?q\b|\bnotebook\b|\blaptop\b|\bfor laptops\b", re.IGNORECASE
)

# CPU 전용: 인텔/AMD 모바일 접미사(U, Y, H, HQ, HK, HS, HX, QM, MQ, P) — 숫자 바로 뒤,
# 단어 경계 기준. K/KF/F/T/X 같은 데스크탑 접미사는 목록에 없어 안전하다.
_CPU_MOBILE_SUFFIX_RE = re.compile(r"\d+(U|Y|HQ|HK|HS|HX|QM|MQ|H|P)\b")

# *** 확정(2026.07): CPU 카탈로그에 스마트폰/태블릿 AP(Qualcomm Snapdragon/MSM,
# MediaTek MT*, Samsung Exynos, HiSilicon Kirin)와 가상 CPU("Virtual") 같은,
# 애초에 PC로 조립해서 파는 물건이 아닌 항목이 대량으로 섞여 있었다(원본 벤치마크
# 데이터셋이 PC용 CPU만이 아니라 모든 프로세서를 다 포함하고 있었던 것으로 추정).
# 이런 건 네이버에서 정상 가격을 찾을 수 없는 게 당연하다 — 가격 매핑이 아니라
# 애초에 카탈로그에서 배제하는 게 맞다. ***
_NON_DESKTOP_CPU_RE = re.compile(
    r"\bsnapdragon\b|\bmsm\d|\bexynos\b|\bkirin\d*\b|\bhisilicon\b|\bmediatek\b|"
    r"\bmt\d{3,5}[a-z]?\b|^virtual$",
    re.IGNORECASE,
)


def _is_mobile_cpu_name(name: str) -> bool:
    return bool(
        _EXPLICIT_KEYWORDS_RE.search(name)
        or _CPU_MOBILE_SUFFIX_RE.search(name)
        or _NON_DESKTOP_CPU_RE.search(name)
    )


def _is_mobile_gpu_name(name: str) -> bool:
    return bool(
        _EXPLICIT_KEYWORDS_RE.search(name)
        or _WORKSTATION_GPU_RE.search(name)
        or _NON_DISCRETE_GPU_RE.search(name)
    )


# *** 확정(2026.07): 인텔 내장그래픽("HD Graphics 630" 등 CPU에 딸린 것, 따로 안 팜)과
# 스마트폰/태블릿 SoC의 내장 GPU("A7 GPU" = 애플 아이폰칩, "Adreno", "Mali", "PowerVR" 등)까지
# GPU 카탈로그에 섞여 있어서, 정상 가격을 찾을 수 없는 게 당연했다(액세서리 오매칭이 아니라
# 애초에 안 파는 물건이었다). CPU의 스마트폰AP 배제와 같은 이유로 같이 배제한다. ***
_NON_DISCRETE_GPU_RE = re.compile(
    r"\b(hd|uhd)\s*graphics\b|\biris\b.*\bgraphics\b|\bvega\s*\d*\s*graphics\b|"
    r"\bwith\s+\w+\s+graphics\b|"
    r"\badreno\b|\bmali-?[a-z]?\d|\bpowervr\b|"
    r"^a\d{1,2}\s*gpu$|\bapple\s*(a|m)\d",
    re.IGNORECASE,
)


# *** 확정(2026.07): 워크스테이션/컴퓨트 전용 카드(Quadro, Radeon Pro, RTX A시리즈,
# Tesla, Instinct)는 게이밍 추천 용도로는 안 쓰이니 같이 배제 대상으로 묶는다.
# is_mobile 필드를 그대로 재사용한다(의미상 "게이밍 데스크탑 추천에 부적합"으로 확장). ***
_WORKSTATION_GPU_RE = re.compile(
    r"\bquadro\b|\bradeon pro\b|\bfirepro\b|\btesla\b|\binstinct\b|\brtx a\d{3,4}\b|"
    r"^t[46]00$|^t1000$|"  # 엔비디아 워크스테이션(Quadro 후속) T400/T600/T1000
    r"^p10[246]-\d{2,3}\b|"  # 채굴 전용 카드(P102-100, P104-100, P106-090/100 등)
    r"^a\d{1,3}[a-z]?$",  # 데이터센터/서버용(A2, A10, A10G, A30, A100 등) — Apple 칩과 겹치지 않게 뒤 문자 하나까지만 허용
    re.IGNORECASE,
)


class Command(BaseCommand):
    help = "이름 패턴으로 노트북 전용 CPU/GPU를 찾아 is_mobile=True로 표시한다."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="실제로 is_mobile=True를 저장(기본은 미리보기만)")
        parser.add_argument("--category", type=str, choices=["cpu", "gpu"], help="특정 카테고리만 처리(기본은 둘 다)")

    def handle(self, *args, **options):
        categories = [options["category"]] if options["category"] else ["cpu", "gpu"]
        total = 0

        if "cpu" in categories:
            total += self._process(PartCPU, "CPU", _is_mobile_cpu_name, options["apply"])
        if "gpu" in categories:
            total += self._process(PartGPU, "GPU", _is_mobile_gpu_name, options["apply"])

        self.stdout.write(self.style.WARNING(f"\n총 {total}개 발견"))
        if not options["apply"] and total:
            self.stdout.write(self.style.WARNING("--apply 없이 실행해서 미리보기만 했습니다. 문제없으면 --apply로 다시 실행하세요."))

    def _process(self, model, label, is_mobile_fn, apply):
        candidates = [part for part in model.objects.filter(is_mobile=False) if is_mobile_fn(part.name)]
        if not candidates:
            self.stdout.write(f"\n=== {label}: 노트북용 의심 부품 없음 ===")
            return 0

        self.stdout.write(f"\n=== {label}: 노트북용으로 의심되는 부품 {len(candidates)}개 ===")
        for part in candidates:
            self.stdout.write(f"  [{part.id}] {part.name}")

        if apply:
            for part in candidates:
                part.is_mobile = True
                part.save(update_fields=["is_mobile"])
            self.stdout.write(self.style.SUCCESS(f"  -> {len(candidates)}개를 is_mobile=True로 표시했습니다."))

        return len(candidates)
