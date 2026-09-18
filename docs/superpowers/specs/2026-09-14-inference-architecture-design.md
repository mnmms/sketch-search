# FurniSketch 추론 서버 아키텍처 설계

- 날짜: 2026-09-14
- 상태: 승인 대기

## 배경

FurniSketch는 두 종류의 사용자를 다룬다. **구매자**는 손으로 그린 가구 스케치를 입력하면 실제 판매 중인 상품 중 가장 비슷한 것을 찾아주는 3단계 하이브리드 매칭(스케치 정규화 → 속성 추출/필터링 → 임베딩 재랭킹)을 이용하고, **판매자**는 신규 판매 상품 사진을 업로드해 이 검색 카탈로그에 상품을 추가하고 판매중/판매중지 상태를 직접 제어한다. 이 문서는 두 흐름을 총괄하는 백엔드 아키텍처를 정한다.

참고 자료: `FastAPI + Supabase 기반 추론 서버 아키텍처` 다이어그램(비동기 요청 처리, JWT 인증, Redis 큐, 스케일 아웃 가능한 추론 워커, Supabase 통합 백엔드, 모니터링 스택으로 구성된 실전형 구성).

## 목표 / 제약

- 9월 ML/DL 수업 프로젝트. 실제 서비스 수준으로 최대한 실전처럼 구성하되, 수업 프로젝트 범위를 벗어나는 요소는 걷어낸다.
- Docker 기반으로 구성한다.
- 큐는 별도 인프라(Redis) 없이 Supabase로 처리한다.
- 워커는 docker-compose scale로 다중화한다.
- 모니터링은 로깅만 한다 (Prometheus/Grafana 등 풀 스택 제외).
- 클라이언트는 웹 앱만 지원한다 (모바일 제외).
- 모델 가중치는 Docker 이미지에 포함하지 않고, Supabase Storage(S3 호환)에서 컨테이너 시작 시 다운로드한다.
- 판매자 흐름은 상품 등록(사진 업로드 → 카탈로그 반영)과 판매 상태 제어(판매중/판매중지)만 다룬다. 가격·설명 수정, 상품 삭제, 관리자 승인/검수 워크플로는 범위 밖.

## 전체 아키텍처

```
[Web App: 구매자] --스케치 업로드--\
                                     --REST--> [FastAPI API 서버] --enqueue(job_type)--> [pgmq (Supabase Postgres)]
[Web App: 판매자] --상품 사진 업로드--/                |                                        |
                                              [Supabase Auth/DB/Storage] <---- [Worker 1..N (docker-compose scale)]
                                              [Storage: models 버킷] --최초 다운로드--> [Worker 로컬 모델 캐시 볼륨]
```

레퍼런스 다이어그램의 골격(비동기 job 기반 처리, JWT 인증, 워커 스케일아웃, Supabase 통합 백엔드)은 그대로 채택하고, Redis 큐는 Supabase의 pgmq 확장으로 대체한다. 풀 모니터링 스택(Loki/Prometheus/Grafana)은 로깅으로 축소한다. 모델 가중치는 이미지 빌드에 포함하지 않고 Supabase Storage에서 받아 워커 로컬 볼륨에 캐시한다 — 모델 교체 시 이미지 재빌드 없이 버킷만 갱신하면 된다.

구매자의 스케치 검색과 판매자의 상품 등록은 **같은 API 서버, 같은 pgmq 큐, 같은 워커 풀**을 공유한다. `jobs.job_type`으로 두 흐름을 구분해 워커가 분기 처리하며, 인프라를 이중으로 두지 않는다(아래 컴포넌트 1·3 참고).

## 컴포넌트

### 1. FastAPI API 서버

- `POST /jobs`: body의 `job_type`으로 구매자 검색과 판매자 등록을 구분한다.
  - `job_type=sketch_search` (구매자, 기존): 스케치 이미지를 받아
    1. Supabase Storage에 원본 스케치 저장
    2. `jobs` 테이블에 row 생성 (status=`pending`)
    3. pgmq에 job 메시지 enqueue
    4. `job_id` 응답
  - `job_type=product_ingest` (판매자, 신규): 상품 사진 1장만 받는다(이름·가격·카테고리 등 수동 입력 없음 — 비율은 사진에서 자동 계산해 채움).
    1. Supabase Storage 상품 이미지 버킷에 원본 저장
    2. `products` 테이블에 row 생성 (`seller_id`=요청자, status=`processing`, 이미지 URL만 채움)
    3. `jobs` 테이블에 row 생성(`job_type=product_ingest`, `product_id` 참조) 후 pgmq enqueue
    4. `job_id`, `product_id` 응답
