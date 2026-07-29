"""
[신설] "보유 부품 기반 견적" 기능 — 사용자가 이미 갖고 있는 부품(카테고리별
자연어 입력)을 실제 카탈로그 또는 단종 부품 캐시(DiscontinuedPart)와 매칭하고,
매칭 안 되면 다나와에서 스펙만 새로 긁어와 저장한다. 확인이 끝난 보유 부품은
고정한 채, 나머지 빈 카테고리를 예산 내에서 호환되는 신제품으로 채운다.

흐름: resolve_owned_part(각 칸 텍스트) → 프론트 확인 UI → fill_missing_slots(확정된
부품 + 예산) → 견적.
"""
import re
from dataclasses import dataclass, field
from typing import Optional

from rapidfuzz import fuzz, process

from apps.parts.models import (
    PartCPU, PartGPU, PartMotherboard, PartRAM, PartStorage, PartPSU, PartCooler, PartCase,
    DiscontinuedPart,
)
from . import external
from .track_a import (
    check_socket, check_ram_type, check_power, check_form_factor, check_gpu_length,
    check_cooler_height, check_psu_length, check_radiator, check_ram_cooler_clearance,
    GPU_LENGTH_MARGIN_MM, PSU_CABLE_MARGIN_MM, PSU_SAFETY_MARGIN_MULTIPLIER,
)

# 사용자가 직접 입력한 자유 텍스트라 벤치마크 매칭(0.75)보다 관대하게 잡는다.
MATCH_CONFIDENCE_THRESHOLD = 0.6

_CATEGORY_MODELS = {
    "cpu": PartCPU, "gpu": PartGPU, "motherboard": PartMotherboard, "ram": PartRAM,
    "storage": PartStorage, "psu": PartPSU, "cooler": PartCooler, "case": PartCase,
}

# PartLike로 옮겨 담을 카테고리별 속성 목록(트랙A 체크 함수가 실제로 읽는 것만).
_CATEGORY_ATTRS = {
    "cpu": ("socket",),
    "motherboard": ("socket", "ram_type", "form_factor"),
    "ram": ("ddr_type", "heatsink_height_mm"),
    "gpu": ("length_mm", "recommended_psu_w"),
    "psu": ("wattage_w", "length_mm"),
    "cooler": ("cooling_type", "height_mm", "radiator_size_mm", "ram_clearance_mm"),
    "case": ("supported_form_factors", "max_gpu_length_mm", "max_cooler_height_mm",
              "max_psu_length_mm", "supported_radiator_sizes_mm"),
    "storage": ("capacity_gb", "interface", "type"),
}


@dataclass
class PartLike:
    """
    실제 카탈로그 Part 인스턴스든 DiscontinuedPart(스펙만 있는 JSON)든, 트랙A
    check_* 함수들이 기대하는 속성 이름으로 동일하게 접근할 수 있게 감싸는 어댑터.
    이렇게 하면 track_a.py는 전혀 손대지 않고 두 출처를 그대로 재사용할 수 있다.
    """
    category: str
    name: str
    price_krw: Optional[int] = None  # 단종 부품은 항상 None(판매 안 함 = 구매 비용 없음)
    is_owned: bool = True
    source: str = "catalog"  # "catalog" | "discontinued"
    source_id: Optional[int] = None
    attrs: dict = field(default_factory=dict)

    def __getattr__(self, item):
        # dataclass가 못 찾은 속성은 attrs 딕셔너리에서 찾는다(카테고리별 스펙 필드).
        try:
            return self.attrs[item]
        except KeyError:
            raise AttributeError(item)


def _to_partlike(category: str, instance, *, is_owned: bool = True) -> PartLike:
    """카탈로그 Part 인스턴스 -> PartLike."""
    attrs = {name: getattr(instance, name, None) for name in _CATEGORY_ATTRS.get(category, ())}
    return PartLike(
        category=category, name=instance.name, price_krw=instance.price_krw,
        is_owned=is_owned, source="catalog", source_id=instance.id, attrs=attrs,
    )


