"""
외부 벤치마크 아카이브(CPU_benchmark_v4.csv, CPU_r23_v2.csv,
GPU_benchmarks_v7.csv, GPU_scores_graphicsAPIs.csv)를 카탈로그의
PartCPU.benchmark_score / PartGPU.benchmark_score에 매핑해 저장한다.

주 소스: PassMark 계열(CPU_benchmark_v4의 cpuMark, GPU_benchmarks_v7의 G3Dmark)
보조 소스(주 소스에서 매칭 실패 시에만 사용): Cinebench R23, GPU 그래픽스API 점수
※ 서로 다른 벤치마크 체계라 점수 스케일이 다르므로 섞어 쓰지 않고 "주 소스 우선,
   실패 시에만 보조" 방식으로 처리한다.

매칭 방식: 아카이브의 이름(제조사+모델명이 합쳐진 문자열)과 우리 카탈로그의
"manufacturer + name" 조합을 rapidfuzz로 퍼지 매칭한다.

사용 예:
  python manage.py import_benchmark_scores ^
    --cpu-primary "C:/Users/GN/Downloads/CPU archive/CPU_benchmark_v4.csv" ^
    --cpu-secondary "C:/Users/GN/Downloads/CPU archive/CPU_r23_v2.csv" ^
    --gpu-primary "C:/Users/GN/Downloads/GPU archive/GPU_benchmarks_v7.csv" ^
    --gpu-secondary "C:/Users/GN/Downloads/GPU archive/GPU_scores_graphicsAPIs.csv"

  # 실제로 저장하지 않고 매칭 결과만 미리 보고 싶으면:
  python manage.py import_benchmark_scores ... --dry-run
"""
import csv
import sys

from django.core.management.base import BaseCommand, CommandError
from rapidfuzz import fuzz, process

from apps.parts.models import PartCPU, PartGPU

MATCH_CONFIDENCE_THRESHOLD = 0.75  # 벤치마크 점수는 정확도가 중요해 일반 매칭(0.6)보다 높게 잡는다

# *** 성능 참고 ***
# rapidfuzz가 컴파일된 C 확장이 아니라 순수 파이썬 폴백(fuzz_py.py 등)으로 동작하면
# WRatio처럼 여러 알고리즘을 합친 복합 스코어러는 체감상 멈춘 것처럼 느껴질 만큼 느려질 수 있다.
# 그래서 더 가벼운 token_sort_ratio를 쓰고, score_cutoff로 조기 종료를 유도한다.
# 컴파일된 버전이 도는지 확인하려면: python -c "import rapidfuzz; print(rapidfuzz.__file__)"
_SCORER = fuzz.token_sort_ratio


def _read_csv(path: str) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _to_int(value) -> int | None:
    try:
        return int(float(str(value).strip()))
    except (ValueError, TypeError):
        return None


def _best_match(query: str, candidates: dict[str, int], cutoff: float) -> tuple[str | None, int | None, float]:
    """candidates: {이름: 점수}. 반환: (매칭된 이름, 점수, 신뢰도 0~1)"""
    if not candidates:
        return None, None, 0.0
    result = process.extractOne(query, candidates.keys(), scorer=_SCORER, score_cutoff=cutoff * 100)
    if result is None:
        return None, None, 0.0
    name, score, _ = result
    return name, candidates[name], score / 100