- `GET /jobs/{id}`: job 상태(`pending`/`processing`/`done`/`failed`)와 완료 시 결과 반환. `sketch_search`는 매칭 상품 목록, `product_ingest`는 완성된 `product_id`
- `GET /products?seller_id=me`: 판매자 본인이 등록한 상품 목록 조회. `status` 무관하게 전체 노출(판매중지 상품도 본인은 봐야 함)
- `PATCH /products/{id}`: 판매자가 본인 상품의 판매 상태를 `active`(판매중) ↔ `suspended`(판매중지)로 전환. `products.seller_id`가 JWT sub와 일치해야 하며(RLS), 현재 상태가 `processing`/`failed`일 때 상태 변경을 요청하면 409 (허용 전이는 아래 "판매자 상품 등록 및 상태 관리" 절 참고)
- 구매자 대상 매칭 결과·검색은 항상 `products.status = 'active'`인 상품만 대상으로 한다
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
  3. 캐시된 파일을 메모리에 로드해 상주시킴 (PiDiNet, CLIP, DINOv3 3종. HOG는 학습 불필요해 코드에 내장)
  - 첫 워커가 다운로드를 마치면 이후 replica·재시작은 캐시를 그대로 사용해 재다운로드 없음
  - 여러 replica가 동시에 최초 기동될 때 중복 다운로드 방지: 파일 락(`filelock`)으로 한 replica만 다운로드하고 나머지는 대기 후 캐시 사용
- 처리 루프: pgmq에서 job dequeue → `job_type`으로 분기
  - **`sketch_search`** (기존): Storage에서 스케치 원본 로드 → 파이프라인 실행:
    1. **스케치 정규화**: 이진화로 스캔 노이즈(줄무늬 등) 제거 + 잉크 영역 기준 크롭. 상품 사진 쪽은 **PiDiNet**(table5_pidinet, ICCV 2021)으로 스케치화해 사용자 손그림과 같은 도메인으로 맞춤
    2. **속성 추출 + 필터링**: MVP는 가로/세로 비율 하나만 하드 필터로 사용(손잡이 유무·서랍 개수 등은 향후 확장). 후보가 15개 미만이면 필터 폭을 단계적으로 완화(자동 widening)해 정답이 필터에 통째로 걸리는 사고를 방지
    3. **임베딩 재랭킹**: 좁혀진 후보 안에서 **CLIP(ViT-B/32) 임베딩 코사인 유사도(가중치 0.3) + DINOv3(ViT-L/16) 임베딩 코사인 유사도(가중치 0.7)** 앙상블 점수로 최종 순위 산출 — 처음엔 DINOv2로 확정했었는데(Top-5 47.1%→58.8% 개선) 이후 DINOv3로 교체 재검증해서 더 개선됨(135개 카탈로그 20개 표본 기준 Top-5 60.0%→80.0%, 6074개 카탈로그 54개 표본 기준 Top-5 11.1%→22.2%, HANDOFF.md §6-2 참고). **주의**: DINOv3 쪽 카탈로그 임베딩은 CLIP과 달리 PiDiNet 스케치화를 거치지 않은 원본사진 그대로 계산해야 함(실측상 스케치화하면 오히려 성능이 떨어짐) — product_ingest 단계(아래)에서도 마찬가지로 원본사진에 바로 DINOv3를 적용. pgvector에는 CLIP 512차원 + DINOv3 1024차원 벡터를 각각 저장
    4. 결과를 `jobs` 테이블에 기록(status=`done`, result에 매칭 상품 id/점수 목록) 후 pgmq ack
  - **`product_ingest`** (신규, 판매자 상품 등록): Storage에서 상품 사진 로드 → 실물 사진이라 PiDiNet 스케치화는 생략
    1. 사진에서 가로/세로 비율 자동 계산
    2. CLIP·DINOv3 임베딩 계산 (구매자 검색과 동일한 모델을 그대로 재사용 — 별도 모델 로드 없음)
    3. 계산 결과로 해당 `products` row를 UPDATE: 비율, 임베딩 2종 채우고 status=`processing` → `active`
    4. `jobs` 테이블에 기록(status=`done`, result에 `product_id`) 후 pgmq ack
