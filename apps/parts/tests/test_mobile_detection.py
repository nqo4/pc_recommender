"""
노트북 전용 GPU/CPU 및 스마트폰AP·가상CPU 판별(flag_mobile_parts)의 회귀 테스트.

실제 사고: CPU 카탈로그에 Qualcomm Snapdragon, Samsung Exynos, MediaTek,
HiSilicon Kirin 같은 스마트폰 AP와 "Virtual"이라는 가상 CPU까지 수백 개가
섞여 있었다. 이런 것들은 애초에 PC로 조립해서 파는 물건이 아니라서
가격을 아무리 찾아도 안 나오는 게 당연했다 — 가격 문제가 아니라 카탈로그
정제 문제였다.
"""
import pytest

from apps.parts.management.commands.flag_mobile_parts import (
    _is_mobile_cpu_name,
    _is_mobile_gpu_name,
)


class TestMobileCpuDetection:
    @pytest.mark.parametrize(
        "name",
        [
            "Intel Core i7-8750H",       # 인텔 모바일 H 접미사
            "Intel Core i5-8250U",       # 인텔 모바일 U 접미사
            "AMD Ryzen 7 4800U",         # AMD 모바일 U 접미사
            "AMD Ryzen 9 7945HX",        # AMD 모바일 HX 접미사
            "Intel Core i7-1260P",       # 인텔 12세대 모바일 P 접미사
            "AMD Sempron 2100+ (Mobile)",  # 명시적 Mobile 표기
            "Qualcomm MSM8917",          # 스마트폰 AP
            "Samsung Exynos 7420",       # 스마트폰 AP
            "MediaTek MT6750",           # 스마트폰 AP
            "HiSilicon Kirin 950",       # 스마트폰 AP
            "Qualcomm Snapdragon 8350",  # 스마트폰 AP
            "vendor Kirin9000",          # 붙여쓴 표기
            "Virtual",                   # 가상 CPU
        ],
    )
    def test_detects_mobile_or_non_desktop_cpu(self, name):
        assert _is_mobile_cpu_name(name) is True

    @pytest.mark.parametrize(
        "name",
        [
            "Intel Core i5-8400",        # 접미사 없는 데스크탑
            "Intel Core i7-8700K",       # K(오버클럭) - 데스크탑
            "AMD Ryzen 5 5600X",         # X - 데스크탑
            "Intel Core i5-9400F",       # F(내장그래픽 없음) - 데스크탑
            "Intel Core i9-10900KF",     # KF - 데스크탑
            "Intel Xeon E5-2665 @ 2.40GHz",  # 서버용, 노트북 아님
        ],
    )
    def test_does_not_flag_desktop_cpu(self, name):
        assert _is_mobile_cpu_name(name) is False


class TestMobileGpuDetection:
    @pytest.mark.parametrize(
        "name",
        [
            "GeForce GTX 1070 with Max-Q Design",
            "GeForce GTX 1070 (Mobile)",
            "Radeon Vega 3 Mobile",
        ],
    )
    def test_detects_mobile_gpu(self, name):
        assert _is_mobile_gpu_name(name) is True

    @pytest.mark.parametrize(
        "name",
        [
            "GeForce GTX 1070",
            "GeForce GTX 1070 Ti",
            "GeForce RTX 3070",
        ],
    )
    def test_does_not_flag_desktop_gpu(self, name):
        assert _is_mobile_gpu_name(name) is False
