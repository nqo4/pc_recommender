"""
Steam 요구사양 텍스트 파싱(extract_model_candidates)의 회귀 테스트.

이 파일의 테스트 케이스들은 전부 실제로 겪었던 사고를 그대로 재현한 것이다:
- "A or B" 뿐 아니라 "A / B" 형태도 분리해야 하는데, 처음엔 "or"만 분리해서
  PUBG의 GPU 요구사양("GeForce GTX 1060 / Radeon RX 580")이 통째로 매칭
  시도되다가 완전히 다른 부품("GeForce GTX 580")과 잘못 매칭된 사고가 있었다.
- 그런데 "/"를 무조건 분리하니, 이번엔 "Any DirectX 11/12 compatible card"
  (숫자 버전 표기)까지 잘못 쪼개져서 "Any DirectX 11", "12 compatible card"라는
  말도 안 되는 후보가 나오는 사고가 있었다. 최종적으로 "공백이 있는 슬래시만
  구분자로 인정"하는 방식으로 두 문제를 동시에 해결했다.
"""
import pytest

from apps.builds.services.steam import extract_model_candidates


class TestExtractModelCandidates:
    def test_splits_on_or(self):
        result = extract_model_candidates("Intel Core i5-8400 or AMD Ryzen 3 3300X")
        assert result == ["Intel Core i5-8400", "AMD Ryzen 3 3300X"]

    def test_splits_on_slash_with_spaces(self):
        # 실제 PUBG 사고 재현 사례
        result = extract_model_candidates(
            "NVIDIA GeForce GTX 1060 3GB / AMD Radeon RX 580 4GB"
        )
        assert result == ["NVIDIA GeForce GTX 1060 3GB", "AMD Radeon RX 580 4GB"]

    def test_does_not_split_directx_version_slash(self):
        # 슬래시 앞뒤에 공백이 없는 "11/12" 같은 버전 표기는 안 쪼개져야 한다.
        result = extract_model_candidates("Any DirectX 11/12 compatible card")
        assert result == ["Any DirectX 11/12 compatible card"]

    def test_strips_or_better_suffix(self):
        result = extract_model_candidates("Intel Core i7-10700K or better")
        assert result == ["Intel Core i7-10700K"]

    def test_strips_or_equivalent_suffix(self):
        result = extract_model_candidates("AMD Ryzen 5 3600 or equivalent")
        assert result == ["AMD Ryzen 5 3600"]

    def test_empty_input_returns_empty_list(self):
        assert extract_model_candidates("") == []
        assert extract_model_candidates(None) == []

    def test_no_separator_returns_single_candidate(self):
        result = extract_model_candidates("Intel Core i5-8400")
        assert result == ["Intel Core i5-8400"]

    @pytest.mark.parametrize(
        "raw_text,expected",
        [
            ("A or B", ["A", "B"]),
            ("A / B", ["A", "B"]),
            ("A/B", ["A/B"]),  # 공백 없는 슬래시는 안 쪼갠다(의도된 동작)
        ],
    )
    def test_separator_boundary_cases(self, raw_text, expected):
        assert extract_model_candidates(raw_text) == expected