- 파이프라인 단계 중 예외 발생 시 `jobs.status=failed` + `error_message` 기록. `product_ingest`는 해당 `products.status`도 `failed`로 남겨 판매자가 GET /products에서 실패를 확인 가능.

### 4. Supabase

- **Auth**: 사용자 인증, JWT 발급/검증
- **Postgres**:
  - `jobs`: id, user_id, `job_type`(`sketch_search`|`product_ingest`), sketch_url(sketch_search 전용, nullable), product_id(product_ingest 전용, nullable), status, result(jsonb), error_message, created_at, updated_at
  - `products`: 기존 오늘의집 조명 상품 데이터 + 구조적 속성 컬럼(MVP는 가로/세로 비율만, 손잡이 유무·서랍/문 개수는 향후 확장) + `embedding vector` 컬럼 2개(pgvector, CLIP 512차원 + DINOv3 1024차원) + `seller_id`(FK auth.users, nullable — 기존 시딩 카탈로그는 NULL) + `status`(`processing`|`active`|`suspended`|`failed`, 기본값 `processing`)
  - RLS: `products` UPDATE는 `seller_id = auth.uid()`인 row만 허용하고, 애플리케이션 레벨에서 `status` 필드가 `active`↔`suspended` 전이인 경우만 통과시킴(다른 컬럼 수정이나 `processing`/`failed`발 전이는 차단)
  - pgmq 관련 큐 테이블(확장이 자동 생성)
  - **pgvector 세팅**: `CREATE EXTENSION IF NOT EXISTS vector;` 활성화 후 `embedding_clip vector(512)`, `embedding_dino vector(1024)` 컬럼 추가. 검색은 코사인 거리(`<=>`) 기준이므로 각 컬럼에 `ivfflat (... vector_cosine_ops)` 인덱스 생성(카탈로그 135~690개 규모라 `lists` 파라미터는 기본값 근처로 충분, 수만 건 이상으로 커지면 재튜닝). product_ingest가 embedding을 채우기 전(`status=processing`)에는 인덱스 대상에서 자연히 제외되므로 별도 partial index 불필요.
- **Storage**:
  - 사용자 스케치 원본 버킷
  - 상품 이미지 버킷 (`data/ohou_lighting_images`를 여기로 마이그레이션 필요)
  - `models` 버킷: PiDiNet(table5_pidinet, 사진→스케치화) + CLIP(ViT-B/32) + DINOv3(ViT-L/16) 임베딩 가중치 파일. 버전 관리는 파일명에 버전 태그 포함(예: `clip-vitb32-v1.pt`)하고 워커는 기대 버전을 환경변수로 받음

### 5. 로깅

- API/워커 모두 stdout에 구조화 로그(loguru) 출력 → `docker logs`로 확인.
- 실패 job은 `jobs.error_message` 컬럼에도 남겨 디버깅 편의성 확보.
- Prometheus/Grafana 등 풀 모니터링 스택은 범위 밖.

## 상태 확인 방식

클라이언트는 `GET /jobs/{id}`를 폴링(예: 2초 간격)한다. Supabase Realtime을 이용한 push 방식은 현재 스코프에서 제외하되, 추후 폴링을 구독 방식으로 교체할 수 있도록 job 상태 모델은 그대로 유지한다.

## 판매자 상품 등록 및 상태 관리

`products.status`는 두 가지 서로 다른 주체가 건드리는 값이다 — 시스템(임베딩 처리 파이프라인)과 판매자(판매 온오프). 둘을 뒤섞지 않도록 전이를 명확히 제한한다.

```
processing --(워커 처리 성공)--> active <--(판매자 PATCH)--> suspended
processing --(워커 처리 실패)--> failed
```

- `processing`→`active`/`failed`: 워커만 전이시킴(판매자 요청으로는 불가)
- `active`↔`suspended`: 판매자만 전이시킴(본인 상품, JWT 소유권 확인)
- `failed`에서는 재시도 없이 그대로 남는다 — 재처리(재업로드)는 범위 밖, 판매자는 실패를 확인만 할 수 있음
- 구매자 검색은 `active` 상태만 대상으로 하므로, `suspended`/`processing`/`failed` 상품은 검색 결과에 노출되지 않음