class Command(BaseCommand):
    help = "CPU/GPU 벤치마크 아카이브 CSV를 카탈로그에 매핑해 benchmark_score를 갱신한다."

    def add_arguments(self, parser):
        parser.add_argument("--cpu-primary", type=str, help="CPU_benchmark_v4.csv 경로")
        parser.add_argument("--cpu-secondary", type=str, help="CPU_r23_v2.csv 경로(선택)")
        parser.add_argument("--gpu-primary", type=str, help="GPU_benchmarks_v7.csv 경로")
        parser.add_argument("--gpu-secondary", type=str, help="GPU_scores_graphicsAPIs.csv 경로(선택)")
        parser.add_argument("--dry-run", action="store_true", help="저장하지 않고 매칭 결과만 출력")

    def handle(self, *args, **options):
        if options["cpu_primary"]:
            self._process_cpu(options)
        if options["gpu_primary"]:
            self._process_gpu(options)
        if not options["cpu_primary"] and not options["gpu_primary"]:
            raise CommandError("--cpu-primary 또는 --gpu-primary 중 최소 하나는 지정해야 합니다.")

    def _process_cpu(self, options):
        primary_rows = _read_csv(options["cpu_primary"])
        primary_candidates = {
            row["cpuName"].strip(): _to_int(row["cpuMark"])
            for row in primary_rows if row.get("cpuName") and _to_int(row.get("cpuMark")) is not None
        }
        self.stdout.write(f"CPU 주 소스(PassMark) 로드: {len(primary_candidates)}개")

        secondary_candidates = {}
        if options["cpu_secondary"]:
            secondary_rows = _read_csv(options["cpu_secondary"])
            for row in secondary_rows:
                manufacturer = (row.get("manufacturer") or "").strip()
                name = (row.get("cpuName") or "").strip()
                score = _to_int(row.get("multiScore"))
                if name and score is not None:
                    combined = f"{manufacturer} {name}".strip()
                    secondary_candidates[combined] = score
            self.stdout.write(f"CPU 보조 소스(Cinebench R23) 로드: {len(secondary_candidates)}개")

        self._match_and_update(PartCPU, primary_candidates, secondary_candidates, options["dry_run"])

    def _process_gpu(self, options):
        primary_rows = _read_csv(options["gpu_primary"])
        primary_candidates = {
            row["gpuName"].strip(): _to_int(row["G3Dmark"])
            for row in primary_rows if row.get("gpuName") and _to_int(row.get("G3Dmark")) is not None
        }
        self.stdout.write(f"GPU 주 소스(PassMark G3D) 로드: {len(primary_candidates)}개")

        secondary_candidates = {}
        if options["gpu_secondary"]:
            secondary_rows = _read_csv(options["gpu_secondary"])
            for row in secondary_rows:
                manufacturer = (row.get("Manufacturer") or "").strip()
                name = (row.get("Device") or "").strip()
                # Vulkan을 우선, 없으면 CUDA, 그래도 없으면 OpenCL 순으로 사용
                score = _to_int(row.get("Vulkan")) or _to_int(row.get("CUDA")) or _to_int(row.get("OpenCL"))
                if name and score is not None:
                    combined = f"{manufacturer} {name}".strip()
                    secondary_candidates[combined] = score
            self.stdout.write(f"GPU 보조 소스(그래픽스API) 로드: {len(secondary_candidates)}개")

        self._match_and_update(PartGPU, primary_candidates, secondary_candidates, options["dry_run"])

    def _match_and_update(self, model, primary_candidates, secondary_candidates, dry_run):
        parts = list(model.objects.all())
        total = len(parts)
        matched = unmatched = 0
        # score_cutoff를 낮게 잡아 후보 비교를 조기에 포기시켜 속도를 올린다(정확도는 아래서 재확인).
        search_cutoff = 0.5

        for i, part in enumerate(parts, start=1):
            if i % 10 == 0 or i == total:
                self.stdout.write(f"  ... 진행 {i}/{total}", ending="\r")
                sys.stdout.flush()

            queries = [part.name]
            if part.manufacturer:
                queries.append(f"{part.manufacturer} {part.name}")

            best_name, best_score, best_confidence, best_source = None, None, 0.0, None
            for query in queries:
                name, score, confidence = _best_match(query, primary_candidates, search_cutoff)
                if confidence > best_confidence:
                    best_name, best_score, best_confidence, best_source = name, score, confidence, "주 소스"
                if best_confidence >= MATCH_CONFIDENCE_THRESHOLD:
                    break  # 이미 임계값을 넘었으면 두 번째 쿼리(제조사+이름)는 생략한다

            if best_confidence < MATCH_CONFIDENCE_THRESHOLD and secondary_candidates:
                for query in queries:
                    name, score, confidence = _best_match(query, secondary_candidates, search_cutoff)
                    if confidence > best_confidence:
                        best_name, best_score, best_confidence, best_source = name, score, confidence, "보조 소스"
                    if best_confidence >= MATCH_CONFIDENCE_THRESHOLD:
                        break

            if best_confidence >= MATCH_CONFIDENCE_THRESHOLD:
                matched += 1
                self.stdout.write(
                    f"  [{best_source}, 신뢰도 {best_confidence:.2f}] {part.name} -> "
                    f"{best_name} (점수 {best_score}) {'(dry-run, 저장 안 함)' if dry_run else ''}"
                )
                if not dry_run:
                    part.benchmark_score = best_score
                    part.save(update_fields=["benchmark_score"])
            else:
                unmatched += 1
                self.stdout.write(self.style.WARNING(f"  [매칭 실패] {part.name}"))

        self.stdout.write(self.style.SUCCESS(
            f"\n{model.__name__}: 매칭 {matched} / 실패 {unmatched} / 총 {total}"
        ))
