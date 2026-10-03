# FurniSketch 백엔드

`docs/superpowers/specs/2026-09-14-inference-architecture-design.md` 설계를 그대로 구현.
FastAPI(API 서버) + pgmq(큐) + 추론 워커(스케일 아웃 가능) + Supabase(Auth/DB/Storage).

## 구조

```
backend/
  api/            FastAPI 서버 -- 업로드 받아서 job 생성 + pgmq enqueue만 함(무거운 연산 없음)
  worker/         추론 워커 -- pgmq에서 job dequeue, PiDiNet+CLIP+DINOv3로 실제 임베딩/검색 수행
  shared/         API/워커 공용(설정, pgmq 래퍼)
  supabase/migrations/0001_init.sql   DB 스키마(jobs/products, pgvector, RLS, pgmq 큐 생성)
  Dockerfile.api / Dockerfile.worker / docker-compose.yml
```

## 처음 세팅하는 법

1. **Supabase 프로젝트 생성**(supabase.com), `.env.example`을 `.env`로 복사해서 값 채우기
   - `DATABASE_URL`은 **Session pooler** 연결 문자열 권장(`...pooler.supabase.com:5432`) -- Direct
     연결(`db.xxx.supabase.co`)은 IPv6 전용이라 Docker/일반 네트워크에서 안 붙을 수 있음
   - `HF_TOKEN`: DINOv3가 HuggingFace 게이트 모델이라 Docker 워커에 필요(`facebook/dinov3` 접근
     승인된 계정의 토큰). 로컬에서 `hf auth login` 해뒀으면 `~/.cache/huggingface/token`에 있음
2. **DB 스키마 적용**: Supabase 대시보드 SQL Editor에 `supabase/migrations/0001_init.sql` 내용 붙여넣고 실행
   (pgmq 확장이 프로젝트에 없다고 나오면 Database > Extensions에서 `pgmq` 먼저 활성화)
3. **Storage 버킷 3개 생성**: `sketch-uploads`, `product-images`, `models` (Storage 메뉴에서 생성, private로)
4. **기존 카탈로그 시딩**(선택): `python -m scripts.seed_products` (backend/에서 실행) --
   `data/ohou_lighting_products_final_clean.csv`(5,736개) + `data/ohou_lighting_images/`를
   `products` 테이블/`product-images` 버킷으로 옮기면서 CLIP·DINOv3 임베딩도 같이 계산해서 채움
   (`seller_id=NULL`, `status=active`). PiDiNet+CLIP+DINOv3 로드하는 무거운 스크립트라 5,736개
   기준 CPU면 몇 시간 걸릴 수 있음(GPU 권장, HANDOFF.md §5). 중간에 중단돼도 재실행하면
   이미 넣은 상품(`source_id` 기준)은 건너뜀
5. `docker compose up --build` (backend/ 디렉터리에서)

## 로컬에서 API만 개발할 때

```bash
cd backend
pip install -r requirements-api.txt
uvicorn api.main:app --reload
```

워커는 torch/transformers 등 무거운 의존성이 필요해서 로컬 실행 전엔
`pip install -r requirements-worker.txt` + torch 별도 설치가 필요함(HANDOFF.md §5 참고).

## 워커 스케일 아웃

```bash
docker compose up --scale worker=4
```

같은 이미지를 4개 실행, 전부 같은 pgmq 큐에서 폴링. 모델 캐시(`model-cache` named volume)는
replica끼리 공유되고, 첫 워커가 다운로드하면 나머지는 filelock 대기 후 캐시 재사용
(`worker/model_loader.py`).

## 아직 안 한 것 / 알려진 한계

- **검색 정확도가 analysis/ 파이프라인보다 크게 낮음(원인 미확인)** -- 아래 E2E 결과 참고.
  카탈로그 220개인데 Top-5 23.9%(analysis/는 135개 기준 Top-5 80%). 규모 탓이 아니라 이식
  차이로 의심됨: 원본사진 20% 혼합(raw_blend) 없음, 비율 계산 입력 불일치(시딩=PiDiNet 스케치,
  쿼리=Otsu 정규화 스케치), widen 정책 SQL 이식 차이 등. **2026-10-03에 비율 필터를 기본 꺼서
  (`worker/pipeline.py`의 `USE_RATIO_FILTER = False`) 뒤의 두 원인은 검색 경로에서 빠짐** -- 필터 없이
  E2E 수치를 다시 재야 함
- job id가 UUID 형식이 아니면 `GET /jobs/{id}`가 404 대신 500, Authorization 헤더 누락 시 401 대신 422
- 컨테이너 -> Supabase Storage TLS 핸드셰이크 타임아웃이 간헐적으로 발생(E2E 중 2회). storage3
  0.8.2가 이걸 `UnboundLocalError`로 가려서 API가 500 반환 -- 업로드 재시도 미구현
