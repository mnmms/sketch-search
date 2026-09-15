# FurniSketch 작업 인계 문서

마지막 업데이트: 2026-09-15 · 브랜치: `feature/clip-sketch-pipeline`

발표일: **2026-09-22(화) 오후 2시** — 남은 시간 감안해서 우선순위 판단할 것.

## 1. 지금 상태 한 줄 요약

스케치→상품 검색 파이프라인(PiDiNet+CLIP+DINOv2 앙상블)을 만들고, 실제 손그림 17개로
정확도를 실측했다. 합성 벤치마크(Top-1 80%)는 과대추정이었고, 실제 정확도는
**Top-1 29.4% · Top-5 58.8% · Top-10 64.7%** (CLIP+DINOv2 앙상블 적용 후).
Docker/FastAPI 실제 구현과 발표 슬라이드는 아직 안 함.

## 2. 브랜치/문서 구조

- **`main`**: README + 스펙 문서(`docs/superpowers/specs/2026-09-14-inference-architecture-design.md`)만 반영됨. 실험 코드는 없음.
- **`feature/clip-sketch-pipeline`** (지금 작업 브랜치): 파이프라인 코드 + 데이터 정제 + 모델 실험 전부.
- **`feature/more-data`** (다른 세션에서 작업, PR #1로 main에 이미 머지됨): 조명 690개로 확장한 `data/ohou_lighting_products_final.csv`. **주의**: 이미지 파일은 아직 200장만 있고, 배지/버튼 이미지 크롤링 버그(66/690, 9.6%)가 재발한 상태 — 아직 정제 안 됨. `feature/clip-sketch-pipeline`과 아직 병합 안 됨.
- **스펙 문서가 유일한 정식 설계/결과 기록**. 여기부터 읽으면 전체 맥락 파악됨.

## 3. 핵심 파일 맵 (`analysis/`)

| 파일 | 역할 |
|---|---|
| `pipeline.py` | 최종 파이프라인 본체. `search()`가 메인 진입점. 기본값: 속성필터(비율, 자동완화) + CLIP+DINOv2 앙상블(0.7:0.3) |
| `eval_real_sketches.py` | `data/hand_sketch_targets/sketch_*.{jpg,png}` 정답 있는 손그림으로 전수 평가. `find_sketches()`는 다른 스크립트들도 공유해서 씀 |
| `eval_dinov2.py` | DINOv2 단독 성능 측정 + 카탈로그 임베딩 캐시 생성 (`eda_out/dinov2_features.npy`) |
| `eval_clip_dinov2_ensemble.py` | CLIP:DINOv2 가중치 스윕 — 최종 0.7:0.3 결정 근거 |
| `finetune_projection.py` / `finetune_with_real.py` | CLIP 프로젝션 헤드 파인튜닝 시도 (실패 기록, leave-one-out 검증) |
| `pidinet/` | PiDiNet(table5_pidinet) 모델 코드 + 체크포인트 원본 그대로 vendored |
| `pidinet_sketch.py` | PiDiNet으로 상품 사진 → 스케치 변환 |
| `clip_similarity_search.py`, `similarity_search.py` | CLIP/HOG 단독 버전 (초기 baseline, 지금은 `pipeline.py`가 이걸 감쌈) |
| `eda.py` | EDA(카테고리 분포, PCA, 엣지밀도) — `data/ohou_lighting_products_clean.csv` 기준 |
| `scrape_ohou_category.py` | 오늘의집 카테고리 페이지 Selenium 크롤러 프로토타입 (Akamai 우회 성공, `img.thumbnail-image` 셀렉터 씀). 미완성 — 스크롤 타이밍 이슈로 일부 이미지 lazy-load 놓침 |

## 4. 데이터 상태

- `data/ohou_lighting_products.csv`: 원본 200개 (배지 이미지 버그 65개 포함, 그대로 둠 — 원본 기록용)
- `data/ohou_lighting_products_clean.csv`: **실제로 쓰는 파일.** 65개 제외한 135개
- `data/hand_sketch_targets/`: 실제 손그림 검증용. 상품 사진 20장 + `sketch_{product_id}.{jpg,png}` 17장 (README.md에 전체 20개 목록 있음). **3개 미완성: `2588932`, `3891708`, `2709933`** — 마저 그려서 채우면 표본 20개로 늘릴 수 있음
- 새 캐시 파일(`analysis/eda_out/*.npy`)은 `.gitignore`돼 있어서 커밋 안 됨 — **다른 PC에서 처음 실행하면 자동 재생성됨** (`build_index()`, `eval_dinov2.py` 등이 없으면 새로 계산), 단 시간 좀 걸림(PiDiNet 135회 forward pass)

## 5. 환경 세팅 (다른 PC에서)

```bash
pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
pip install numpy pillow pandas matplotlib scikit-learn scikit-image opencv-python-headless
pip install open_clip_torch transformers selenium
```

Python 3.14 기준으로 세팅했음(이 환경에 맞춰 설치됨). PyTorch/torchvision은 CPU 버전만 씀 — GPU 없어도 됨(느리지만 됨).

## 6. 최종 결과 (실제 손그림 17개 기준)

| 구성 | Top-1 | Top-5 | Top-10 | 평균순위 |
|---|---|---|---|---|
| CLIP만 | 17.6% | 47.1% | 47.1% | 20.1 |
| DINOv2만 | 35.3% | 41.2% | 47.1% | 20.9 |
| **CLIP+DINOv2 앙상블 (현재 기본값)** | **29.4%** | **58.8%** | **64.7%** | 17.4 |

성공한 개선: CLIP+DINOv2 앙상블 (유일하게 확실히 개선됨).
실패한 개선 시도(참고, 재시도 안 해도 됨): 가중치 재조정만으론 안됨, Hu moments 형태매칭, 합성전용 파인튜닝, real데이터 섞은 leave-one-out 파인튜닝, 더 큰 CLIP 백본(ViT-L/14) — 전부 개선 없거나 악화. 이유는 스펙 문서에 자세히 적어둠.

## 7. 알려진 한계 (발표에서 정직하게 짚을 것)

1. 속성 필터탈락 2/17(153988, 1964051) — 하나는 원본 이미지가 합성 비교샷이라 비율계산 자체가 무의미해진 데이터 문제, 하나는 `_filter_with_widening` 알고리즘이 후보수 조건만 보고 조기종료하는 로직 한계. 둘 다 미해결.
2. CLIP 임베딩 공간이 이 카탈로그(비슷한 소형 조명들) 안에서 압축되어 있음(median 유사도 0.81, max 0.95) — 세밀한 구분이 원래 약함. 이게 낮은 정확도의 근본 원인 중 하나로 추정.
3. `feature/more-data`의 690개 CSV에도 배지 이미지 버그 66개 재발 — 크롤러 자체 수정 필요.
4. Selenium 크롤러 미완성 (lazy-load 타이밍).

## 8. 아직 안 한 것 (남은 작업)

- [ ] FastAPI 서버 실제 코드 (스펙만 있음)
- [ ] Docker / docker-compose 파일
- [ ] Supabase 실제 셋업 (Auth/DB/Storage/pgmq)
- [ ] `data/hand_sketch_targets/`의 나머지 3개 손그림(2588932, 3891708, 2709933) 완성
- [ ] `feature/more-data`(690개) 정제 후 `feature/clip-sketch-pipeline`과 병합
- [ ] 발표 슬라이드 제작 (내용은 스펙 문서 + 이 문서에 다 있음, 형식만 옮기면 됨)
- [ ] PR(`feature/clip-sketch-pipeline` → `main`) 리뷰/머지

## 9. 빠르게 재현하는 법

```bash
cd analysis
python eval_dinov2.py          # 카탈로그 인덱스(CLIP/HOG/DINOv2/비율) 처음 생성, 시간 걸림
python eval_real_sketches.py   # 정답 있는 실제 손그림 17개 전수 평가 (기본값 = CLIP+DINOv2 앙상블)
```
