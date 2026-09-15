# FurniSketch 추론 서버 아키텍처 설계

- 날짜: 2026-09-14
- 상태: 승인 대기

## 배경

FurniSketch는 사용자가 손으로 그린 가구 스케치를 입력받아, 실제 판매 중인 상품 중 가장 비슷한 것을 찾아주는 서비스다. 핵심 파이프라인은 3단계 하이브리드 매칭(스케치 정규화 → 속성 추출/필터링 → 임베딩 재랭킹)이며, 이를 실제로 서빙할 백엔드 아키텍처를 정한다.

참고 자료: `FastAPI + Supabase 기반 추론 서버 아키텍처` 다이어그램(비동기 요청 처리, JWT 인증, Redis 큐, 스케일 아웃 가능한 추론 워커, Supabase 통합 백엔드, 모니터링 스택으로 구성된 실전형 구성).

## 목표 / 제약

- 9월 ML/DL 수업 프로젝트. 실제 서비스 수준으로 최대한 실전처럼 구성하되, 수업 프로젝트 범위를 벗어나는 요소는 걷어낸다.
- Docker 기반으로 구성한다.
- 큐는 별도 인프라(Redis) 없이 Supabase로 처리한다.
- 워커는 docker-compose scale로 다중화한다.
- 모니터링은 로깅만 한다 (Prometheus/Grafana 등 풀 스택 제외).
- 클라이언트는 웹 앱만 지원한다 (모바일 제외).
- 모델 가중치는 Docker 이미지에 포함하지 않고, Supabase Storage(S3 호환)에서 컨테이너 시작 시 다운로드한다.

## 전체 아키텍처

```
[Web App] --REST--> [FastAPI API 서버] --enqueue--> [pgmq (Supabase Postgres)]
                            |                              |
                       [Supabase Auth/DB/Storage] <---- [Worker 1..N (docker-compose scale)]
                       [Storage: models 버킷] --최초 다운로드--> [Worker 로컬 모델 캐시 볼륨]
```

레퍼런스 다이어그램의 골격(비동기 job 기반 처리, JWT 인증, 워커 스케일아웃, Supabase 통합 백엔드)은 그대로 채택하고, Redis 큐는 Supabase의 pgmq 확장으로 대체한다. 풀 모니터링 스택(Loki/Prometheus/Grafana)은 로깅으로 축소한다. 모델 가중치는 이미지 빌드에 포함하지 않고 Supabase Storage에서 받아 워커 로컬 볼륨에 캐시한다 — 모델 교체 시 이미지 재빌드 없이 버킷만 갱신하면 된다.

## 컴포넌트

### 1. FastAPI API 서버

- `POST /jobs`: 스케치 이미지를 받아
  1. Supabase Storage에 원본 스케치 저장
  2. `jobs` 테이블에 row 생성 (status=`pending`)
  3. pgmq에 job 메시지 enqueue
  4. `job_id` 응답
- `GET /jobs/{id}`: job 상태(`pending`/`processing`/`done`/`failed`)와 완료 시 매칭 상품 결과 목록 반환
- Pydantic으로 업로드 이미지 포맷/크기 검증
- Supabase Auth 발급 JWT 검증 — 로그인한 사용자만 job 생성 가능
- Rate limiting: slowapi 등 경량 미들웨어로 요청 제한

### 2. 큐 (pgmq)

- Supabase Postgres 확장 `pgmq` 사용. Redis 없이 SQS와 유사한 enqueue/dequeue/visibility timeout을 SQL로 제공.
- 워커가 polling으로 dequeue.
- 처리 실패 시 visibility timeout 경과 후 자동 재수신. 재시도 횟수 초과 시 dead-letter 큐로 이동.

### 3. Inference Worker

- 동일한 Docker 이미지를 `docker-compose up --scale worker=N`으로 다중 실행. 이미지에는 모델 가중치를 포함하지 않는다.
- **Model Loader (시작 시 1회)**:
  1. 로컬 모델 캐시 볼륨(`model-cache`, 모든 워커 replica가 공유하는 named volume)에 필요한 모델 파일이 있는지 확인
  2. 없거나 버전이 다르면 Supabase Storage `models` 버킷에서 다운로드해 캐시 볼륨에 저장
  3. 캐시된 파일을 메모리에 로드해 상주시킴 (PiDiNet, CLIP 2종. HOG는 학습 불필요해 코드에 내장)
  - 첫 워커가 다운로드를 마치면 이후 replica·재시작은 캐시를 그대로 사용해 재다운로드 없음
  - 여러 replica가 동시에 최초 기동될 때 중복 다운로드 방지: 파일 락(`filelock`)으로 한 replica만 다운로드하고 나머지는 대기 후 캐시 사용