## 에러 처리

- API 레벨: Pydantic validation 실패 → 400, JWT 검증 실패 → 401, rate limit 초과 → 429
- `PATCH /products/{id}`: 소유자(`seller_id`)가 아닌 요청 → 403, 허용되지 않는 상태 전이(예: `processing`/`failed`에서 전이 시도, `active`/`suspended` 이외 값 요청) → 409
- 워커 레벨: 파이프라인 각 단계 try/except로 감싸고 실패 시 job status=`failed`+`error_message` 기록(product_ingest는 `products.status`도 `failed`로 동기화). pgmq가 재시도/dead-letter 처리 담당.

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
| 필터+CLIP만 | 17.6% | 47.1% | 47.1% | 2/17 |
| 필터+CLIP·DINOv2 앙상블 (widen policy 수정 전) | 29.4% | 58.8% | 64.7% | 2/17 |
| **필터(widen policy=last_step_exception)+CLIP·DINOv2 앙상블 (최종 기본값)** | **29.4%** | **58.8%** | **70.6%** | 1/17 |

- **HOG 앙상블은 합성 쿼리엔 도움됐지만 실제 손그림엔 역효과** — 도메인에 따라 최적 구성이 달라짐을 확인, `pipeline.py`에서 CLIP+HOG 앙상블은 기본 꺼둠(`DEFAULT_USE_ENSEMBLE = False`)
- 개선 시도 중 실패한 것들(참고용 기록): CLIP·HOG 가중치 재조정, Hu moments 형태 매칭 재랭킹 추가, 합성 데이터만으로 CLIP 프로젝션 헤드 파인튜닝, real 데이터 섞은 leave-one-out 파인튜닝, 더 큰 CLIP 백본(ViT-L/14) — 전부 개선 없거나 악화
- **개선에 성공한 유일한 시도: CLIP+DINOv2 앙상블.** 아래 "임베딩 모델 비교" 실험에서 CLIP(대조학습)과 DINOv2(자기지도학습)가 서로 다른 케이스에서 틀리는 상호보완적 패턴을 보인다는 걸 확인 → 가중합(CLIP 0.7 : DINOv2 0.3)하니 Top-5 47.1%→58.8%, Top-10 47.1%→64.7%로 개선. `pipeline.py`의 최종 기본값(`DEFAULT_USE_DINO_ENSEMBLE = True`)으로 채택
- **필터탈락 2건 원인 진단**: 하나(153988)는 상품 원본 이미지가 "동일 제품 비교샷"(램프 2개+아이콘이 한 프레임에 합성된 마케팅 이미지)이라 비율 계산 자체가 무의미해진 데이터 품질 문제, 다른 하나(1964051)는 `_filter_with_widening`이 후보 수 조건만 보고 조기 종료해 정답을 포함할 만큼 충분히 완화하지 못하는 알고리즘 한계.
- **필터 알고리즘 한계 재검증 및 부분 수정** (`diagnose_filter2.py`, `eval_widen_policy.py`, `eval_soft_ratio.py`):
  - 진단 결과 153988은 가장 넓은 widen 단계(tol=1.0)에서 우연히 후보수 조건(15개 이상)을 만족해버려 진짜 "필터 없음" 폴백으로 못 넘어가는 것이 원인으로 확인됨(그 tol에서도 정답은 창 밖). 1964051은 정반대로 가장 좁은 tol(0.2)에서 무관한 후보 17개가 먼저 채워져 조기 종료 — 정답을 포함하려면 tol=1.0(후보 132/135, 사실상 무필터)까지 가야 함
  - **`widen_policy="last_step_exception"` 채택(트레이드오프 없는 순수 개선)**: 마지막 widen 단계는 멈춤 조건으로 인정하지 않고 부족하면 진짜 무필터로 폴백하도록 수정. 153988 구제(탈락→순위 10), 나머지 16개는 변화 없음 → Top-10 64.7%→**70.6%**로 개선, `pipeline.py` 기본값(`DEFAULT_WIDEN_POLICY`)으로 채택
  - **1964051은 여전히 미해결**: `widen_policy="widest"`(조건을 만족하는 가장 넓은 tol 선택)로는 구제되지만(순위 1위) 필터가 사실상 무력화돼 전체 Top-5 58.8%→47.1%, Top-10 70.6%→52.9%로 악화 — 채택 안 함. 비율을 하드 필터 대신 점수 감점으로 바꾸는 `use_soft_ratio=True`도 동일한 트레이드오프(탈락 0건이지만 전체 Top-5/10 하락)로 채택 안 함. 근본 원인이 "그 손그림 자체의 비율이 실제 상품 사진과 크게 다르게 그려짐"이라 필터 정책만으로는 전체 성능을 해치지 않고 구제할 방법을 못 찾음 — 현재도 한계로 남김
