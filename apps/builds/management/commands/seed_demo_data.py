"""
개발/테스트용 샘플 데이터 시딩.
근거: 부품 데이터는 기존 '부품 비교 AI' 기획서 리서치 데이터(2026.07 기준 시세)를 재사용.

실행: python manage.py seed_demo_data
"""
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.games.models import Game, GameRequirement
from apps.parts.models import (
    PartCPU, PartGPU, PartRAM, PartStorage,
    PartMotherboard, PartPSU, PartCooler, PartCase,
)


class Command(BaseCommand):
    help = "게임/부품 샘플 데이터를 생성한다 (개발 환경 전용)"

    def handle(self, *args, **options):
        now = timezone.now()

        cpu_9800x3d, _ = PartCPU.objects.update_or_create(
            name="라이젠7-6세대 9800X3D",
            defaults=dict(manufacturer="AMD", socket="AM5", cores=8, threads=16,
                          benchmark_score=210, price_krw=602495,
                          price_source="naver_shopping", price_updated_at=now),
        )
        cpu_7500f, _ = PartCPU.objects.update_or_create(
            name="라이젠5-5세대 7500F",
            defaults=dict(manufacturer="AMD", socket="AM5", cores=6, threads=12,
                          benchmark_score=150, price_krw=180000,
                          price_source="naver_shopping", price_updated_at=now),
        )
        cpu_7400f, _ = PartCPU.objects.update_or_create(
            name="라이젠5-5세대 7400F",
            defaults=dict(manufacturer="AMD", socket="AM5", cores=6, threads=12,
                          benchmark_score=130, price_krw=150000,
                          price_source="danawa", price_updated_at=now),
        )
        cpu_5600, _ = PartCPU.objects.update_or_create(
            name="라이젠5-4세대 5600",
            defaults=dict(manufacturer="AMD", socket="AM4", cores=6, threads=12,
                          benchmark_score=100, price_krw=105000,
                          price_source="danawa", price_updated_at=now),
        )

        gpu_5070ti, _ = PartGPU.objects.update_or_create(
            name="RTX 5070 Ti",
            defaults=dict(manufacturer="NVIDIA", vram_gb=16, length_mm=310,
                          recommended_psu_w=750, benchmark_score=150,
                          price_krw=1505200, price_source="danawa", price_updated_at=now),
        )
        gpu_5060, _ = PartGPU.objects.update_or_create(
            name="RTX 5060",
            defaults=dict(manufacturer="NVIDIA", vram_gb=8, length_mm=250,
                          recommended_psu_w=550, benchmark_score=110,
                          price_krw=417300, price_source="naver_shopping", price_updated_at=now),
        )

        ram_32, _ = PartRAM.objects.update_or_create(
            name="DDR5-5600 32GB(16GBx2)",
            defaults=dict(ddr_type="DDR5", capacity_gb=32, speed_mhz=5600,
                          heatsink_height_mm=34, price_krw=210000,
                          price_source="naver_shopping", price_updated_at=now),
        )
        ram_16, _ = PartRAM.objects.update_or_create(
            name="DDR5-5600 16GB(8GBx2)",
            defaults=dict(ddr_type="DDR5", capacity_gb=16, speed_mhz=5600,
                          heatsink_height_mm=34, price_krw=110000,
                          price_source="danawa", price_updated_at=now),
        )

        storage_1tb, _ = PartStorage.objects.update_or_create(
            name="WD BLACK SN850X 1TB",
            defaults=dict(type="SSD", interface="NVMe", capacity_gb=1000,
                          price_krw=320000, price_source="danawa", price_updated_at=now),
        )
        storage_512gb, _ = PartStorage.objects.update_or_create(
            name="Patriot P300 512GB",
            defaults=dict(type="SSD", interface="NVMe", capacity_gb=512,
                          price_krw=145000, price_source="naver_shopping", price_updated_at=now),
        )

        mb_b650, _ = PartMotherboard.objects.update_or_create(
            name="GIGABYTE B650M AORUS ELITE WIFI",
            defaults=dict(socket="AM5", ram_type="DDR5", form_factor="M-ATX",
                          price_krw=224000, price_source="naver_shopping", price_updated_at=now),
        )

        psu_550, _ = PartPSU.objects.update_or_create(
            name="쿨러마스터 MWE 브론즈 550 V3",
            defaults=dict(wattage_w=550, length_mm=140, form_factor="ATX",
                          price_krw=52000, price_source="danawa", price_updated_at=now),
        )
        psu_850, _ = PartPSU.objects.update_or_create(
            name="마이크로닉스 Classic II 850W",
            defaults=dict(wattage_w=850, length_mm=160, form_factor="ATX",
                          price_krw=120000, price_source="danawa", price_updated_at=now),
        )
        psu_1000, _ = PartPSU.objects.update_or_create(
            name="시소닉 FOCUS GX 1000W",
            defaults=dict(wattage_w=1000, length_mm=150, form_factor="ATX",
                          price_krw=180000, price_source="naver_shopping", price_updated_at=now),
        )

        cooler_air, _ = PartCooler.objects.update_or_create(
            name="RC1050 ARGB",
            defaults=dict(cooling_type="공랭", height_mm=165, ram_clearance_mm=40,
                          supported_sockets=["AM5", "AM4"], has_rgb=True,
                          price_krw=35000, price_source="naver_shopping", price_updated_at=now),
        )
        cooler_air_norgb, _ = PartCooler.objects.update_or_create(
            name="RC1050 (비RGB)",
            defaults=dict(cooling_type="공랭", height_mm=165, ram_clearance_mm=40,
                          supported_sockets=["AM5", "AM4"], has_rgb=False,
                          price_krw=28000, price_source="danawa", price_updated_at=now),
        )

        case_a, _ = PartCase.objects.update_or_create(
            name="미들타워 A",
            defaults=dict(supported_form_factors=["ATX", "M-ATX", "ITX"],
                          max_gpu_length_mm=340, max_cooler_height_mm=170, max_psu_length_mm=180,
                          supported_radiator_sizes_mm=[240, 280, 360],
                          placement_tags=["책상 위", "상관없음"], has_rgb_panel=True,
                          price_krw=89000, price_source="naver_shopping", price_updated_at=now),
        )

        game, _ = Game.objects.update_or_create(
            steam_app_id="1245620", defaults=dict(title="ELDEN RING")
        )

        GameRequirement.objects.update_or_create(
            game=game, spec_tier="minimum",
            defaults=dict(
                cpu_text_raw="Intel Core i5-8400 or AMD Ryzen 5 2600",
                gpu_text_raw="NVIDIA GTX 1060 3GB or AMD RX 580 4GB",
                matched_cpu=cpu_5600, matched_gpu=gpu_5060,
                ram_gb_required=8, storage_gb_required=60,
                match_status="matched", match_confidence="0.900",
            ),
        )
        GameRequirement.objects.update_or_create(
            game=game, spec_tier="recommended",
            defaults=dict(
                cpu_text_raw="Intel Core i7-8700K or AMD Ryzen 5 3600X",
                gpu_text_raw="NVIDIA GTX 1070 8GB or AMD RX Vega 56 8GB",
                matched_cpu=cpu_7500f, matched_gpu=gpu_5070ti,
                ram_gb_required=16, storage_gb_required=60,
                match_status="matched", match_confidence="0.950",
            ),
        )

        self.stdout.write(self.style.SUCCESS(
            "샘플 데이터 생성 완료: 게임 1종, CPU 4종, GPU 2종, RAM 2종, 저장장치 2종, 그 외 부품 각 1~3종"
        ))