- 처리 루프: pgmq에서 job dequeue → Storage에서 스케치 원본 로드 → 파이프라인 실행:
  1. **스케치 정규화**: 이진화로 스캔 노이즈(줄무늬 등) 제거 + 잉크 영역 기준 크롭. 상품 사진 쪽은 **PiDiNet**(table5_pidinet, ICCV 2021)으로 스케치화해 사용자 손그림과 같은 도메인으로 맞춤
  2. **속성 추출 + 필터링**: MVP는 가로/세로 비율 하나만 하드 필터로 사용(손잡이 유무·서랍 개수 등은 향후 확장). 후보가 15개 미만이면 필터 폭을 단계적으로 완화(자동 widening)해 정답이 필터에 통째로 걸리는 사고를 방지
  3. **임베딩 재랭킹**: 좁혀진 후보 안에서 **CLIP(ViT-B/32) 임베딩 코사인 유사도(가중치 0.7) + HOG 임베딩 코사인 유사도(가중치 0.3)** 앙상블 점수로 최종 순위 산출. pgvector에는 CLIP 512차원 벡터를 저장
- 결과를 `jobs` 테이블에 기록(status=`done`, result에 매칭 상품 id/점수 목록) 후 pgmq ack.
- 파이프라인 단계 중 예외 발생 시 status=`failed` + `error_message` 기록.

### 4. Supabase

- **Auth**: 사용자 인증, JWT 발급/검증
- **Postgres**:
  - `jobs`: id, user_id, sketch_url, status, result(jsonb), error_message, created_at, updated_at
  - `products`: 기존 오늘의집 조명 상품 데이터 + 구조적 속성 컬럼(MVP는 가로/세로 비율만, 손잡이 유무·서랍/문 개수는 향후 확장) + `embedding vector` 컬럼(pgvector, CLIP 512차원)
  - pgmq 관련 큐 테이블(확장이 자동 생성)
- **Storage**:
  - 사용자 스케치 원본 버킷
  - 상품 이미지 버킷 (`data/ohou_lighting_images`를 여기로 마이그레이션 필요)
  - `models` 버킷: PiDiNet(table5_pidinet, 사진→스케치화) + CLIP(ViT-B/32, 임베딩) 가중치 파일. 버전 관리는 파일명에 버전 태그 포함(예: `clip-vitb32-v1.pt`)하고 워커는 기대 버전을 환경변수로 받음

### 5. 로깅

- API/워커 모두 stdout에 구조화 로그(loguru) 출력 → `docker logs`로 확인.
- 실패 job은 `jobs.error_message` 컬럼에도 남겨 디버깅 편의성 확보.
- Prometheus/Grafana 등 풀 모니터링 스택은 범위 밖.

## 상태 확인 방식

클라이언트는 `GET /jobs/{id}`를 폴링(예: 2초 간격)한다. Supabase Realtime을 이용한 push 방식은 현재 스코프에서 제외하되, 추후 폴링을 구독 방식으로 교체할 수 있도록 job 상태 모델은 그대로 유지한다.

## 에러 처리

- API 레벨: Pydantic validation 실패 → 400, JWT 검증 실패 → 401, rate limit 초과 → 429
- 워커 레벨: 파이프라인 각 단계 try/except로 감싸고 실패 시 job status=`failed`+`error_message` 기록. pgmq가 재시도/dead-letter 처리 담당.

## Docker Compose 구성

