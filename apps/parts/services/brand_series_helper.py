# -*- coding: utf-8 -*-
"""
[신설, 2026.07 실사용자 요청] 파이프라인 적재 커맨드들이 공용으로 쓰는
Manufacturer/ProductSeries get_or_create 헬퍼.

브랜드 표기가 소스마다 제각각이라("삼성"/"삼성전자"/"Samsung") 간단한 별칭
정규화를 거친다. 시리즈는 OpenDB가 이미 깔끔하게 분리해서 주는 series 컬럼을
우선 쓰고(신뢰도 있는 매칭이 된 상품만), 없으면 비워둔다 — 정규식으로 상품명에서
직접 시리즈를 뽑는 건 브랜드마다 표기가 너무 달라서 오히려 잘못된 값을 만들
위험이 크다(트랙A 호환성 판단에는 안 쓰이는 메타데이터라, 억지로 채우기보다
확실한 것만 채우는 쪽을 택했다).
"""
from apps.parts.models import Manufacturer, ProductSeries

_ALIASES = {
    "삼성": "삼성전자", "samsung": "삼성전자",
    "sk하이닉스": "SK하이닉스", "hynix": "SK하이닉스",
    "지포스": "NVIDIA", "geforce": "NVIDIA", "라데온": "AMD", "radeon": "AMD",
}

_manufacturer_cache: dict[str, Manufacturer] = {}


def get_or_create_manufacturer(raw_name: str):
    """raw_name(다나와/OpenDB 원문 표기)으로 Manufacturer를 찾거나 만든다. 빈 문자열이면 None."""
    if not raw_name:
        return None
    key = raw_name.strip()
    if not key:
        return None
    normalized = _ALIASES.get(key.lower(), key)
    if normalized in _manufacturer_cache:
        return _manufacturer_cache[normalized]
    obj, _ = Manufacturer.objects.get_or_create(
        name=normalized, defaults={"name_normalized": normalized.lower().replace(" ", "")},
    )
    _manufacturer_cache[normalized] = obj
    return obj


_series_cache: dict[tuple, "ProductSeries"] = {}


def get_or_create_series(manufacturer, category: str, series_name: str):
    """manufacturer(Manufacturer 인스턴스) + 카테고리 + 시리즈명으로 ProductSeries를 찾거나 만든다."""
    if not manufacturer or not series_name:
        return None
    series_name = series_name.strip()
    if not series_name:
        return None
    key = (manufacturer.id, category, series_name)
    if key in _series_cache:
        return _series_cache[key]
    obj, _ = ProductSeries.objects.get_or_create(
        manufacturer=manufacturer, category=category, name=series_name,
    )
    _series_cache[key] = obj
    return obj
