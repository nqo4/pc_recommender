from apps.builds.services.external import (
    _search_naver_shopping, _clean_naver_title, _normalize_for_matching,
    _apply_brand_ko_alias, _ACCESSORY_KEYWORDS_RE,
)
from rapidfuzz import fuzz

part_name = "GeForce RTX 2070 SUPER"
items = _search_naver_shopping(part_name)
print(f"검색 결과 {len(items)}개\n")

query_norm = _normalize_for_matching(_apply_brand_ko_alias(part_name))

results = []
for item in items:
    title = _clean_naver_title(item.get("title", ""))
    excluded = bool(_ACCESSORY_KEYWORDS_RE.search(title))
    score = fuzz.token_set_ratio(query_norm, _normalize_for_matching(title)) / 100
    results.append((score, title, item.get("lprice"), excluded))

results.sort(reverse=True)
for score, title, price, excluded in results:
    print(f"  점수={score:.3f} 제외됨={excluded} 가격={price} 제목={title!r}")
