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

- **실제 Supabase 프로젝트로 end-to-end 테스트 안 해봄** -- 스펙 문서와 `analysis/pipeline.py`의
  검증된 로직을 그대로 이식했지만, 실제 Supabase 인스턴스가 없어서 pgmq/RLS/Storage 연동을
  라이브로 확인은 못 함. 처음 붙일 때 pgmq 함수 시그니처(`pgmq.send`/`pgmq.read`/`pgmq.delete`)나
  버킷 이름 등에서 사소한 조정이 필요할 수 있음
- **기존 5,736개 카탈로그(정제본) 마이그레이션 스크립트 없음** -- CSV+로컬 이미지를
  Supabase Storage+products 테이블로 옮기는 1회성 스크립트를 별도로 짜야 함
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
- pgvector `ivfflat` 인덱스의 `lists=100`은 5,736개 규모 기준 임의값 -- 실제 데이터 넣고
  쿼리 플랜 확인 후 튜닝 권장
- Rate limiting은 IP 기준(slowapi 기본값)이라 프록시/로드밸런서 뒤에 두면 `X-Forwarded-For`
  처리 추가 필요
