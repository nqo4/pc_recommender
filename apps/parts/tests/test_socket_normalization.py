"""
소켓 표기 정규화(_normalize_socket)의 회귀 테스트.

실제 사고: CPU 카탈로그의 소켓이 "LGA1150"(공백 없음)으로, 메인보드 카탈로그의
같은 소켓이 "LGA 1150"(공백 있음)으로 저장돼 있어서, 내용은 완전히 같은
소켓인데 트랙A 조건1(소켓 정확 일치)이 실패해 견적이 하나도 안 나오는
사고가 있었다(Dead by Daylight 견적 생성 실패로 발견).
"""
import pytest

from apps.parts.management.commands.normalize_socket_names import _normalize_socket


class TestNormalizeSocket:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("LGA1150", "LGA 1150"),
            ("LGA 1150", "LGA 1150"),
            ("LGA-1150", "LGA 1150"),
            ("LGA  1700", "LGA 1700"),
            ("lga1700", "LGA 1700"),
        ],
    )
    def test_lga_sockets_normalized_to_single_space(self, raw, expected):
        assert _normalize_socket(raw) == expected

    @pytest.mark.parametrize("socket", ["AM4", "AM5", "FM2+", "sTR5", "sTRX4"])
    def test_non_lga_sockets_unchanged(self, socket):
        assert _normalize_socket(socket) == socket

    def test_multi_socket_field_preserves_trailing_content(self):
        # "LGA775, PLGA775" 같이 콤마로 여러 값이 붙은 필드도 앞부분만 정규화된다.
        result = _normalize_socket("LGA775, PLGA775")
        assert result.startswith("LGA 775")

    def test_empty_string_unchanged(self):
        assert _normalize_socket("") == ""

    def test_none_unchanged(self):
        assert _normalize_socket(None) is None