- **결론: 합성 벤치마크(Top-1 80%)는 실제 성능의 과대추정치다. CLIP 단독 실측(Top-1 17.6%)에서 출발해, CLIP+DINOv2 앙상블과 widen policy 수정으로 Top-1 29.4%·Top-5 58.8%·Top-10 70.6%까지 개선한 것이 현재 최종 성능이다.**
- 1:1 유사도(손그림 vs 실물 사진, 회전·기울임 왜곡 강건성)는 HOG 대비 CLIP이 전 구간에서 우세: 무왜곡 0.91→0.98, 심한 왜곡(45도)에서도 0.38→0.85로 훨씬 덜 깨짐
- 재현 스크립트: `analysis/pipeline.py`(파이프라인 본체), `analysis/eval_pipeline.py`(카탈로그 전수 평가)

### 임베딩 모델 비교 (CLIP vs DINOv2 vs FG-SBIR 계열)

동일한 전처리(PiDiNet 스케치화 + 손그림 정제/크롭)와 동일한 속성 필터 조건에서, 서로 다른 사전학습 방식이 실제 손그림 검색에 어떤 차이를 만드는지 비교했다.

| 모델 | 연구 질문 | Top-1 | Top-5 | Top-10 | 평균 순위 | 필터탈락 |
|---|---|---|---|---|---|---|
| **CLIP** (ViT-B/32) | 이미지-텍스트 대조학습 모델이 스케치-사진 공통 특징을 얼마나 잘 표현하는가 | 17.6% | **47.1%** | 47.1% | 20.1 | 2/17 |
| **DINOv2** (ViT-B/14) | 자기지도학습 기반 시각 특징이 형태·구조 검색에 더 적합한가 | **35.3%** | 41.2% | 47.1% | 20.9 | 2/17 |
| **FG-SBIR 계열**(간이 구현: 합성+실제 손그림 혼합 대조학습 프로젝션 헤드, leave-one-out 검증) | 인스턴스 수준 매칭을 직접 학습하면 일반 임베딩보다 유리한가 | 17.6% | 35.3% | **58.8%** | 26.3 | 2/17 |

- **DINOv2가 Top-1에서 CLIP의 2배** — 자기지도학습 특징이 "정확히 맞히는" 데는 더 강함. CLIP은 의미적으로 비슷한 여러 후보를 고르게 높이 평가하는 경향이라 Top-1 정밀도는 상대적으로 낮음
- **FG-SBIR 계열(파인튜닝)은 Top-10에서 유일하게 CLIP·DINOv2를 앞섬**(58.8%)이지만 Top-5는 오히려 더 나쁨 — "가끔 정확히 맞히기보다 아예 크게 틀리지는 않는" 경향. 명확한 승자는 아니고 트레이드오프
- 세 모델이 서로 다른 실패/성공 패턴을 보인다는 것 자체가, 단일 임베딩 모델보다 **상황별 전략(용도에 따라 모델 선택 또는 앙상블)**이 필요할 수 있음을 시사
- **FG-SBIR 계열 표기에 대한 주의**: 특정 논문의 아키텍처를 재현한 것이 아니라, 스케치-사진 인스턴스 수준 대응관계를 직접 학습한다는 점에서 개념적으로 같은 계열인 간이 구현(대조학습 프로젝션 헤드)이다. 실제 FG-SBIR 논문들은 카테고리 전용 대규모 페어 데이터셋을 전제하며, 우리 데이터(실제 손그림 17개)로는 정식 재현이 불가능하다
- 재현 스크립트: `analysis/eval_real_sketches.py`(정답 있는 실제 손그림 평가 공통 유틸), `analysis/eval_dinov2.py`, `analysis/finetune_with_real.py`, `analysis/eval_clip_dinov2_ensemble.py`(최종 앙상블 가중치 스윕)