- 서비스: `api`(FastAPI), `worker`(scale 가능)만 정의.
- Supabase는 managed 서비스이므로 컨테이너로 띄우지 않고, 환경변수(`SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `DATABASE_URL`)로 연결.
- `worker` 서비스에 named volume `model-cache`를 마운트해 replica 간 모델 캐시를 공유한다 (재다운로드 방지).

## 모델 검증 결과 (오프라인 실험)

`analysis/` 스크립트로 오늘의집 조명 상품 135개(원본 200개 중 크롤링 오류로 배지/버튼 이미지가 잘못 들어간 65개 제외) 카탈로그에 대해 자기 자신을 쿼리로 삼아(Canny 엣지로 손그림을 흉내낸 가짜 스케치) 검색 정확도를 측정했다.

| 파이프라인 단계 | 평균 순위 | Top-1 | Top-5 |
|---|---|---|---|
| HOG(고전 CV) baseline | (별도 측정, 참고용) | - | - |
| CLIP 임베딩만 (필터 없음) | 18.2위 | 32.6% | 56.3% |
| + 비율 속성 필터 | 15.0위 | 32.6% | 57.0% |
| **+ CLIP·HOG 앙상블 (최종)** | **3.5위** | **80.0%** | **86.7%** |

- 속성 필터가 정답 자체를 걸러내는 비율: 6/135 (4.4%) — 자동 widening으로 완화했지만 완전히 제거되지는 않음, 알려진 한계

### 실제 손그림 검증 (합성 벤치마크와의 괴리)

위 결과는 전부 Canny 엣지로 만든 **합성 쿼리** 기준이다. 실제 손그림 17장(`data/hand_sketch_targets/`)으로 재평가한 결과는 확연히 다르다:

| 구성 | Top-1 | Top-5 | Top-10 | 필터탈락 |
|---|---|---|---|---|
| 필터+CLIP·HOG 앙상블 (합성 벤치마크 최적값) | 11.8% | 47.1% | 52.9% | 2/17 |
| **필터+CLIP만 (실제 손그림 기준 최종값)** | **17.6%** | **47.1%** | 47.1% | 2/17 |

- **HOG 앙상블은 합성 쿼리엔 도움됐지만 실제 손그림엔 역효과** — 도메인에 따라 최적 구성이 달라짐을 확인, 최종 파이프라인에서는 앙상블을 제거함(`pipeline.py`의 `DEFAULT_USE_ENSEMBLE = False`)
- 개선 시도 중 실패한 것들(참고용 기록): CLIP·HOG 가중치 재조정, Hu moments 형태 매칭 재랭킹 추가, 합성 데이터만으로 CLIP 프로젝션 헤드 파인튜닝 — 전부 개선 없거나 악화
- **필터탈락 2건 원인 진단**: 하나는 상품 원본 이미지가 "동일 제품 비교샷"(램프 2개+아이콘이 한 프레임에 합성된 마케팅 이미지)이라 비율 계산 자체가 무의미해진 데이터 품질 문제, 다른 하나는 `_filter_with_widening`이 후보 수 조건만 보고 조기 종료해 정답을 포함할 만큼 충분히 완화하지 못하는 알고리즘 한계. 둘 다 현재는 미해결로 남겨둠(발표 시 한계로 명시)
- **결론: 합성 벤치마크(Top-1 80%)는 실제 성능의 과대추정치이며, 현재 실측 정확도는 Top-1 17.6%·Top-5 47.1% 수준이다.**
- 1:1 유사도(손그림 vs 실물 사진, 회전·기울임 왜곡 강건성)는 HOG 대비 CLIP이 전 구간에서 우세: 무왜곡 0.91→0.98, 심한 왜곡(45도)에서도 0.38→0.85로 훨씬 덜 깨짐
- 재현 스크립트: `analysis/pipeline.py`(파이프라인 본체), `analysis/eval_pipeline.py`(카탈로그 전수 평가)

## 테스트 전략

- API: pytest + FastAPI `TestClient`로 엔드포인트 단위 테스트
- 파이프라인 단계: 모델 추론을 mock 처리한 유닛 테스트로 오케스트레이션 로직 검증
- 통합 테스트: 로컬 Postgres+pgmq 컨테이너를 띄운 CI 환경에서 job 전체 흐름 검증

## 범위 제외 (Out of scope)

- 모바일 클라이언트
- Redis 기반 큐
- Prometheus/Grafana/Alerting 풀 모니터링 스택
- Supabase Realtime 기반 push 상태 업데이트 (추후 확장 여지만 남김)
