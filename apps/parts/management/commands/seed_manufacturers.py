"""
제조사(Manufacturer) 및 대표 제품 시리즈(ProductSeries) 기초 데이터 시딩.

PartCPU.brand / PartGPU.chipset_brand·board_partner / PartRAM.brand /
PartMotherboard.brand 는 on_delete=SET_NULL이라 이 명령을 먼저 돌리지 않아도
당장 에러가 나지는 않지만, sync_buildcores_opendb / update_all_prices 등
카탈로그 파이프라인에서 브랜드를 매핑하려면 조회 테이블이 미리 채워져
있어야 한다. 데이터 재수집 전에 먼저 실행할 것.

실행: python manage.py seed_manufacturers
"""
from django.core.management.base import BaseCommand

from apps.parts.models import Manufacturer, ProductSeries

# (표시 이름, 정규화 키)
_MANUFACTURERS = [
    ("Intel", "intel"),
    ("AMD", "amd"),
    ("NVIDIA", "nvidia"),
    ("ASUS", "asus"),
    ("MSI", "msi"),
    ("기가바이트", "gigabyte"),
    ("ASRock", "asrock"),
    ("조텍", "zotac"),
    ("PALIT", "palit"),  # [추가, 2026.07] GPU 목록 실측(RTX 5060 Ti)에서 확인
    ("ESSENCORE", "essencore"),  # [추가, 2026.07] RAM 목록 실측에서 확인(모기업)
    ("KLEVV", "klevv"),  # [추가, 2026.07] ESSENCORE의 소비자용 RAM 브랜드
    ("쿨러마스터", "coolermaster"),  # [추가, 2026.07] PSU 목록 실측에서 확인
    ("마이크로닉스", "micronics"),  # [추가, 2026.07] PSU 목록 실측에서 확인
    ("darkFlash", "darkflash"),  # [추가, 2026.07] 케이스 목록 실측에서 확인
    ("앱코", "abko"),
    ("DAVEN", "daven"),
    ("3RSYS", "3rsys"),
    ("PCCOOLER", "pccooler"),
    ("DEEPCOOL", "deepcool"),
    ("사파이어", "sapphire"),
    ("갤럭시", "galax"),
    ("이엠텍", "emtek"),
    ("삼성전자", "samsung"),
    ("SK하이닉스", "sk_hynix"),
    ("Corsair", "corsair"),
    ("G.Skill", "gskill"),
    ("Micron(Crucial)", "micron"),
    ("Kingston", "kingston"),
    ("TeamGroup", "teamgroup"),
]

# (제조사 정규화 키, 카테고리, 시리즈명)
_SERIES = [
    ("intel", ProductSeries.Category.CPU, "Core i5 14세대"),
    ("intel", ProductSeries.Category.CPU, "Core i7 14세대"),
    ("intel", ProductSeries.Category.CPU, "Core i9 14세대"),
    ("amd", ProductSeries.Category.CPU, "Ryzen 5 7000"),
    ("amd", ProductSeries.Category.CPU, "Ryzen 7 7000"),
    ("amd", ProductSeries.Category.CPU, "Ryzen 9 9000"),
    ("nvidia", ProductSeries.Category.GPU, "GeForce RTX 40"),
    ("nvidia", ProductSeries.Category.GPU, "GeForce RTX 50"),
    ("amd", ProductSeries.Category.GPU, "Radeon RX 7000"),
    ("corsair", ProductSeries.Category.RAM, "Vengeance"),
    ("gskill", ProductSeries.Category.RAM, "Trident Z"),
    ("asus", ProductSeries.Category.MOTHERBOARD, "ROG Strix"),
    ("asus", ProductSeries.Category.MOTHERBOARD, "TUF Gaming"),
    ("gigabyte", ProductSeries.Category.MOTHERBOARD, "AORUS Elite"),
]


class Command(BaseCommand):
    help = "Manufacturer/ProductSeries 기초 데이터를 시딩한다(idempotent, 여러 번 실행 가능)."

    def handle(self, *args, **options):
        manufacturers = {}
        created_count = 0
        for name, normalized in _MANUFACTURERS:
            obj, created = Manufacturer.objects.update_or_create(
                name_normalized=normalized, defaults={"name": name},
            )
            manufacturers[normalized] = obj
            created_count += int(created)
        self.stdout.write(self.style.SUCCESS(
            f"Manufacturer {len(_MANUFACTURERS)}개 확인(신규 {created_count}개)"
        ))

        series_created = 0
        for normalized, category, series_name in _SERIES:
            manufacturer = manufacturers.get(normalized)
            if not manufacturer:
                self.stdout.write(self.style.WARNING(f"제조사 미발견, 시리즈 건너뜀: {normalized}/{series_name}"))
                continue
            _, created = ProductSeries.objects.update_or_create(
                manufacturer=manufacturer, category=category, name=series_name,
            )
            series_created += int(created)
        self.stdout.write(self.style.SUCCESS(
            f"ProductSeries {len(_SERIES)}개 확인(신규 {series_created}개)"
        ))
        self.stdout.write(
            "참고: 이 목록은 시작점일 뿐입니다. 실제 카탈로그 수집 후 빠진 제조사/시리즈가 "
            "있으면 이 명령 파일의 _MANUFACTURERS / _SERIES에 추가하고 다시 실행하세요."
        )