### SigLIP2 비교 (`analysis/eval_siglip2.py`, 135개 카탈로그, 실제 손그림 17개)

| 구성 | Top-1 | Top-5 | Top-10 | 필터탈락 |
|---|---|---|---|---|
| SigLIP2 (base-patch16-224) 단독 | **41.2%** | 52.9% | 70.6% | 1/17 |
| SigLIP2 0.7 : DINOv2 0.3 앙상블 | 29.4% | 58.8% | 70.6% | 1/17 |
| (참고) CLIP 0.7 : DINOv2 0.3 앙상블(현재 기본값) | 29.4% | 58.8% | 70.6% | 1/17 |

- SigLIP2 단독 Top-1(41.2%)이 CLIP 단독(17.6%)보다 훨씬 높음 — sigmoid loss 기반 대조학습이 이 도메인에서 CLIP보다 "정확히 맞히는" 데 더 강함
- 하지만 DINOv2와 앙상블하면 기존 CLIP+DINOv2 앙상블과 수치가 완전히 동일(29.4/58.8/70.6) — DINOv2가 이미 형태 축을 보완하고 있어서 SigLIP2로 교체해도 앙상블 전체 성능엔 이득 없음
- **결론: 교체 근거 부족, 현재 CLIP+DINOv2 앙상블 유지.** 표본 17개로는 차이가 드러나지 않을 수 있어 완전히 배제하진 않되, 재시도 우선순위 낮음

### 6074개 전체 카탈로그 재검증 (`analysis/eval_6074_partial.py`)

135개 카탈로그로 튜닝한 파이프라인이 팀원 데이터까지 합친 실제 서비스급 카탈로그(6074개)에서도 성능을 유지하는지 검증. `use_raw_blend=False`로 호출(원본사진 20% 혼합 캐시가 135 규모라 6074 인덱스와 크기가 안 맞아 그대로 두면 `IndexError` 발생 — 아직 6074 규모로 재구축 안 함, 알려진 제약).

| 손그림 표본 | Top-1 | Top-5 | Top-10 | 필터탈락 |
|---|---|---|---|---|
| 기존 18개만 (135개 카탈로그 튜닝 시점 표본) | 16.7% | 22.2% | 22.2% | 6/18 |
| **손그림 36장 추가한 54개 전체(2026-09-18)** | **7.4%** | **11.1%** | **11.1%** | 16/54 |

- 기존 18개 부분집합 수치는 135→6074 확장 직후 처음 측정했던 값(16.7/22.2/22.2)과 정확히 일치 — `use_raw_blend=False` 조건이 그때와 같은 설정이었음이 재확인됨
- 신규 36장은 Top-5 히트 2건(5.6%)뿐이고 필터탈락 비율도 더 높음(10/36 vs 6/18) — 후보군이 6074개로 커질수록 성능이 하락한다는 기존 결론이 표본을 늘려도 재확인됨. 신규 표본이 특별히 더 어렵게 그려졌다기보다, 카탈로그 규모 자체가 근본 원인이라는 가설을 뒷받침
- 신규 손그림은 `data/hand_sketch_targets/sketch_{product_id}.jpg`로 저장, product_id는 사용자가 그린 시트 사진 3장에서 크롭해 `data/ohou_lighting_products_final.csv`와 대조 확인(손글씨 오독 4건 교정: 36370→36330, 36372→36332, 36371→36331, 76335→36335)
- **위 표는 DINOv2 시절 기록. DINOv3로 교체한 뒤 재측정한 수치는 바로 아래 참고.**

### DINOv2 → DINOv3(원본사진) 교체 (2026-09-18, 현재 프로덕션 기본값)

팀원이 별도로 DINOv3/S3BIR-DINOv2/ZSE-SBIR 3개 모델을 무필터+21개 gallery 조건으로 비교했을 때
(HANDOFF.md §8) DINOv3가 가장 좋았다는 결과가 나와서, 이 프로젝트의 실제 프로덕션 조건(PiDiNet
스케치화+속성필터+CLIP 앙상블)에 DINOv3를 직접 넣어 재검증했다.

