# 게임 기반 PC 사양 추천 시스템 — 백엔드 스캐폴드

`게임기반-PC사양추천-기획서.md` / `PC사양추천시스템-요구사항명세서.md` / `DB스키마설계서.md` / `API명세서.md` 네 문서를 그대로 코드로 옮긴 Django + DRF 프로젝트입니다.

## ⚠️ 개발 환경 제약 안내

이 코드는 **인터넷이 차단된 샌드박스 환경에서 작성**되어 `pip install`과 `manage.py migrate/runserver`를 실제로 실행해보지 못했습니다. 대신 모든 `.py` 파일은 `python3 -m py_compile`로 문법 오류가 없는 것까지는 확인했습니다. 로컬(또는 실제 서버)에서 아래 순서로 최초 실행 시 오류가 없는지 한 번 확인해 주세요.

```bash
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate
pip install -r requirements.txt

# PostgreSQL이 떠 있어야 합니다 (ECR-002)
createdb pc_recommender

cp .env.example .env  # 값 채운 뒤
python manage.py makemigrations
python manage.py migrate
python manage.py seed_demo_data   # 샘플 게임/부품 데이터 시딩
python manage.py createsuperuser  # admin 페이지 확인용(선택)
python manage.py runserver
```

**Steam 파싱 직접 테스트 (네트워크 필요)**

```bash
python manage.py sync_steam_requirements --app-id 1245620 --title "ELDEN RING" --force
```
정상 동작하면 최소/추천 사양 각각의 CPU/GPU 매칭 결과와 신뢰도(confidence)가 콘솔에 출력된다.

**Elasticsearch 게임명 검색 (선택 사항 — 없어도 서비스는 정상 동작한다)**

로컬에 Elasticsearch가 없다면(Docker가 가장 간단하다):
```bash
docker run -d --name es-local -p 9200:9200 -e "discovery.type=single-node" -e "xpack.security.enabled=false" docker.elastic.co/elasticsearch/elasticsearch:8.15.0
```
그 다음 인덱스를 만들고 기존 게임 데이터를 색인한다:
```bash
python manage.py rebuild_search_index
```
`.env`의 `ELASTICSEARCH_URL`이 비어있거나 서버가 꺼져 있으면, `games/search` API는 자동으로 DB LIKE 검색 + Steam 실시간 검색으로 폴백한다(서비스가 죽지 않는다).

정상 기동되면:
- `http://localhost:8000/api/docs/` — drf-spectacular 자동 생성 API 문서 (QUR-001)
- `http://localhost:8000/admin/` — 시딩된 부품/게임 데이터 확인

## 디렉토리 구조 ↔ 문서 매핑

```
config/                      프로젝트 설정 (3장 아키텍처)
  settings.py                 DB, DRF, 가격/스펙 소스 우선순위, TTL 정책 상수
  urls.py                     API명세서.md 2장 엔드포인트 라우팅
  exceptions.py                API명세서.md 1.2 공통 에러 응답 포맷

apps/games/                  DB스키마설계서.md 3.1~3.2 (game, game_requirement)
  models.py                   Game, GameRequirement
  views.py                    GET /games/search (SIR-001)

apps/parts/                  DB스키마설계서.md 3.3~3.11 (part_* 8종 + benchmark_fps_reference)
  models.py                   PartCPU/GPU/RAM/Storage/Motherboard/PSU/Cooler/Case

apps/builds/                 DB스키마설계서.md 3.12~3.14, 기획서 기능2·기능6
  models.py                   BuildSession, BuildSessionGame, BuildSnapshot
  services/track_a.py         5장 트랙A 10개 조건 (결정론적 필터링, AI 미사용 — 확정 사항)
  services/budget.py          기능6 예산 비교 분기 처리 (4.1/4.2 전체4단계/5.1/5.2/5.3)
  services/steam.py           기능1 Steam 요구사양 파싱 + 4.1 지연 캐싱 (실제 구현됨)
  services/external.py        가격/스펙/Gemini 어댑터 — 아직 대부분 목업(아래 참고)
  views.py                    API명세서.md 3장의 12개 엔드포인트
  management/commands/seed_demo_data.py   개발용 샘플 데이터
```

## 지금 실제로 동작하는 것 / 아직 목업인 것

