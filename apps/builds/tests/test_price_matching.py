"""
가격 매칭용 문자열 정규화 함수들의 회귀 테스트.

전부 다나와 스크래퍼를 디버깅하면서 실제로 겪었던 사고를 재현한 것이다:
- "RTX5080"(붙여씀)과 "RTX 5080"(띄어씀)이 완전히 다른 문자열로 취급돼서
  유사도 점수가 1.0에서 0.23까지 떨어지는 사고가 있었다(_normalize_for_matching).
- "Samsung"(영어)과 "삼성전자"(한글)가 모델명은 똑같은데 브랜드 표기 언어가
  달라서 점수가 깎이는 사고가 있었다(_apply_brand_ko_alias).
- RAM/PSU에서 색상·RGB·모듈러 방식·인증등급 같은 부가 설명 때문에 국내
  판매처와 정확히 매칭이 안 되는 경우가 많아서, 이런 표기를 제거하고
  재시도하는 로직을 추가했다(_simplify_part_name).
"""
from apps.builds.services.external import (
    _normalize_for_matching,
    _apply_brand_ko_alias,
    _simplify_part_name,
)


class TestNormalizeForMatching:
    def test_inserts_space_between_letter_and_digit(self):
        assert _normalize_for_matching("RTX5080") == "RTX 5080"

    def test_inserts_space_between_digit_and_korean(self):
        result = _normalize_for_matching("삼성전자990PRO")
        assert "삼성전자 990" in result

    def test_already_spaced_text_unchanged_in_content(self):
        assert _normalize_for_matching("RTX 5080") == "RTX 5080"

    def test_full_product_title_normalization(self):
        # 실제 다나와 응답에서 나온 사례
        raw = "MSI 지포스RTX5080뱅가드 SOC D7 16GB 하이퍼프로져"
        result = _normalize_for_matching(raw)
        assert "RTX 5080" in result


class TestApplyBrandKoAlias:
    def test_samsung_to_korean(self):
        assert "삼성전자" in _apply_brand_ko_alias("Samsung 990 PRO")

    def test_case_insensitive(self):
        assert "삼성전자" in _apply_brand_ko_alias("samsung 990 pro")

    def test_no_match_passes_through_unchanged(self):
        assert _apply_brand_ko_alias("Intel Core i5-8400") == "Intel Core i5-8400"

    def test_combined_with_normalize_reaches_full_match(self):
        # 실제 사고 재현: 이 두 정규화를 같이 적용해야 다나와 상품명과 만점 매칭된다.
        from rapidfuzz import fuzz

        query = _normalize_for_matching(_apply_brand_ko_alias("Samsung 990 PRO"))
        title = _normalize_for_matching("삼성전자 990 PRO M.2 NVMe")
        score = fuzz.token_set_ratio(query, title) / 100
        assert score == 1.0


class TestSimplifyPartName:
    def test_removes_color_words(self):
        result = _simplify_part_name("Silverstone Triton 750Rx Black 750W Non-Modular")
        assert "Black" not in result
        assert "Silverstone Triton 750Rx" in result
        assert "750W" in result

    def test_removes_certification_suffix(self):
        result = _simplify_part_name(
            "Rosewill SMG850 Black ATX 850W Fully Modular 80+ Gold Certified"
        )
        assert "Certified" not in result
        assert "80+" not in result
        assert "Fully Modular" not in result

    def test_removes_parenthetical_kit_notation(self):
        result = _simplify_part_name(
            "Timetec PINNACLE Konduit RGB DDR4-3600 CL18 16GB (1x16GB)"
        )
        assert "(1x16GB)" not in result
        assert "RGB" not in result
        assert "DDR4-3600" in result

    def test_collapses_extra_whitespace(self):
        result = _simplify_part_name("Corsair  Black   750W")
        assert "  " not in result

    def test_plain_name_without_noise_still_valid(self):
        # 노이즈 단어가 아예 없는 이름은 핵심 내용이 그대로 보존되어야 한다.
        result = _simplify_part_name("TEAMGROUP T-Create Expert Gray DDR4-3200 CL16 16GB")
        assert "TEAMGROUP" in result
        assert "DDR4-3200" in result
