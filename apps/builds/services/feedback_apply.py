"""
Gemini 피드백을 반영하여 견적 수정
- RAM, GPU, CPU, PSU 등 부품 업그레이드
- 예산 범위 내에서만 적용
"""
import logging

from apps.parts.models import PartRAM, PartGPU, PartCPU, PartPSU, PartStorage

logger = logging.getLogger(__name__)


def apply_feedback_to_build(
    combo,  # PartCombination
    storage_ssd,
    storage_hdd,
    feedback: dict,
    budget_krw: int,
    ram_gb_required: int = 0,
    games: list = None,
) -> tuple:
    """
    피드백을 반영하여 견적 수정
    반환: (수정된 combo, 수정된 storage_ssd, 수정된 storage_hdd, 적용된 개선사항 목록)
    """
    if not feedback:
        return combo, storage_ssd, storage_hdd, []

    suggestions = feedback.get("suggestions", [])
    if not suggestions:
        return combo, storage_ssd, storage_hdd, []

    current_total = combo.total_price_krw
    if storage_ssd:
        current_total += storage_ssd.price_krw or 0
    if storage_hdd:
        current_total += storage_hdd.price_krw or 0

    applied_changes = []
    current_combo = combo
    current_ssd = storage_ssd
    current_hdd = storage_hdd

    for suggestion in suggestions:
        part_type = suggestion.get("part")
        action = suggestion.get("action")
        target = suggestion.get("target")
        reason = suggestion.get("reason", "")

        if action != "upgrade":
            continue

        try:
            if part_type == "ram" and target:
                # RAM 업그레이드 (예: "32GB")
                ram_gb = int(target.replace("GB", "").replace("gb", ""))
                if ram_gb <= ram_gb_required:
                    continue  # 이미 요구사항 충족
                
                # 현재 RAM 용량보다 큰 것 중 최저가 선택
                new_ram = PartRAM.objects.filter(
                    capacity_gb__gte=ram_gb,
                    price_krw__isnull=False
                ).order_by("price_krw").first()
                
                if new_ram and current_combo.ram:
                    price_diff = (new_ram.price_krw or 0) - (current_combo.ram.price_krw or 0)
                    if current_total + price_diff <= budget_krw:
                        current_combo = _replace_combo_part(current_combo, "ram", new_ram)
                        current_total += price_diff
                        applied_changes.append({
                            "part": "ram",
                            "from": f"{current_combo.ram.capacity_gb}GB",
                            "to": f"{new_ram.capacity_gb}GB",
                            "reason": reason,
                        })

            elif part_type == "gpu" and target:
                # GPU 업그레이드 (예: "RTX 4070")
                # 타겟 이름과 유사한 부품 찾기
                from rapidfuzz import fuzz, process
                
                candidates = PartGPU.objects.filter(
                    price_krw__isnull=False,
                    is_mobile=False
                )
                
                result = process.extractOne(
                    target,
                    candidates.values_list("name", flat=True),
                    scorer=fuzz.token_set_ratio,
                )
                
                if result:
                    new_gpu_name, score, _ = result
                    if score >= 60:  # 신뢰도 임계값
                        new_gpu = PartGPU.objects.get(name=new_gpu_name)
                        if new_gpu.benchmark_score > current_combo.gpu.benchmark_score:
                            price_diff = (new_gpu.price_krw or 0) - (current_combo.gpu.price_krw or 0)
                            if current_total + price_diff <= budget_krw:
                                current_combo = _replace_combo_part(current_combo, "gpu", new_gpu)
                                current_total += price_diff
                                applied_changes.append({
                                    "part": "gpu",
                                    "from": current_combo.gpu.name,
                                    "to": new_gpu.name,
                                    "reason": reason,
                                })

            elif part_type == "cpu" and target:
                # CPU 업그레이드
                from rapidfuzz import fuzz, process
                
                candidates = PartCPU.objects.filter(
                    price_krw__isnull=False,
                    is_mobile=False
                )
                
                result = process.extractOne(
                    target,
                    candidates.values_list("name", flat=True),
                    scorer=fuzz.token_set_ratio,
                )
                
                if result:
                    new_cpu_name, score, _ = result
                    if score >= 60:
                        new_cpu = PartCPU.objects.get(name=new_cpu_name)
                        if new_cpu.benchmark_score > current_combo.cpu.benchmark_score:
                            price_diff = (new_cpu.price_krw or 0) - (current_combo.cpu.price_krw or 0)
                            if current_total + price_diff <= budget_krw:
                                current_combo = _replace_combo_part(current_combo, "cpu", new_cpu)
                                current_total += price_diff
                                applied_changes.append({
                                    "part": "cpu",
                                    "from": current_combo.cpu.name,
                                    "to": new_cpu.name,
                                    "reason": reason,
                                })

            elif part_type == "psu" and target:
                # PSU 업그레이드 (예: "750W")
                wattage = int(target.replace("W", "").replace("w", ""))
                new_psu = PartPSU.objects.filter(
                    wattage_w__gte=wattage,
                    price_krw__isnull=False
                ).order_by("price_krw").first()
                
                if new_psu and current_combo.psu:
                    price_diff = (new_psu.price_krw or 0) - (current_combo.psu.price_krw or 0)
                    if current_total + price_diff <= budget_krw:
                        current_combo = _replace_combo_part(current_combo, "psu", new_psu)
                        current_total += price_diff
                        applied_changes.append({
                            "part": "psu",
                            "from": f"{current_combo.psu.wattage_w}W",
                            "to": f"{new_psu.wattage_w}W",
                            "reason": reason,
                        })

            elif part_type == "storage" and target:
                # 저장장치 업그레이드 (예: "1TB")
                gb_target = int(target.replace("TB", "").replace("tb", "")) * 1024 if "TB" in target.upper() else int(target.replace("GB", "").replace("gb", ""))
                
                if gb_target > (storage_ssd.capacity_gb if storage_ssd else 0):
                    new_ssd = PartStorage.objects.filter(
                        capacity_gb__gte=gb_target,
                        price_krw__isnull=False
                    ).order_by("price_krw").first()
                    
                    if new_ssd:
                        price_diff = (new_ssd.price_krw or 0) - (storage_ssd.price_krw or 0) if storage_ssd else new_ssd.price_krw or 0
                        if current_total + price_diff <= budget_krw:
                            current_ssd = new_ssd
                            current_total += price_diff
                            applied_changes.append({
                                "part": "storage",
                                "from": f"{storage_ssd.capacity_gb}GB" if storage_ssd else "None",
                                "to": f"{new_ssd.capacity_gb}GB",
                                "reason": reason,
                            })

        except (ValueError, AttributeError, PartGPU.DoesNotExist, PartCPU.DoesNotExist) as exc:
            logger.warning("피드백 적용 실패 (%s): %s", suggestion, exc)
            continue

    return current_combo, current_ssd, current_hdd, applied_changes


def _replace_combo_part(combo, part_type: str, new_part):
    """
    PartCombination 의 특정 부품만 교체하여 새 객체 반환
    """
    from dataclasses import replace
    
    part_map = {
        "cpu": combo.cpu,
        "gpu": combo.gpu,
        "motherboard": combo.motherboard,
        "ram": combo.ram,
        "psu": combo.psu,
        "cooler": combo.cooler,
        "case": combo.case,
    }
    
    part_map[part_type] = new_part
    
    return combo.__class__(**part_map)