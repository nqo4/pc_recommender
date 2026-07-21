"""
BuildCores OpenDB(GitHub) 미러링 연동 (기획서 5.3, 10.2 확인 필요 항목 실제 구현)
근거: https://github.com/buildcores/buildcores-open-db

*** 실제 확인된 사실(2026.07, 저장소 README + 실제 샘플 JSON 확인) ***
- 공식 검색 API가 없다. 부품이 UUID 파일명으로 저장되어 있어(예: open-db/GPU/xxxx.json),
  이름으로 찾으려면 저장소 전체를 받아서 우리가 직접 인덱싱해야 한다.
- 라이선스: Open Data Commons Attribution License(ODC-By v1.0) — 출처 표기 조건으로 사용 가능.
- GPU 스키마(실제 확인됨): metadata.name/manufacturer, length, tdp, core_base_clock,
  core_boost_clock, memory, memory_type 등
- PCCase 스키마(실제 확인됨): metadata.name/manufacturer, max_video_card_length,
  max_cpu_cooler_height, supported_motherboard_form_factors, dimensions_mm 등
- Motherboard 스키마(실제 확인됨): metadata.name, socket, memory.ram_type, form_factor 등
- PSU 스키마(실제 확인됨): metadata.name, wattage, length, form_factor 등
- CPUCooler 스키마(실제 확인됨): metadata.name, water_cooled, height, radiator_size,
  cpu_sockets 등
- RAM 스키마(실제 확인됨): metadata.name, ram_type, capacity(모듈 합계), speed 등
- CPU 스키마(실제 확인됨): metadata.name, socket, cores.total/threads,
  clocks.performance.base/boost, specifications.tdp 등

사용 예:
  python manage.py sync_buildcores_opendb --categories gpu,case,motherboard,psu,cooler,ram
  python manage.py sync_buildcores_opendb --categories motherboard,psu,cooler,ram --dry-run
"""
import io
import json
import logging
import os
import re
import zipfile

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from rapidfuzz import fuzz, process

from apps.parts.models import PartCPU, PartGPU, PartCase, PartMotherboard, PartPSU, PartCooler, PartRAM

logger = logging.getLogger(__name__)

REPO_ZIP_URL = "https://codeload.github.com/buildcores/buildcores-open-db/zip/refs/heads/main"
CACHE_DIR_NAME = ".buildcores_cache"
MATCH_CONFIDENCE_THRESHOLD = 0.75

# BuildCores 폼팩터 표기 -> 우리 카탈로그 표기 (메인보드/케이스 공용)
FORM_FACTOR_MAP = {
    "ATX": "ATX",
    "Micro ATX": "M-ATX",
    "MicroATX": "M-ATX",
    "Mini-ITX": "ITX",
    "Mini ITX": "ITX",
}

# PSU 폼팩터는 우리 카탈로그 choices가 ATX/SFX뿐이라, 매핑 안 되는 값(SFX-L, Flex ATX 등)은
# 건드리지 않고 기존 값을 그대로 둔다(잘못된 choice를 넣어 저장 실패하는 것을 방지).
PSU_FORM_FACTOR_MAP = {
    "ATX": "ATX",
    "SFX": "SFX",
}


def _download_and_extract_repo(cache_dir: str, force: bool = False) -> str:
    """
    저장소를 zip으로 통째로 받아 압축을 푼다(검색 API가 없어 미러링이 유일한 방법).
    반환값: 압축 해제된 저장소 루트 폴더 경로(예: .../buildcores-open-db-main)
    """
    extracted_marker = None
    if os.path.isdir(cache_dir) and not force:
        for name in os.listdir(cache_dir):
            if name.startswith("buildcores-open-db-"):
                extracted_marker = os.path.join(cache_dir, name)
                break
    if extracted_marker:
        return extracted_marker

    os.makedirs(cache_dir, exist_ok=True)
    headers = {}
    if getattr(settings, "BUILDCORES_GITHUB_TOKEN", ""):
        headers["Authorization"] = f"token {settings.BUILDCORES_GITHUB_TOKEN}"

    resp = requests.get(REPO_ZIP_URL, headers=headers, timeout=60)
    resp.raise_for_status()

    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        zf.extractall(cache_dir)

    for name in os.listdir(cache_dir):
        if name.startswith("buildcores-open-db-"):
            return os.path.join(cache_dir, name)
    raise CommandError("압축 해제 후 buildcores-open-db-* 폴더를 찾지 못했습니다.")


