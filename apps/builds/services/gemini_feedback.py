"""
Gemini 를 활용한 PC 견적 피드백 및 개선 로직
- 생성된 초기 견적을 Gemini 에게 분석 요청
- 게임 요구사항 충족 여부, 부품 호환성, 성능 밸런스 확인
- 개선점을 JSON 형식으로 받아 적용
"""
import json
import logging

from django.conf import settings

from . import gemini_client

logger = logging.getLogger(__name__)


def generate_feedback_prompt(
    cpu_name: str, cpu_score: int,
    gpu_name: str, gpu_score: int,
    ram_capacity_gb: int, ram_type: str,
    storage_ssd_gb: int, storage_hdd_gb: int,
    psu_wattage: int, cooler_name: str, case_name: str, case_max_gpu_length: int,
    budget_krw: int,
    games: list,
    usage_profiles: list,
    total_price_krw: int,
) -> str:
    """
    Gemini 에게 보낼 피드백 요청 프롬프트 생성
    """
    game_names = [g.get("title") if isinstance(g, dict) else str(g) for g in games]
    profile_names = [p.get("display_name") if isinstance(p, dict) else str(p) for p in usage_profiles]

    prompt = f"""당신은 PC 견적 전문가입니다. 아래 견적과 게임/용도 요구사항을 분석해서 개선점을 제안하세요.

[예산]
- 총 예산: {budget_krw:,}원
- 현재 총액: {total_price_krw:,}원

[게임/용도 요구사항]
- 게임: {', '.join(game_names) if game_names else '선택 없음'}
- 용도: {', '.join(profile_names) if profile_names else '선택 없음'}

[현재 견적]
- CPU: {cpu_name} (벤치마크 점수: {cpu_score})
- GPU: {gpu_name} (벤치마크 점수: {gpu_score})
- RAM: {ram_capacity_gb}GB {ram_type}
- SSD: {storage_ssd_gb}GB
- HDD: {storage_hdd_gb}GB
- PSU: {psu_wattage}W
- 쿨러: {cooler_name}
- 케이스: {case_name} (최대 GPU 길이: {case_max_gpu_length}mm)

[요청 사항]
1. 게임/용도 요구사항을 만족하는지 확인하세요.
2. 예산 내에서 더 나은 구성이 가능한지 제안하세요.
3. 부품 호환성 문제 (케이스 크기, PSU 용량, 쿨러 높이 등) 가 있는지 확인하세요.
4. 성능 밸런스 (CPU/GPU 불균형 등) 문제가 있는지 확인하세요.
5. 예산을 초과하지 않는 범위에서 개선안을 제시하세요.

[출력 형식]
다음 JSON 형식으로만 답변하세요 (다른 텍스트 없이):
{{
  "satisfies_requirements": true/false,
  "issues": ["문제 1", "문제 2"],
  "suggestions": [
    {{"part": "ram", "action": "upgrade", "target": "32GB", "reason": "게임 요구사항"}},
    {{"part": "gpu", "action": "upgrade", "target": "RTX 4070", "reason": "게임 요구사항"}},
    {{"part": "psu", "action": "upgrade", "target": "750W", "reason": "전력 여유"}}
  ],
  "estimated_new_price": {total_price_krw},
  "notes": "간단한 설명"
}}
"""
    return prompt


def parse_feedback_response(raw_response: str) -> dict | None:
    """
    Gemini 응답을 파싱하여 개선점 추출
    """
    try:
        # 응답에서 JSON 부분만 추출 (주변 텍스트 제거)
        json_start = raw_response.find("{")
        json_end = raw_response.rfind("}") + 1
        if json_start == -1 or json_end == 0:
            logger.warning("Gemini 피드백 응답에서 JSON 을 찾을 수 없습니다: %s", raw_response[:200])
            return None

        json_str = raw_response[json_start:json_end]
        data = json.loads(json_str)
        return data
    except (json.JSONDecodeError, TypeError) as exc:
        logger.warning("Gemini 피드백 JSON 파싱 실패: %s", exc)
        return None


def get_build_feedback(
    cpu_name: str, cpu_score: int,
    gpu_name: str, gpu_score: int,
    ram_capacity_gb: int, ram_type: str,
    storage_ssd_gb: int, storage_hdd_gb: int,
    psu_wattage: int, cooler_name: str, case_name: str, case_max_gpu_length: int,
    budget_krw: int,
    games: list,
    usage_profiles: list,
    total_price_krw: int,
) -> dict | None:
    """
    Gemini 에게 견적 피드백을 요청하고 파싱된 결과를 반환
    """
    if not getattr(settings, "GEMINI_API_KEY", None):
        logger.info("GEMINI_API_KEY 가 설정되지 않아 피드백을 건너뜁니다.")
        return None

    prompt = generate_feedback_prompt(
        cpu_name, cpu_score,
        gpu_name, gpu_score,
        ram_capacity_gb, ram_type,
        storage_ssd_gb, storage_hdd_gb,
        psu_wattage, cooler_name, case_name, case_max_gpu_length,
        budget_krw,
        games,
        usage_profiles,
        total_price_krw,
    )

    raw_response = gemini_client.generate(
        prompt,
        temperature=0.3,
        max_output_tokens=500,
        json_output=True,
    )

    if not raw_response:
        logger.warning("Gemini 피드백 응답 없음")
        return None

    feedback = parse_feedback_response(raw_response)
    if not feedback:
        logger.warning("Gemini 피드백 파싱 실패")
        return None

    return feedback