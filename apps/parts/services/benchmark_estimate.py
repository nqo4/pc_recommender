"""
[신설, 2026.07 척도 재보정] GPU/CPU 벤치마크 "추정 점수" 공식을 한 곳에 모아둔다.

원래는 estimate_gpu_benchmark_scores / estimate_cpu_benchmark_scores 커맨드에만
있었는데, apps/builds/services/steam.py의 게임 요구사양 대체매칭(단종 CPU/GPU를
현재 카탈로그 부품으로 치환)에서도 "이 단종 부품이 대략 몇 점짜리인가"를 알아야
해서 여기로 빼내 공용화했다. 두 management command는 이 모듈의 함수를 그대로
불러써서 로직이 두 군데서 따로 놀지 않게 한다.

*** 확정(2026.07, 실사용자가 발견한 문제): 다나와에 실제 시네벤치R23 점수가
있는 CPU(예: 9600X 실측 16998)와, 그 점수가 없어서 이 모듈의 공식으로 추정한
CPU(같은 9600X 스펙으로 재계산하면 옛날 공식은 겨우 324)가 **완전히 다른
척도**로 같은 benchmark_score 필드에 섞여 있었다 — "PC 용도" 기준값을 하나
정할 때 어느 스케일에 맞출지 판단 자체가 불가능한 상태였다.

그래서 이번에 실측값(9600X=16998, RTX 5070 PassMark G3D 참고치≈27000)을 기준
삼아 공식 자체의 배율(_CPU_SCALE_FACTOR/_GPU_SCALE_FACTOR)을 다시 맞췄다.
그래도 여전히 실측 데이터가 아니라 손짐작 보정값이라 오차가 있을 수 있고
(특히 오래된 GPU 세대는 참고 데이터 자체가 부족해 더 부정확할 수 있음),
절대 점수를 과신하지 말고 "이게 더 낫다/비슷하다" 정도의 상대적 판단
위주로 쓸 것.

apps/parts/models.py의 PartCPU/PartGPU.benchmark_is_estimated 필드로 실측/추정
여부를 구분해뒀다 — 이 필드가 True인 부품의 점수만 이 공식으로 계산된 것이고,
False(또는 미설정)인 부품은 다나와 실측치다.
"""
import re

# --- GPU ---------------------------------------------------------------

_GPU_GENERATION_MULTIPLIERS = [
    (re.compile(r"RTX\s?50\d\d"), 1.35),   # Blackwell
    (re.compile(r"RTX\s?40\d\d"), 1.00),   # Ada Lovelace(기준)
    (re.compile(r"RTX\s?30\d\d"), 0.75),   # Ampere
    (re.compile(r"RTX\s?20\d\d"), 0.55),   # Turing
    (re.compile(r"GTX\s?16\d\d"), 0.45),   # Turing(GTX)
    (re.compile(r"GTX\s?10\d\d"), 0.40),   # Pascal
    (re.compile(r"RX\s?9\d{3}"), 1.20),    # RDNA4
    (re.compile(r"RX\s?7\d{3}"), 0.85),    # RDNA3
    (re.compile(r"RX\s?6\d{3}"), 0.65),    # RDNA2
    (re.compile(r"RX\s?5\d{3}"), 0.50),    # RDNA1
    # *** 신설(2026.07): "RX 580"처럼 모델명이 3자리인 구형 AMD(Polaris/GCN4)는
    # 위 4자리 패턴에 하나도 안 걸려서 전부 fallback(_GPU_DEFAULT_MULTIPLIER)으로
    # 빠지고 있었다 — 실사용자 카탈로그에 실제로 RX 580이 있어서 발견됨. ***
    (re.compile(r"RX\s?[3-6]\d{2}\b"), 0.45),  # Polaris/GCN4 등 구형(3자리 모델명)
]
_GPU_DEFAULT_MULTIPLIER = 0.35

# *** 확정(2026.07): RTX 5070 실측 참고치(PassMark G3D 약 27,000)에 맞춰 보정한
# 배율. 이전엔 이 배율이 아예 없어서(=1.0) RTX 5070이 21,648로 계산돼 실제보다
# 낮게 나왔다. ***
_GPU_SCALE_FACTOR = 1.25


def gpu_generation_multiplier(name: str) -> float:
    for pattern, multiplier in _GPU_GENERATION_MULTIPLIERS:
        if pattern.search(name):
            return multiplier
    return _GPU_DEFAULT_MULTIPLIER


def estimate_gpu_score(stream_processor_count: int, boost_clock_mhz: int, name: str) -> int:
    raw = stream_processor_count * boost_clock_mhz / 1000
    return round(raw * gpu_generation_multiplier(name) * _GPU_SCALE_FACTOR)


# --- CPU -----------------------------------------------------------------

_CPU_E_CORE_WEIGHT = 0.4

_CPU_SOCKET_GENERATION_MULTIPLIERS = {
    "AM5": 1.0,
    "AM4": 0.45,
    "LGA 1851": 1.0,
    "LGA 1700": 0.75,
    "LGA 1200": 0.35,
    "LGA 1151": 0.2,
    "LGA 2066": 0.3,
}
_CPU_DEFAULT_MULTIPLIER = 0.15

# *** 확정(2026.07): 다나와 실측 시네벤치R23 점수(AMD 라이젠5-6세대 9600X = 16998)에
# 맞춰 보정한 배율. 이전엔 이 배율이 아예 없어서(=1/100만) 같은 9600X 스펙으로
# 다시 계산하면 겨우 324가 나왔다 — 실측치와 20배 넘게 차이 나는 걸 실사용자가
# 발견했다. 이제 실측 CPU와 추정 CPU가 같은 자릿수 범위 안에 들어온다. ***
_CPU_SCALE_FACTOR = 0.52


def cpu_generation_multiplier(socket: str) -> float:
    return _CPU_SOCKET_GENERATION_MULTIPLIERS.get(socket, _CPU_DEFAULT_MULTIPLIER)


def cpu_effective_cores(cores: int | None, p_cores: int | None, e_cores: int | None) -> float | None:
    """P+E 하이브리드면 가중합, 아니면(균질 코어) cores 그대로."""
    if p_cores is not None and e_cores is not None:
        return p_cores + e_cores * _CPU_E_CORE_WEIGHT
    return float(cores) if cores is not None else None


def estimate_cpu_score(effective_cores: float, boost_clock_ghz: float, socket: str) -> int:
    raw = effective_cores * (float(boost_clock_ghz) * 1000)  # GHz -> MHz
    return round(raw * _CPU_SCALE_FACTOR * cpu_generation_multiplier(socket))