def _load_category_json_files(repo_root: str, category: str) -> list[dict]:
    category_dir = os.path.join(repo_root, "open-db", category)
    if not os.path.isdir(category_dir):
        return []
    items = []
    for filename in os.listdir(category_dir):
        if not filename.endswith(".json"):
            continue
        try:
            with open(os.path.join(category_dir, filename), encoding="utf-8") as f:
                items.append(json.load(f))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("BuildCores JSON 읽기 실패(%s): %s", filename, exc)
    return items


def _best_match(query: str, candidates: dict[str, dict]) -> tuple[str | None, float]:
    if not candidates:
        return None, 0.0
    result = process.extractOne(query, candidates.keys(), scorer=fuzz.token_sort_ratio, score_cutoff=50)
    if result is None:
        return None, 0.0
    name, score, _ = result
    return name, score / 100


def _cpu_model_code(name: str) -> str:
    """
    "Intel Core i5-12600K @ 3.70GHz" -> "I5-12600K"
    "Intel Xeon E3-1245 v5 @ 3.50GHz" -> "E3-1245 V5"
    CPU는 "12600K"와 "12600"처럼 접미사 하나 차이로 완전히 다른 제품인 경우가
    많아서, 유사도 점수와 별개로 이 모델 코드가 정확히 일치하는지 추가로
    검증한다(마지막 2단어를 기준으로 — Xeon의 "v5" 같은 버전 접미사 대응).
    """
    cleaned = re.sub(r"@\s*[\d.]+\s*GHz", "", name, flags=re.IGNORECASE).strip()
    tokens = cleaned.split()
    return " ".join(tokens[-2:]).upper() if tokens else ""