def _discontinued_to_partlike(discontinued: DiscontinuedPart) -> PartLike:
    """DiscontinuedPart(스펙 JSON) -> PartLike. 가격은 항상 None."""
    attrs = {name: discontinued.specs.get(name) for name in _CATEGORY_ATTRS.get(discontinued.category, ())}
    return PartLike(
        category=discontinued.category, name=discontinued.name, price_krw=None,
        is_owned=True, source="discontinued", source_id=discontinued.id, attrs=attrs,
    )


def _fuzzy_top_matches(text: str, choices: dict[int, str], limit: int = 3) -> list[dict]:
    """choices: {pk: name} -> 상위 limit개 매칭 결과([{id, name, confidence}, ...])."""
    if not choices:
        return []
    results = process.extract(text, choices, scorer=fuzz.WRatio, limit=limit)
    return [{"id": pk, "name": name, "confidence": round(score / 100, 3)} for name, score, pk in results]


def find_owned_candidates(category: str, text: str) -> dict:
    """
    카테고리 + 사용자가 입력한 자유 텍스트로, 확인용 후보를 찾는다.
    카탈로그 우선 → 단종 캐시 순서로 찾고, 최고 신뢰도 후보들을 함께 반환한다
    (기획서 Text-to-Build와 동일하게, 프론트가 후보 중 하나를 사용자에게 고르게 함).
    아직 어디에도 없으면 needs_scrape=True로 표시해서, 확인 단계에서 사용자가
    "다나와에서 찾아줘"를 누르면 scrape_and_cache_discontinued()를 호출하게 한다.
    """
    if not text or not text.strip():
        return {"category": category, "input": text, "candidates": [], "needs_scrape": False}

    text = text.strip()
    model = _CATEGORY_MODELS[category]
    catalog_choices = dict(model.objects.exclude(price_krw__isnull=True).values_list("id", "name"))
    catalog_matches = [
        {**m, "source": "catalog"} for m in _fuzzy_top_matches(text, catalog_choices)
    ]

    discontinued_choices = dict(DiscontinuedPart.objects.filter(category=category).values_list("id", "name"))
    discontinued_matches = [
        {**m, "source": "discontinued"} for m in _fuzzy_top_matches(text, discontinued_choices)
    ]

    all_matches = sorted(catalog_matches + discontinued_matches, key=lambda m: -m["confidence"])[:3]
    best_confidence = all_matches[0]["confidence"] if all_matches else 0.0

    return {
        "category": category, "input": text, "candidates": all_matches,
        "needs_scrape": best_confidence < MATCH_CONFIDENCE_THRESHOLD,
    }


_PCODE_RE = re.compile(r"pcode=(\d+)")


def scrape_and_cache_discontinued(
    category: str, text: str, min_confidence: float | None = None,
) -> Optional[DiscontinuedPart]:
    """
    카탈로그/단종 캐시 둘 다에 없는 부품을 다나와에서 스펙만 긁어와
    DiscontinuedPart로 저장한다(가격은 저장하지 않음 — 이 부품은 구매 대상이
    아니라 사용자가 이미 갖고 있는 부품의 스펙 참고용이다).

    min_confidence: 기본(None)이면 external.py의 엄격한 가격매칭용 기준을 그대로
    쓴다. 게임 요구사양 대체매칭(steam.py)처럼 "정확한 가격이 아니라 대략적인
    성능 추정치만 필요한" 용도는 더 낮은 값을 넘겨서 매칭 성공률을 높일 수 있다.
    """
    kwargs = {} if min_confidence is None else {"min_confidence": min_confidence}
    spec, source = external.fetch_spec_with_fallback(text, category, **kwargs)
    if not spec or source != "danawa":
        return None  # mediawiki 참고자료는 구조화된 수치가 아니라 이 용도로 못 씀

    danawa_product_seq = None
    detail_url = external._danawa_detail_url(text, **kwargs)
    if detail_url:
        m = _PCODE_RE.search(detail_url)
        if m:
            danawa_product_seq = int(m.group(1))
            existing = DiscontinuedPart.objects.filter(danawa_product_seq=danawa_product_seq).first()
            if existing:
                return existing  # 이미 다른 사용자가 같은 부품을 캐싱해둔 경우

    return DiscontinuedPart.objects.create(
        category=category, name=text, source_query=text, danawa_product_seq=danawa_product_seq,
        specs=spec, spec_source="danawa",
    )


