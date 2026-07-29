# -*- coding: utf-8 -*-
"""
[신설, 2026.07 실사용자 요청] 다나와 스크래핑(import_parts_from_danawa)을 완전히
대체하는 새 데이터 파이프라인 로더.

데이터 출처(전부 실사용자가 별도로 준비한 MySQL 덤프, mysqldump 형식):
- {category}_products / {category}_prices: 다른 PC에서 별도 크롤러(Danawa-Crawler)로
  수집한 상품명·가격(크롤 시점별 이력 포함)
- danawa_spec_summary: 상품 상세페이지를 직접 스크래핑한 핵심 스펙 요약
  (category, product_id, spec_key, spec_value, spec_order — spec_key가
  없는 값도 있음, 다나와 상세페이지 표기 순서 그대로)
- opendb_{category}: 오픈소스 부품 스펙 DB(구조화된 스펙, L2/L3 캐시·정확한
  치수 등 다나와 자체 데이터보다 상세함)
- match_{category}: danawa_product_id <-> opendb_id 매칭 결과(신뢰도 포함)

이 모듈은 위 데이터를 파싱해서 카테고리별 관리 커맨드가 바로 쓸 수 있는
파이썬 자료구조로 만들어준다. 실제 Part* 모델 필드 매핑은 각 커맨드가 담당.
"""
import json
import re
from collections import defaultdict

from apps.parts.services.mysql_dump_parser import extract_create_table_columns, extract_insert_rows

_SOCKET_VARIANT_RE = re.compile(r"^(\d+)([Vv]\d+)?$")


def normalize_pipeline_socket(raw_socket: str) -> str:
    """
    다나와 상세페이지 표기('소켓775'/'소켓1151v2'처럼 인텔은 숫자(+버전 접미사)만,
    '소켓AM5'/'소켓TR4'처럼 AMD는 이미 규격명이 붙어있음)를 기존 카탈로그 표기
    ("LGA 1700", "LGA 1151-V2", "AM5")에 맞게 정규화한다.

    *** 확정(2026.07): 처음엔 순수 숫자일 때만 "LGA " 접두어를 붙였는데,
    "1151v2"(H370/B360 칩셋 등에 쓰이는 LGA1151 2세대)처럼 숫자+버전 접미사가
    붙은 경우를 놓쳐서 접두어 없이 저장되는 문제가 있었다(CPU의 "LGA 1151"과
    같은 소켓인데 트랙A 조건1이 문자열 불일치로 실패하게 됨). ***
    """
    if not raw_socket:
        return ""
    m = _SOCKET_VARIANT_RE.match(raw_socket)
    if m:
        base, variant = m.group(1), m.group(2)
        return f"LGA {base}-{variant.upper()}" if variant else f"LGA {base}"
    return raw_socket


def load_products_and_latest_prices(sql_text: str, category: str) -> dict:
    """
    {category}_products + {category}_prices를 합쳐서
    {product_id(int): {"name":, "manufacturer":, "usage_type":, "price_krw":, "price_date":, "option_name":}} 를 만든다.

    가격은 crawl_date가 가장 최신인 것을 채택한다(같은 상품이 크롤할 때마다
    가격 이력이 계속 쌓이는 구조라서, "지금 팔리는 가격"은 최신 것 하나뿐이어야 함).

    *** 확정(2026.07): RAM/저장장치처럼 "용량"이 상품명에도 danawa_spec_summary에도
    없고 오직 가격 옵션명(예: "32GB(16Gx2)")에만 있는 경우가 있어서, option_name도
    같이 보존해둔다 — 카테고리별 커맨드가 필요하면 거기서 파싱한다. ***
    """
    prod_cols = extract_create_table_columns(sql_text, f"{category}_products")
    price_cols = extract_create_table_columns(sql_text, f"{category}_prices")
    if not prod_cols or not price_cols:
        return {}

    products = {}
    for row in extract_insert_rows(sql_text, f"{category}_products", prod_cols):
        pid = int(row["product_id"])
        products[pid] = {
            "product_id": pid,
            "name": row.get("name") or "",
            "manufacturer": row.get("brand") or row.get("manufacturer") or "",
            "usage_type": row.get("usage_type") or "consumer",
            "price_krw": None,
            "price_date": None,
            "option_name": "",
        }

    for row in extract_insert_rows(sql_text, f"{category}_prices", price_cols):
        pid = int(row["product_id"])
        if pid not in products:
            continue
        date = row.get("crawl_date") or ""
        price = row.get("price")
        if price is None:
            continue
        current_date = products[pid]["price_date"]
        if current_date is None or date > current_date:
            products[pid]["price_krw"] = int(price)
            products[pid]["price_date"] = date
            products[pid]["option_name"] = row.get("option_name") or ""

    return products


def load_match(sql_text: str, category: str) -> dict:
    """{danawa_product_id(int): {"opendb_id":, "confidence":, "score":}} — high/medium만 채택."""
    cols = extract_create_table_columns(sql_text, f"match_{category}")
    if not cols:
        return {}
    result = {}
    for row in extract_insert_rows(sql_text, f"match_{category}", cols):
        confidence = row.get("match_confidence")
        if confidence not in ("high", "medium"):
            continue
        pid = int(row["danawa_product_id"])
        result[pid] = {
            "opendb_id": row["opendb_id"],
            "confidence": confidence,
            "score": row.get("match_score"),
        }
    return result


def load_opendb(sql_text: str, table_name: str) -> dict:
    """{opendb_id: {row dict, raw_json 파싱 완료}}
    *** 확정(2026.07, 실사용자 두 번째 데이터셋에서 발견): raw_json 컬럼 내용이
    이중 이스케이프(\\" 형태)돼 있어서 그냥 json.loads하면 실패한다 — 먼저
    백슬래시+따옴표를 따옴표로 되돌린 다음 파싱한다. ***
    """
    cols = extract_create_table_columns(sql_text, table_name)
    if not cols:
        return {}
    result = {}
    for row in extract_insert_rows(sql_text, table_name, cols):
        if row.get("raw_json"):
            try:
                row["_spec"] = json.loads(row["raw_json"])
            except (json.JSONDecodeError, TypeError):
                try:
                    row["_spec"] = json.loads(row["raw_json"].replace('\\"', '"'))
                except (json.JSONDecodeError, TypeError):
                    row["_spec"] = {}
        else:
            row["_spec"] = {}
        result[row["opendb_id"]] = row
    return result


def load_spec_summary(sql_text: str, category: str) -> dict:
    """
    {product_id(int): {"labeled": {spec_key: spec_value}, "unlabeled": [spec_value, ...]}}
    다나와 상세페이지 스크래퍼 결과 — spec_key가 없는(NULL) 값도 순서대로 보존한다
    (소켓/코어수처럼 라벨 없이 값만 나오는 경우가 많음, 이 프로젝트 자체 스크래퍼의
    d1~d20 토큰 파싱과 비슷한 방식으로 다뤄야 함).
    """
    cols = extract_create_table_columns(sql_text, "danawa_spec_summary")
    if not cols:
        return {}
    result = defaultdict(lambda: {"labeled": {}, "unlabeled": []})
    for row in extract_insert_rows(sql_text, "danawa_spec_summary", cols):
        if row.get("category") != category:
            continue
        pid = int(row["product_id"])
        key = row.get("spec_key")
        value = row.get("spec_value") or ""
        if key:
            result[pid]["labeled"][key] = value
        else:
            result[pid]["unlabeled"].append(value)
    return dict(result)
