# FurniSketch 아키텍처

전체 설계 근거·실험 과정은 [`docs/superpowers/specs/2026-09-14-inference-architecture-design.md`](docs/superpowers/specs/2026-09-14-inference-architecture-design.md) 참고. 이 문서는 그 요약본(발표/온보딩용).

## 개요

스케치로 실제 가구/조명 상품을 찾는 서비스. 두 플로우 지원:
- **구매자**: 손그림 스케치 업로드 → 유사 상품 검색
- **판매자**: 상품 사진 업로드 → 카탈로그 등록(임베딩 생성) → 판매상태 관리

## 기술 스택

- **API**: FastAPI
- **큐**: pgmq (Postgres 확장, Redis 대체)
- **워커**: Docker Compose scale-out, 다중 인스턴스
- **DB/Auth/Storage**: Supabase (Postgres + pgvector)
- **모니터링**: 로깅만 (Realtime/대시보드 없음)
- **클라이언트**: 웹 앱만

## 전체 흐름

```
Web App ──POST /jobs──▶ FastAPI ──▶ pgmq ──▶ Worker(N개) ──▶ Supabase(DB/Storage)
Web App ──GET /jobs/{id}(polling)──▶ FastAPI ──▶ Supabase
```

모델(PiDiNet/CLIP/DINOv3)은 Supabase Storage에서 컨테이너 시작 시 다운로드(filelock으로 동시 다운로드 방지), 워커 캐시 볼륨에 저장.

## 컴포넌트

### 1. FastAPI API 서버
- `POST /jobs` — `job_type`으로 분기: `sketch_search` | `product_ingest`
- `GET /jobs/{id}` — 상태 폴링
- `GET /products?seller_id=me` — 판매자 본인 상품 목록
- `PATCH /products/{id}` — `active` ↔ `suspended` 전환 (RLS 검증, 잘못된 전환은 409)

### 2. pgmq 큐
job_type 구분자로 하나의 큐/워커 풀을 두 플로우가 공유.

### 3. Inference Worker
- **Model Loader**: PiDiNet + CLIP + DINOv3, filelock으로 동시 다운로드 안전 처리
- **sketch_search 파이프라인**: 스케치 정규화 → (카테고리를 고르면 그 안에서) CLIP(0.3, 스케치화된 카탈로그) + DINOv3(0.7, 원본사진 카탈로그) 앙상블 랭킹. 비율 속성 필터는 2026-10-03부터 기본 꺼짐(`backend/worker/pipeline.py`의 `USE_RATIO_FILTER`)
- **product_ingest 파이프라인**: 비율 계산(현재 검색엔 안 쓰지만 컬럼은 계속 채움) → CLIP+DINOv3 임베딩(DINOv3는 원본사진 그대로 사용) → `products` UPDATE(`status`: processing → active)

### 4. Supabase 스키마

**jobs**
| 컬럼 | 설명 |
|---|---|
| id, job_type | `sketch_search` \| `product_ingest` |
| status | 진행 상태 |
| seller_id | product_ingest일 때만 |
| ... | 입력/결과 payload |

**products**
| 컬럼 | 설명 |
|---|---|
| id, seller_id | RLS로 소유자만 수정 가능 |
| status | `processing` → `active` ↔ `suspended` / `processing` → `failed` |
| embedding_clip | vector(512) |
| embedding_dino | vector(1024) |

### 5. 로깅
구조화 로그만, 별도 모니터링 스택 없음.

### 벡터 DB 세팅 (pgvector)

```sql
CREATE EXTENSION IF NOT EXISTS vector;

ALTER TABLE products
  ADD COLUMN embedding_clip vector(512),
  ADD COLUMN embedding_dino vector(1024);

CREATE INDEX ON products USING ivfflat (embedding_clip vector_cosine_ops);
CREATE INDEX ON products USING ivfflat (embedding_dino vector_cosine_ops);
```

- 유사도 계산은 코사인 거리(`<=>`) 기준.
- `product_ingest` 완료 전(`status=processing`)엔 embedding이 NULL이라 인덱스에서 자연 제외됨 — 별도 partial index 불필요.
- 현재 카탈로그 규모(135~690개)에선 `ivfflat` 기본 `lists` 값으로 충분. 수만 건 이상으로 커지면 `lists` 재튜닝 또는 `hnsw` 전환 검토.

## 판매자 상품 상태 관리

```
processing ──(성공)──▶ active ⇄ suspended   (active↔suspended는 판매자가 토글)
processing ──(실패)──▶ failed               (시스템이 설정, 판매자는 재시도만 가능)
```