def resolve_confirmed_part(category: str, choice: dict) -> Optional[PartLike]:
    """
    프론트에서 확정한 선택(choice: {"source": "catalog"|"discontinued", "id": N}
    또는 {"source": "buy_new"})을 PartLike로 변환한다. buy_new/빈 선택이면 None
    (해당 카테고리는 나중에 fill_missing_slots가 새로 채운다).
    """
    if not choice or choice.get("source") == "buy_new":
        return None
    if choice["source"] == "catalog":
        instance = _CATEGORY_MODELS[category].objects.filter(id=choice["id"]).first()
        return _to_partlike(category, instance) if instance else None
    if choice["source"] == "discontinued":
        instance = DiscontinuedPart.objects.filter(id=choice["id"], category=category).first()
        return _discontinued_to_partlike(instance) if instance else None
    return None


def fill_missing_slots(owned: dict[str, PartLike], budget_krw: int) -> dict:
    """
    owned에 없는 카테고리를, owned와 호환되는 신제품 중 예산 내에서 채운다.
    카탈로그 후보는 항상 "가격 오름차순"으로 훑어 예산을 아끼는 방향으로 채운다
    (모든 조합을 다 따지는 전수탐색이 아니라, 의존관계 순서대로 채우는 그리디
    방식 — 메인보드/CPU/RAM처럼 서로 얽힌 항목을 먼저 정하고, 그 다음 케이스,
    그 다음 GPU/쿨러/PSU 순으로 진행한다).
    """
    chosen = dict(owned)
    to_buy_cost = 0

    def _cheapest(model, **filters):
        return model.objects.filter(price_krw__isnull=False, **filters).order_by("price_krw").first()

    # 1) 메인보드/CPU/RAM — 서로 소켓·규격으로 얽혀 있으므로 먼저 처리한다.
    if "motherboard" not in chosen:
        filters = {}
        if "cpu" in chosen:
            filters["socket"] = chosen["cpu"].socket
        if "ram" in chosen:
            filters["ram_type"] = chosen["ram"].ddr_type
        mb = _cheapest(PartMotherboard, **filters)
        if not mb:
            return {"ok": False, "reason": "보유 부품과 호환되는 메인보드를 찾지 못했습니다."}
        chosen["motherboard"] = _to_partlike("motherboard", mb, is_owned=False)
        to_buy_cost += mb.price_krw

    if "cpu" not in chosen:
        cpu = _cheapest(PartCPU, socket=chosen["motherboard"].socket)
        if not cpu:
            return {"ok": False, "reason": "메인보드 소켓에 맞는 CPU를 찾지 못했습니다."}
        chosen["cpu"] = _to_partlike("cpu", cpu, is_owned=False)
        to_buy_cost += cpu.price_krw
    elif not check_socket(chosen["cpu"], chosen["motherboard"]):
        return {"ok": False, "reason": "보유 CPU와 보유/선택된 메인보드의 소켓이 맞지 않습니다."}

    if "ram" not in chosen:
        ram = _cheapest(PartRAM, ddr_type=chosen["motherboard"].ram_type)
        if not ram:
            return {"ok": False, "reason": "메인보드 규격에 맞는 RAM을 찾지 못했습니다."}
        chosen["ram"] = _to_partlike("ram", ram, is_owned=False)
        to_buy_cost += ram.price_krw
    elif not check_ram_type(chosen["ram"], chosen["motherboard"]):
        return {"ok": False, "reason": "보유 RAM 규격이 메인보드와 맞지 않습니다."}

    # 2) 케이스 — 메인보드 폼팩터가 필요하다.
    if "case" not in chosen:
        candidates = PartCase.objects.filter(
            price_krw__isnull=False, supported_form_factors__contains=[chosen["motherboard"].form_factor],
        ).order_by("price_krw")
        case_instance = candidates.first()
        if not case_instance:
            return {"ok": False, "reason": "메인보드 폼팩터를 지원하는 케이스를 찾지 못했습니다."}
        chosen["case"] = _to_partlike("case", case_instance, is_owned=False)
        to_buy_cost += case_instance.price_krw
    elif not check_form_factor(chosen["motherboard"], chosen["case"]):
        return {"ok": False, "reason": "메인보드 폼팩터가 보유 케이스와 맞지 않습니다."}

    # 3) GPU — 케이스 길이 제약만 있고, 나머지는 예산 순으로 채운다.
    if "gpu" not in chosen:
        gpu_instance = None
        for candidate in PartGPU.objects.filter(price_krw__isnull=False).order_by("price_krw"):
            if check_gpu_length(candidate, chosen["case"]):
                gpu_instance = candidate
                break
        if not gpu_instance:
            return {"ok": False, "reason": "케이스에 맞는 GPU를 찾지 못했습니다."}
        chosen["gpu"] = _to_partlike("gpu", gpu_instance, is_owned=False)
        to_buy_cost += gpu_instance.price_krw
    elif not check_gpu_length(chosen["gpu"], chosen["case"]):
        return {"ok": False, "reason": "보유 GPU가 보유/선택된 케이스에 들어가지 않습니다."}

    # 4) 쿨러 — 케이스 높이 + RAM 클리어런스(공랭일 때만 의미 있음)까지 확인.
    if "cooler" not in chosen:
        cooler_instance = None
        for candidate in PartCooler.objects.filter(price_krw__isnull=False).order_by("price_krw"):
            if not check_cooler_height(candidate, chosen["case"]):
                continue
            if not check_radiator(candidate, chosen["case"]):
                continue
            if not check_ram_cooler_clearance(chosen["ram"], candidate):
                continue
            cooler_instance = candidate
            break
        if not cooler_instance:
            return {"ok": False, "reason": "케이스/RAM과 호환되는 쿨러를 찾지 못했습니다."}
        chosen["cooler"] = _to_partlike("cooler", cooler_instance, is_owned=False)
        to_buy_cost += cooler_instance.price_krw
    else:
        if not check_cooler_height(chosen["cooler"], chosen["case"]):
            return {"ok": False, "reason": "보유 쿨러 높이가 케이스와 맞지 않습니다."}
        if not check_radiator(chosen["cooler"], chosen["case"]):
            return {"ok": False, "reason": "보유 쿨러의 라디에이터를 케이스가 지원하지 않습니다."}
        if not check_ram_cooler_clearance(chosen["ram"], chosen["cooler"]):
            return {"ok": False, "reason": "보유 쿨러와 RAM 히트싱크가 부딪힐 수 있습니다."}

    # 5) PSU — 케이스 길이 + GPU 권장 파워 둘 다 확인.
    if "psu" not in chosen:
        psu_instance = None
        for candidate in PartPSU.objects.filter(price_krw__isnull=False).order_by("price_krw"):
            if not check_psu_length(candidate, chosen["case"]):
                continue
            if not check_power(chosen["gpu"], candidate):
                continue
            psu_instance = candidate
            break
        if not psu_instance:
            return {"ok": False, "reason": "케이스/GPU와 호환되는 PSU를 찾지 못했습니다."}
        chosen["psu"] = _to_partlike("psu", psu_instance, is_owned=False)
        to_buy_cost += psu_instance.price_krw
    else:
        if not check_psu_length(chosen["psu"], chosen["case"]):
            return {"ok": False, "reason": "보유 PSU 길이가 케이스와 맞지 않습니다."}
        if not check_power(chosen["gpu"], chosen["psu"]):
            return {"ok": False, "reason": "보유 PSU 출력이 GPU 권장 파워에 부족합니다."}

    # 6) 저장장치 — 트랙A에 저장장치 호환 조건이 없어(케이스/메인보드와 별개),
    # 보유 안 했으면 그냥 최저가로 채운다.
    if "storage" not in chosen:
        storage_instance = PartStorage.objects.filter(price_krw__isnull=False).order_by("price_krw").first()
        if not storage_instance:
            return {"ok": False, "reason": "구매 가능한 저장장치를 찾지 못했습니다."}
        chosen["storage"] = _to_partlike("storage", storage_instance, is_owned=False)
        to_buy_cost += storage_instance.price_krw

    if to_buy_cost > budget_krw:
        return {
            "ok": False,
            "reason": f"호환되는 최저가 조합도 예산을 초과합니다(필요 금액: {to_buy_cost:,}원).",
            "required_krw": to_buy_cost,
        }

    return {"ok": True, "parts": chosen, "to_buy_cost_krw": to_buy_cost, "remaining_budget_krw": budget_krw - to_buy_cost}