class Command(BaseCommand):
    help = "BuildCores OpenDB(GitHub 미러링)에서 물리 치수를 가져와 카탈로그에 매핑한다."

    def add_arguments(self, parser):
        parser.add_argument(
            "--categories", type=str, default="gpu,case",
            help="쉼표로 구분(실제 매핑 구현된 카테고리: cpu, gpu, case, motherboard, psu, cooler, ram)",
        )
        parser.add_argument("--force-redownload", action="store_true", help="캐시를 무시하고 저장소를 다시 받는다")
        parser.add_argument("--dry-run", action="store_true", help="저장하지 않고 매칭 결과만 출력")
        parser.add_argument(
            "--list-categories", action="store_true",
            help="open-db/ 안의 실제 폴더(카테고리) 이름 전체를 출력하고 종료",
        )
        parser.add_argument(
            "--inspect", type=str, default=None,
            help="지정한 카테고리 폴더의 샘플 JSON 파일 1개를 그대로 출력하고 종료 "
                 "(예: --inspect Motherboard). 정확한 폴더명은 --list-categories로 먼저 확인",
        )

    def handle(self, *args, **options):
        cache_dir = os.path.join(settings.BASE_DIR, CACHE_DIR_NAME)

        self.stdout.write("BuildCores OpenDB 저장소 다운로드 중(최초 1회, 용량이 커서 시간이 걸릴 수 있습니다)...")
        try:
            repo_root = _download_and_extract_repo(cache_dir, force=options["force_redownload"])
        except requests.RequestException as exc:
            raise CommandError(f"저장소 다운로드 실패: {exc}")
        self.stdout.write(self.style.SUCCESS(f"저장소 준비 완료: {repo_root}"))

        if options["list_categories"]:
            open_db_dir = os.path.join(repo_root, "open-db")
            folders = sorted(
                name for name in os.listdir(open_db_dir) if os.path.isdir(os.path.join(open_db_dir, name))
            )
            self.stdout.write(f"\n=== open-db/ 안의 카테고리 폴더 {len(folders)}개 ===")
            for name in folders:
                count = len(os.listdir(os.path.join(open_db_dir, name)))
                self.stdout.write(f"  {name} ({count}개 파일)")
            return

        if options["inspect"]:
            items = _load_category_json_files(repo_root, options["inspect"])
            if not items:
                self.stdout.write(self.style.WARNING(
                    f"'{options['inspect']}' 폴더를 못 찾았거나 비어있습니다. "
                    "--list-categories로 정확한 폴더명을 먼저 확인해주세요."
                ))
                return
            self.stdout.write(f"\n=== {options['inspect']} 샘플 (전체 {len(items)}개 중 1개) ===")
            self.stdout.write(json.dumps(items[0], indent=2, ensure_ascii=False))
            return

        categories = [c.strip().lower() for c in options["categories"].split(",") if c.strip()]

        if "cpu" in categories:
            self._sync_cpu(repo_root, options["dry_run"])
        if "gpu" in categories:
            self._sync_gpu(repo_root, options["dry_run"])
        if "case" in categories:
            self._sync_case(repo_root, options["dry_run"])
        if "motherboard" in categories:
            self._sync_motherboard(repo_root, options["dry_run"])
        if "psu" in categories:
            self._sync_psu(repo_root, options["dry_run"])
        if "cooler" in categories:
            self._sync_cooler(repo_root, options["dry_run"])
        if "ram" in categories:
            self._sync_ram(repo_root, options["dry_run"])

        unsupported = set(categories) - {"cpu", "gpu", "case", "motherboard", "psu", "cooler", "ram"}
        if unsupported:
            self.stdout.write(self.style.WARNING(
                f"\n아직 실제 매핑이 구현되지 않은 카테고리: {', '.join(unsupported)}"
            ))

    def _sync_gpu(self, repo_root, dry_run):
        self.stdout.write("\n=== GPU ===")
        items = _load_category_json_files(repo_root, "GPU")
        self.stdout.write(f"BuildCores GPU 항목: {len(items)}개")

        candidates = {}
        for item in items:
            meta = item.get("metadata", {})
            name = meta.get("name")
            if name:
                candidates[name] = item

        matched = unmatched = 0
        for part in PartGPU.objects.all():
            best_name, confidence = _best_match(part.name, candidates)
            if confidence < MATCH_CONFIDENCE_THRESHOLD:
                unmatched += 1
                continue

            item = candidates[best_name]
            length_mm = item.get("length")
            self.stdout.write(
                f"  [신뢰도 {confidence:.2f}] {part.name} -> {best_name} "
                f"(length={length_mm}mm) {'(dry-run)' if dry_run else ''}"
            )
            if not dry_run and length_mm:
                part.length_mm = int(length_mm)
                part.spec_source = "buildcores"
                part.save(update_fields=["length_mm", "spec_source"])
            matched += 1

        self.stdout.write(self.style.SUCCESS(f"GPU: 매칭 {matched} / 실패 {unmatched}"))

    def _sync_case(self, repo_root, dry_run):
        self.stdout.write("\n=== CASE ===")
        items = _load_category_json_files(repo_root, "PCCase")
        self.stdout.write(f"BuildCores PCCase 항목: {len(items)}개")

        candidates = {}
        for item in items:
            meta = item.get("metadata", {})
            name = meta.get("name")
            if name:
                candidates[name] = item

        matched = unmatched = 0
        for part in PartCase.objects.all():
            best_name, confidence = _best_match(part.name, candidates)
            if confidence < MATCH_CONFIDENCE_THRESHOLD:
                unmatched += 1
                continue

            item = candidates[best_name]
            max_gpu_length = item.get("max_video_card_length")
            max_cooler_height = item.get("max_cpu_cooler_height")
            raw_form_factors = item.get("supported_motherboard_form_factors", [])
            mapped_form_factors = [FORM_FACTOR_MAP.get(ff, ff) for ff in raw_form_factors]

            self.stdout.write(
                f"  [신뢰도 {confidence:.2f}] {part.name} -> {best_name} "
                f"(GPU여유={max_gpu_length}mm, 쿨러높이={max_cooler_height}mm, 폼팩터={mapped_form_factors}) "
                f"{'(dry-run)' if dry_run else ''}"
            )
            if not dry_run:
                if max_gpu_length:
                    part.max_gpu_length_mm = int(max_gpu_length)
                if max_cooler_height:
                    part.max_cooler_height_mm = int(max_cooler_height)
                if mapped_form_factors:
                    part.supported_form_factors = mapped_form_factors
                part.spec_source = "buildcores"
                part.save(update_fields=[
                    "max_gpu_length_mm", "max_cooler_height_mm", "supported_form_factors", "spec_source",
                ])
            matched += 1

        self.stdout.write(self.style.SUCCESS(f"CASE: 매칭 {matched} / 실패 {unmatched}"))
        self.stdout.write(
            "  참고: max_psu_length_mm, supported_radiator_sizes_mm은 이번에 확인한 "
            "PCCase 샘플에 값이 없어서(빈 배열/필드 부재) 이번 연동 범위에서 제외했습니다."
        )

    def _sync_motherboard(self, repo_root, dry_run):
        self.stdout.write("\n=== MOTHERBOARD ===")
        items = _load_category_json_files(repo_root, "Motherboard")
        self.stdout.write(f"BuildCores Motherboard 항목: {len(items)}개")

        candidates = {}
        for item in items:
            name = item.get("metadata", {}).get("name")
            if name:
                candidates[name] = item

        matched = unmatched = 0
        for part in PartMotherboard.objects.all():
            best_name, confidence = _best_match(part.name, candidates)
            if confidence < MATCH_CONFIDENCE_THRESHOLD:
                unmatched += 1
                continue

            item = candidates[best_name]
            socket = item.get("socket")
            ram_type = item.get("memory", {}).get("ram_type")
            mapped_form_factor = FORM_FACTOR_MAP.get(item.get("form_factor", ""))

            self.stdout.write(
                f"  [신뢰도 {confidence:.2f}] {part.name} -> {best_name} "
                f"(소켓={socket}, RAM타입={ram_type}, 폼팩터={mapped_form_factor}) "
                f"{'(dry-run)' if dry_run else ''}"
            )
            if not dry_run:
                update_fields = ["spec_source"]
                if socket:
                    part.socket = socket
                    update_fields.append("socket")
                if ram_type in {"DDR4", "DDR5"}:
                    part.ram_type = ram_type
                    update_fields.append("ram_type")
                if mapped_form_factor:
                    part.form_factor = mapped_form_factor
                    update_fields.append("form_factor")
                part.spec_source = "buildcores"
                part.save(update_fields=update_fields)
            matched += 1

        self.stdout.write(self.style.SUCCESS(f"MOTHERBOARD: 매칭 {matched} / 실패 {unmatched}"))

    def _sync_psu(self, repo_root, dry_run):
        self.stdout.write("\n=== PSU ===")
        items = _load_category_json_files(repo_root, "PSU")
        self.stdout.write(f"BuildCores PSU 항목: {len(items)}개")

        candidates = {}
        for item in items:
            name = item.get("metadata", {}).get("name")
            if name:
                candidates[name] = item

        matched = unmatched = 0
        for part in PartPSU.objects.all():
            best_name, confidence = _best_match(part.name, candidates)
            if confidence < MATCH_CONFIDENCE_THRESHOLD:
                unmatched += 1
                continue

            item = candidates[best_name]
            wattage = item.get("wattage")
            length_mm = item.get("length")
            mapped_form_factor = PSU_FORM_FACTOR_MAP.get(item.get("form_factor", ""))

            self.stdout.write(
                f"  [신뢰도 {confidence:.2f}] {part.name} -> {best_name} "
                f"(출력={wattage}W, 길이={length_mm}mm, 폼팩터={mapped_form_factor}) "
                f"{'(dry-run)' if dry_run else ''}"
            )
            if not dry_run:
                update_fields = ["spec_source"]
                if wattage:
                    part.wattage_w = int(wattage)
                    update_fields.append("wattage_w")
                if length_mm:
                    part.length_mm = int(length_mm)
                    update_fields.append("length_mm")
                if mapped_form_factor:
                    part.form_factor = mapped_form_factor
                    update_fields.append("form_factor")
                part.spec_source = "buildcores"
                part.save(update_fields=update_fields)
            matched += 1

        self.stdout.write(self.style.SUCCESS(f"PSU: 매칭 {matched} / 실패 {unmatched}"))

    def _sync_cooler(self, repo_root, dry_run):
        self.stdout.write("\n=== COOLER ===")
        items = _load_category_json_files(repo_root, "CPUCooler")
        self.stdout.write(f"BuildCores CPUCooler 항목: {len(items)}개")

        candidates = {}
        for item in items:
            name = item.get("metadata", {}).get("name")
            if name:
                candidates[name] = item

        matched = unmatched = 0
        for part in PartCooler.objects.all():
            best_name, confidence = _best_match(part.name, candidates)
            if confidence < MATCH_CONFIDENCE_THRESHOLD:
                unmatched += 1
                continue

            item = candidates[best_name]
            water_cooled = bool(item.get("water_cooled"))
            height_mm = item.get("height")
            radiator_size_mm = item.get("radiator_size")
            supported_sockets = item.get("cpu_sockets", [])

            self.stdout.write(
                f"  [신뢰도 {confidence:.2f}] {part.name} -> {best_name} "
                f"({'수랭' if water_cooled else '공랭'}, 높이={height_mm}mm, "
                f"라디에이터={radiator_size_mm}mm) {'(dry-run)' if dry_run else ''}"
            )
            if not dry_run:
                update_fields = ["spec_source"]
                part.cooling_type = PartCooler.CoolingType.LIQUID if water_cooled else PartCooler.CoolingType.AIR
                update_fields.append("cooling_type")
                # height_mm은 공랭 전용(조건7), radiator_size_mm은 수랭 전용(조건9) — 우리 모델 설계와 맞춰
                # 해당 안 되는 쪽 필드는 건드리지 않는다.
                if not water_cooled and height_mm:
                    part.height_mm = int(height_mm)
                    update_fields.append("height_mm")
                if water_cooled and radiator_size_mm:
                    part.radiator_size_mm = int(radiator_size_mm)
                    update_fields.append("radiator_size_mm")
                if supported_sockets:
                    part.supported_sockets = supported_sockets
                    update_fields.append("supported_sockets")
                part.spec_source = "buildcores"
                part.save(update_fields=update_fields)
            matched += 1

        self.stdout.write(self.style.SUCCESS(f"COOLER: 매칭 {matched} / 실패 {unmatched}"))
        self.stdout.write("  참고: ram_clearance_mm(조건10)은 BuildCores CPUCooler 스키마에 없어 이번 범위에서 제외했습니다.")

    def _sync_ram(self, repo_root, dry_run):
        self.stdout.write("\n=== RAM ===")
        items = _load_category_json_files(repo_root, "RAM")
        self.stdout.write(f"BuildCores RAM 항목: {len(items)}개")

        candidates = {}
        for item in items:
            name = item.get("metadata", {}).get("name")
            if name:
                candidates[name] = item

        matched = unmatched = 0
        for part in PartRAM.objects.all():
            best_name, confidence = _best_match(part.name, candidates)
            if confidence < MATCH_CONFIDENCE_THRESHOLD:
                unmatched += 1
                continue

            item = candidates[best_name]
            ddr_type = item.get("ram_type")
            capacity_gb = item.get("capacity")
            speed_mhz = item.get("speed")

            self.stdout.write(
                f"  [신뢰도 {confidence:.2f}] {part.name} -> {best_name} "
                f"(타입={ddr_type}, 용량={capacity_gb}GB, 속도={speed_mhz}MHz) "
                f"{'(dry-run)' if dry_run else ''}"
            )
            if not dry_run:
                update_fields = ["spec_source"]
                if ddr_type in {"DDR4", "DDR5"}:
                    part.ddr_type = ddr_type
                    update_fields.append("ddr_type")
                if capacity_gb:
                    part.capacity_gb = int(capacity_gb)
                    update_fields.append("capacity_gb")
                if speed_mhz:
                    part.speed_mhz = int(speed_mhz)
                    update_fields.append("speed_mhz")
                part.spec_source = "buildcores"
                part.save(update_fields=update_fields)
            matched += 1

        self.stdout.write(self.style.SUCCESS(f"RAM: 매칭 {matched} / 실패 {unmatched}"))
        self.stdout.write("  참고: heatsink_height_mm(조건10)은 BuildCores RAM 스키마에 없어 이번 범위에서 제외했습니다.")

    def _sync_cpu(self, repo_root, dry_run):
        # *** 확정(2026.07): CPU는 "i5-12600K"와 "i5-12600"처럼 접미사/세대 숫자 하나만
        # 다른 모델이 굉장히 많아서, 일반 임계값(0.75)으로는 전혀 다른 스펙을 가진
        # 모델끼리 잘못 매칭되는 사고가 실제로 있었다(예: 12700K가 11700으로 매칭).
        # CPU만 훨씬 엄격한 기준을 적용한다 — 그래도 완벽하지 않을 수 있으니
        # dry-run 결과를 사람이 한 번 훑어보는 걸 권장한다.
        CPU_MATCH_CONFIDENCE_THRESHOLD = 0.95

        self.stdout.write("\n=== CPU ===")
        items = _load_category_json_files(repo_root, "CPU")
        self.stdout.write(f"BuildCores CPU 항목: {len(items)}개")

        candidates = {}
        for item in items:
            name = item.get("metadata", {}).get("name")
            if name:
                candidates[name] = item

        matched = unmatched = 0
        for part in PartCPU.objects.all():
            best_name, confidence = _best_match(part.name, candidates)
            if confidence < CPU_MATCH_CONFIDENCE_THRESHOLD:
                unmatched += 1
                continue
            if _cpu_model_code(part.name) != _cpu_model_code(best_name):
                unmatched += 1
                continue

            item = candidates[best_name]
            socket = item.get("socket")
            cores_total = item.get("cores", {}).get("total")
            threads_total = item.get("cores", {}).get("threads")
            base_clock = item.get("clocks", {}).get("performance", {}).get("base")
            boost_clock = item.get("clocks", {}).get("performance", {}).get("boost")
            tdp = item.get("specifications", {}).get("tdp")

            self.stdout.write(
                f"  [신뢰도 {confidence:.2f}] {part.name} -> {best_name} "
                f"(소켓={socket}, 코어/스레드={cores_total}/{threads_total}, "
                f"클럭={base_clock}~{boost_clock}GHz, TDP={tdp}W) "
                f"{'(dry-run)' if dry_run else ''}"
            )
            if not dry_run:
                update_fields = ["spec_source"]
                if socket:
                    part.socket = socket
                    update_fields.append("socket")
                if cores_total:
                    part.cores = int(cores_total)
                    update_fields.append("cores")
                if threads_total:
                    part.threads = int(threads_total)
                    update_fields.append("threads")
                if base_clock:
                    part.base_clock_ghz = base_clock
                    update_fields.append("base_clock_ghz")
                if boost_clock:
                    part.boost_clock_ghz = boost_clock
                    update_fields.append("boost_clock_ghz")
                if tdp:
                    part.tdp_w = int(tdp)
                    update_fields.append("tdp_w")
                part.spec_source = "buildcores"
                part.save(update_fields=update_fields)
            matched += 1

        self.stdout.write(self.style.SUCCESS(f"CPU: 매칭 {matched} / 실패 {unmatched}"))
        self.stdout.write("  참고: 소켓 표기가 우리 카탈로그(예: 'LGA 1700')와 BuildCores(예: 'sTR5')가 다를 수 있으니 반영 후 확인 필요.")