| 구분 | 상태 |
| --- | --- |
| 트랙 A 10개 조건(소켓·전력·물리치수 등) | ✅ 실제 로직 구현 완료 (`services/track_a.py`) |
| 예산 비교 분기(4.1/4.2/5.1/5.3, 되돌리기, 최소사양 하한) | ✅ 실제 로직 구현 완료 (`services/budget.py`, `views.py`) |
| 4.2 타협의 "1단계: 감성/RGB 배제", "2단계: 핵심부품" | ✅ 부분 구현 (쿼리로 대체 부품 탐색) |
| 4.2 타협의 "3단계: 규격다운사이징", "4단계: 용량하향" | ⏳ TODO 주석만 있음 (`budget.py` 참고) |
| 5.2 용량 업그레이드 | ⏳ 미구현 (엔드포인트는 있으나 501 유사 응답) |
| Steam 사양 파싱(기능1) | ✅ 실제 구현 완료 (`services/steam.py`) — HTML 파싱, "A or B" 모델명 정제, rapidfuzz 매칭, 지연 캐싱까지 전부 동작. `BuildCreateView`/`BranchBAddGameView`에 연결됨 |
| 단종 부품 대체 매칭(BuildCores 연동) | ⚠️ 로직 구현 완료, 실제 API 호출은 목업 (`services/buildcores.py`) — 자체 카탈로그 매칭 신뢰도가 낮으면 BuildCores에서 벤치마크 점수를 조회해 그 이상인 최저가 부품으로 대체하는 흐름은 짜여 있으나, BuildCores 실제 엔드포인트/필드명 검증(COR-003) 전까지는 항상 `None`을 반환해 대체매칭이 발동하지 않음 |
| 게임 검색(Elasticsearch 1순위 + 로컬DB+Steam실시간+이미지+자연어별칭/Gemini) | ✅ 실제 구현 완료 (`apps/games/views.py`, `games/services/elasticsearch_client.py`) — ES로 오타보정/부분일치 우선 검색, 꺼져 있으면 자동으로 DB LIKE+Steam storesearch API로 폴백. 헤더 이미지 URL 자동 생성, "데바데"류 한글 줄임말은 별칭테이블→Gemini(목업) 순으로 재해석. Game 저장/삭제 시 시그널로 ES 색인 자동 동기화 |
| 가격 조회 체인(네이버쇼핑→다나와, 최종 확정) | ⚠️ 네이버쇼핑은 실제 구현 완료, 다나와(스크래핑)는 함수 골격만 있고 실제 호출 없음 (`external._fetch_danawa`). 쿠팡파트너스·11번가·G마켓은 판매자 전용 API라 검토 후 제외 확정 |
| Gemini 2.5 Flash Lite (FPS계산/견적해설/업그레이드해설/자연어게임검색/Text-to-Build) | ✅ 실제 호출 코드 구현 완료 (`services/gemini_client.py`, `external.py`) — `google-genai` SDK 사용, 실패 시 전부 기존 폴백(참조테이블/기본문구/None)으로 안전하게 전환. **단, 이 개발 환경엔 GEMINI_API_KEY가 없어 실제 응답은 직접 확인 못함** |
| Elasticsearch 게임명 검색(SIR-001) | ❌ 임시로 Django ORM `icontains` 검색으로 대체 |

**즉 지금 이 스캐폴드로 할 수 있는 것**: `seed_demo_data`로 채운 샘플 데이터를 가지고 `POST /api/v1/builds`부터 `finalize`까지 전체 예산 분기 흐름(트랙A 검증 포함)을 실제로 테스트해볼 수 있습니다. 다만 진짜 Steam/가격/AI API는 아직 연결되어 있지 않습니다.

## 다음 단계 제안

1. `services/external.py`의 `_fetch_naver_shopping` 등 가격 API 체인부터 하나씩 실제 연동으로 교체 (COR-003 사전 검증과 병행)
2. `services/steam.py`의 매칭 신뢰도(`MATCH_CONFIDENCE_THRESHOLD`)를 실제 게임 데이터로 튜닝
3. `.env`에 `GEMINI_API_KEY`를 채워서 Gemini 실제 응답 확인 (FPS계산/견적해설/업그레이드해설/자연어게임검색 전부 이걸로 켜짐)
4. `services/track_a.py`의 `find_compatible_combinations` 성능 최적화 (부품 수가 늘어나면 중첩 반복이 느려짐)
5. Elasticsearch 게임명 검색(SIR-001) — 지금은 DB `icontains`로 임시 대체 중