**핵심 발견**: DINOv3는 CLIP/DINOv2와 반대로 카탈로그를 PiDiNet으로 스케치화하지 않고 **원본사진
그대로** 넣을 때 압도적으로 더 잘 맞았다(135개 카탈로그 기준 DINOv3 단독 성능이 스케치화 시
Top-5 45%, 원본사진이면 70~80%). 그래서 CLIP은 기존처럼 스케치화된 카탈로그를 쓰고, DINOv3만
원본사진 인덱스를 써서 앙상블(0.3:0.7)한다.

| 카탈로그 규모 | 구성 | Top-1 | Top-5 | Top-10 |
|---|---|---|---|---|
| 135개(20개 표본, 유효 19) | CLIP+DINOv2(기존, w=0.3) | 25.0% | 60.0% | 65.0% |
| 135개(20개 표본, 유효 19) | **CLIP+DINOv3(원본사진, w=0.7)** | **55.0%** | **80.0%** | **80.0%** |
| 6074개 원본(54개 표본, 유효 38) | CLIP+DINOv2(기존, w=0.3) | 7.4% | 11.1% | 11.1% |
| 6074개 원본(54개 표본, 유효 38) | **CLIP+DINOv3(원본사진, w=0.7)** | **9.3%** | **22.2%** | **24.1%** |
| 5736개 정제본(53개 표본, 유효 37) | CLIP+DINOv2(기존, w=0.3) | 5.7% | 9.4% | 9.4% |
| 5736개 정제본(53개 표본, 유효 37) | **CLIP+DINOv3(원본사진, w=0.7)** | **9.4%** | **22.6%** | **24.5%** |

두 카탈로그 규모 모두에서 일관되게 개선됨(우연이 아니라는 근거). 원인 추정: CLIP은 대조학습이라
사진-스케치가 다른 도메인이라는 걸 명시적으로 안 알려주면 못 맞춰서 PiDiNet으로 도메인을 맞춰줘야
하는데, DINOv3는 방대한 자기지도학습(1.7B 이미지)으로 이미 도메인 불변적 특징을 학습해서 오히려
원본사진의 디테일(색감/질감/형태)이 남아있는 게 도움이 됨 -- PiDiNet 스케치화가 오히려 정보를
깎아내는 손해로 작용.

`pipeline.py`의 `search()` 기본값을 `dino_backbone="dinov3"`로 변경(가중치도 backbone별 자동
선택: dinov2=0.3, dinov3=0.7). DINOv2는 `dino_backbone="dinov2"`로 넘기면 하위호환으로 그대로
쓸 수 있음. 재현: `analysis/eval_dinov3.py`(135 규모), `analysis/build_index_6074_dinov3.py` +
`analysis/eval_6074_partial.py`(정제본 5736개 기준, 스크립트도 이 기본값으로 갱신됨).

**정제본 검증(2026-09-18)**: review_app.py로 6074개 전체를 검수해서 배지/중복 이미지 338장
제외한 5736개 정제본으로도 재측정 — 원본 6074개와 수치 거의 동일(±0.5%p, 위 표 참고). 정확도가
낮은 원인이 이미지 품질이 아니라 카탈로그 규모 자체임을 재확인. 헤드라인 수치는 이후 정제본
기준으로 통일.

## 테스트 전략

- API: pytest + FastAPI `TestClient`로 엔드포인트 단위 테스트
- 파이프라인 단계: 모델 추론을 mock 처리한 유닛 테스트로 오케스트레이션 로직 검증
- 통합 테스트: 로컬 Postgres+pgmq 컨테이너를 띄운 CI 환경에서 job 전체 흐름 검증

## 범위 제외 (Out of scope)

- 모바일 클라이언트
- Redis 기반 큐
- Prometheus/Grafana/Alerting 풀 모니터링 스택
- Supabase Realtime 기반 push 상태 업데이트 (추후 확장 여지만 남김)
- 판매자 상품 승인/검수 워크플로 (업로드 즉시 게시되는 구조로 시작, 관리자 검토 단계 없음)
- 상품 정보 수정(사진 재업로드, 가격·설명 변경) 및 삭제 — 판매중/판매중지 상태 토글만 지원
- 기존 오늘의집 카탈로그(CSV) 대량 임포트는 판매자 업로드 API와 별개로 1회성 스크립트로 유지 (`seller_id=NULL`로 시딩)