- **아래 두 항목은 버그가 아니라 모델 확정 전이라 일부러 미룬 것** -- `analysis/`에서 앙상블 구성
  (raw_blend 여부, PiDiNet 스케치화 적용 여부 등)이 아직도 실험 중이라, backend는 스펙 §3 시점
  스냅샷을 그대로 이식만 해둔 상태. 모델 쪽 결론 나기 전에 여기 먼저 고치면 재작업만 늘어남 --
  `analysis/eval_*.py` 쪽에서 최종 구성 확정된 뒤에 반영할 것
  - **product_ingest에서 CLIP도 PiDiNet 스케치화 없이 원본사진 그대로 임베딩함**(스펙 §3 그대로 따름) --
    이게 sketch_search 쪽 카탈로그 임베딩(PiDiNet 스케치화 적용)과 일관되는지는 실측 검증 안 됨,
    검증 후 필요하면 `worker/pipeline.py`의 `process_product_ingest`에 PiDiNet 단계 추가
  - **PiDiNet 모델은 로드만 하고 실제로는 어디서도 호출 안 함** -- 스펙 §3 Model Loader가
    PiDiNet/CLIP/DINOv3 3종을 로드하라고 명시해서 그대로 따랐지만, 정작 처리 루프(sketch_search
    쿼리 정규화는 Otsu, product_ingest는 스케치화 생략)에서 PiDiNet을 호출하는 지점이 없음 --
    오프라인 실험(`analysis/`)에서 카탈로그 인덱스를 미리 만들 때만 쓰던 게 남아있는 것으로 보임.
    안 쓸 거면 Model Loader에서 빼서 워커 시작 시간을 줄이는 게 맞음(모델 확정 후 재확인)
- **CLIP 쿼리 어댑터(ProjectionHead)가 카테고리 구분 없이 모든 손그림 검색에 적용됨** --
  `worker/model_loader.py`가 `analysis/checkpoints/projection_head_stand.pt`(장/단스탠드
  손그림 233개 + 합성데이터로 학습, `analysis/train_adapter_stand.py`)를 로드해서 CLIP 쿼리
  임베딩에만 씀(카탈로그 임베딩은 원본 그대로 -- 비대칭 설계). 장/단스탠드 카탈로그로만 학습됐고
  다른 카테고리(펜던트/벽등 등) 쿼리에서는 효과 검증 안 됨 -- 지금은 요청에 카테고리 정보가 없어서
  분기를 못 걸어놓은 상태. 체크포인트 없으면 자동으로 원본 CLIP으로 폴백함(`_load_clip_adapter`가
  None 반환). val 46개 기준 검증 수치는 `EXPERIMENTS.md`(평균순위 687->395, Top-5/10 6.5%->8.7%,
  Top-1은 오히려 소폭 하락) -- 표본이 작아 신뢰구간이 넓음, 카테고리 필터링 가능해지면 스탠드
  쿼리에만 적용하도록 좁히는 게 맞음
- pgvector `ivfflat` 인덱스는 현재 **검색 쿼리에서 안 쓰임** -- `search()`가 CLIP/DINOv3 가중합
  점수로 정렬해서 단일 `<=>` 정렬이 아니므로 순차 스캔. 게다가 빈 테이블에서 생성돼 centroid도
  무의미(`lists=100`은 임의값). 규모 커지면 쿼리 구조부터 재검토 필요
- Rate limiting은 IP 기준(slowapi 기본값)이라 프록시/로드밸런서 뒤에 두면 `X-Forwarded-For`
  처리 추가 필요

## 실제 Supabase E2E 테스트 결과 (2026-09-27)

실제 Supabase 프로젝트(Auth/DB/Storage/pgmq)에 마이그레이션 적용 후, 카탈로그 220개(손그림 정답 70개 +
랜덤 150개, `seed_products.py`로 시딩)로 검증. 로컬(GPU 워커)과 Docker(`docker compose`, API 1 + CPU 워커 2)
둘 다 통과.

| 항목 | 결과 |
|---|---|
| sketch_search (손그림 71장) | 전부 done, 실패 0. GPU 139초 / Docker CPU 워커 2개 228초 |
| 정확도 | Top-1 14.1% · Top-5 23.9% · Top-10 26.8% (GPU/CPU 동일) |
| 워커 스케일 아웃 | 워커 2개가 같은 큐에서 51/50건으로 분산 처리, 모델 캐시는 filelock으로 공유 |
| product_ingest | 업로드 -> 임베딩 -> `active` 전환, `GET /products?seller_id=me` 조회 |
| 판매상태 PATCH | active<->suspended 200, 같은 상태 409, 남의 상품 403 |
| 인증/검증 | ES256 토큰 통과, 변조 토큰 401, 잘못된 타입/형식 400, rate limit 429 |

이 테스트에서 나온 버그(pgvector 파라미터, ES256 JWT, Decimal 직렬화, pgmq 오버로드, 소유자 비교,
워커 의존성 누락)는 커밋 `cce568c`에서 수정함.

**Windows 로컬 주의**: `localhost:<포트>`가 WSL relay(`[::1]`)로 가서 연결이 끊길 수 있음 --
`127.0.0.1:<포트>`로 접속. 또 compose가 8000 포트를 쓰므로 다른 앱이 8000을 쓰고 있으면
override 파일로 포트를 바꿔서 띄울 것.