## 상태 확인 방식
Realtime 없이 클라이언트 폴링(`GET /jobs/{id}`)만 사용.

## 모델 선택 및 근거 (요약)

| 모델 | 역할 | 근거 논문 |
|---|---|---|
| PiDiNet | 상품 사진 → 스케치 도메인 변환 | Su et al., ICCV 2021, [arXiv:2108.07009](https://arxiv.org/abs/2108.07009) |
| CLIP (ViT-B/32) | 의미 기반 임베딩 | Radford et al., ICML 2021, [arXiv:2103.00020](https://arxiv.org/abs/2103.00020) |
| DINOv3 (ViT-L/16) | 형태/기하 기반 임베딩 (CLIP 보완) | Siméoni et al., Meta AI 2025, [arXiv:2508.10104](https://arxiv.org/abs/2508.10104) |

최종 채택: **CLIP:DINOv3 = 0.3:0.7 앙상블** (비율 속성 필터는 2026-10-03에 기본 꺼짐 -- 스탠드 손그림 224개 분석에서 필터가 Top-10을 4.5%p 깎았음, [`EXPERIMENTS.md`](EXPERIMENTS.md) 19단계). DINOv3 쪽 카탈로그
임베딩은 CLIP과 달리 PiDiNet 스케치화를 거치지 않은 원본사진 그대로 사용(실측상 스케치화하면
오히려 성능이 떨어짐). 처음엔 DINOv2를 썼었는데(2026-09-17까지) DINOv3로 교체 재검증해서
Top-5/10이 대략 2배 개선됨(2026-09-18).

**실측 결과**

| 카탈로그 규모 | 구성 | Top-1 | Top-5 | Top-10 |
|---|---|---|---|---|
| 135개(20개 표본) | CLIP만 | 17.6%* | 47.1%* | 47.1%* |
| 135개(20개 표본) | CLIP+DINOv2 앙상블(이전 기본값) | 25.0% | 60.0% | 65.0% |
| 135개(20개 표본) | **CLIP+DINOv3(원본사진) 앙상블(현재 기본값)** | **55.0%** | **80.0%** | **80.0%** |
| 5736개 정제본(53개 표본) | CLIP+DINOv2 앙상블(이전 기본값) | 5.7% | 9.4% | 9.4% |
| 5736개 정제본(53개 표본) | **CLIP+DINOv3(원본사진) 앙상블(현재 기본값)** | **9.4%** | **22.6%** | **24.5%** |

*CLIP 단독 수치는 DINOv2 시절 손그림 17개 기준(이후 표본이 늘어나면서 재측정 안 함).

상세 실험 과정·실패 시도·FG-SBIR 비교·필터 실패 원인 분석·DINOv2→DINOv3 교체 근거는 spec 문서와 [`HANDOFF.md`](HANDOFF.md) 참고.

## 알려진 한계

- (필터를 끄면서 아래 두 항목은 현재 검색 경로에선 해당 없음, 필터를 다시 켤 때 참고) 속성 필터 조기종료 로직: `widen_policy="last_step_exception"` 적용으로 마지막 widen 단계에서 우연히 조건 충족돼 폴백 못 하는 케이스는 해결(Top-10 64.7%→70.6%). 단, 좁은 tol에서 무관한 후보가 먼저 채워져 조기종료하는 반대 케이스(1964051)는 필터 정책만으론 전체 성능 훼손 없이 못 고침 — 미해결로 남음
- 합성 이미지(마케팅 비교샷) 비율 계산 오류 (미해결, 문서화만)
- CLIP 임베딩이 카탈로그 내에서 압축됨(유사도 0.81~0.95) — 세밀 구분 약함
- `feature/more-data` 690개 카탈로그에 배지 이미지 크롤러 버그 재발 (66/690)

## 범위 제외

- 판매자 상품 승인 절차, 수정/삭제 기능 없음
- 레거시 CSV 업로드는 `seller_id=NULL`인 일회성 스크립트로 유지

## 구현 상태

- [x] 스케치 매칭 파이프라인 (CLIP+PiDiNet+DINOv3 앙상블)
- [x] 실제 손그림 검증
- [x] 프런트 UI 목업 (`ui/`, 정적 HTML/CSS/JS, 백엔드 미연동 — 서버/API가 아직 구현되지 않아 검색은 목업)
- [ ] FastAPI 서버 실제 구현
- [ ] Docker / docker-compose
- [ ] Supabase 실제 셋업
