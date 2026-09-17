# FurniSketch 작업 인계 문서

마지막 업데이트: 2026-09-15 · 브랜치: `feature/clip-sketch-pipeline`

발표일: **2026-09-22(화) 오후 2시** — 남은 시간 감안해서 우선순위 판단할 것.

## 1. 지금 상태 한 줄 요약

스케치→상품 검색 파이프라인(PiDiNet+CLIP+DINOv2 앙상블)을 만들고, 실제 손그림 17개로
정확도를 실측했다. 합성 벤치마크(Top-1 80%)는 과대추정이었고, 실제 정확도는
**Top-1 29.4% · Top-5 58.8% · Top-10 70.6%** (CLIP+DINOv2 앙상블 + 필터 widen policy 수정 적용 후).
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
| `eval_widen_policy.py` | 속성 필터 widen policy 비교(narrowest/last_step_exception/widest) — `last_step_exception` 채택 근거 |
| `eval_soft_ratio.py` | 비율 하드필터 대신 점수 감점(soft penalty)으로 바꾸는 대안 검증 — 트레이드오프 확인 후 미채택 |
| `finetune_projection.py` / `finetune_with_real.py` | CLIP 프로젝션 헤드 파인튜닝 시도 (실패 기록, leave-one-out 검증) |
| `pidinet/` | PiDiNet(table5_pidinet) 모델 코드 + 체크포인트 원본 그대로 vendored |
| `pidinet_sketch.py` | PiDiNet으로 상품 사진 → 스케치 변환 |
| `clip_similarity_search.py`, `similarity_search.py` | CLIP/HOG 단독 버전 (초기 baseline, 지금은 `pipeline.py`가 이걸 감쌈) |
| `eda.py` | EDA(카테고리 분포, PCA, 엣지밀도) — `data/ohou_lighting_products_clean.csv` 기준 |
| `scrape_ohou_category.py` | 오늘의집 카테고리 페이지 Selenium 크롤러 프로토타입 (Akamai 우회 성공, `img.thumbnail-image` 셀렉터 씀). 미완성 — 스크롤 타이밍 이슈로 일부 이미지 lazy-load 놓침 |
| `download_ohou_images.py` | CSV의 `image_url`로 상품 이미지 일괄 다운로드(재실행 안전, 이미 있는 파일은 건너뜀). Selenium 없이 requests만 사용 |
| `review_app.py` | 크롤링 이미지 검수 웹 툴(Flask, `python review_app.py` -> localhost:5050). MD5 동일 이미지(배지/버튼 재사용 버그) 자동 그룹핑 후 사람이 육안으로 삭제 체크 -> "정제본 저장"으로 `_clean.csv` 생성 |

## 4. 데이터 상태

- `data/ohou_lighting_products.csv`: 원본 200개 (배지 이미지 버그 65개 포함, 그대로 둠 — 원본 기록용)
- `data/ohou_lighting_products_clean.csv`: **실제로 쓰는 파일.** 65개 제외한 135개
- `data/hand_sketch_targets/`: 실제 손그림 검증용. 상품 사진 20장 + `sketch_{product_id}.{jpg,png}` 17장 (README.md에 전체 20개 목록 있음). **3개 미완성: `2588932`, `3891708`, `2709933`** — 마저 그려서 채우면 표본 20개로 늘릴 수 있음
- 새 캐시 파일(`analysis/eda_out/*.npy`)은 `.gitignore`돼 있어서 커밋 안 됨 — **다른 PC에서 처음 실행하면 자동 재생성됨** (`build_index()`, `eval_dinov2.py` 등이 없으면 새로 계산), 단 시간 좀 걸림(PiDiNet 135회 forward pass)

## 5. 환경 세팅 (다른 PC에서)

```bash
# NVIDIA GPU 있으면(권장 -- CPU 대비 인덱싱 ~5배 빠름):
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
# GPU 없으면:
pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu

pip install numpy pillow pandas matplotlib scikit-learn scikit-image opencv-python-headless
pip install open_clip_torch transformers selenium flask requests
```

Python 3.14 기준으로 세팅했음(이 환경에 맞춰 설치됨). `pipeline.py`/`pidinet_sketch.py`/`clip_similarity_search.py`는 `torch.cuda.is_available()`로 자동 감지해서 있으면 GPU, 없으면 CPU로 돈다 — 코드 수정 없이 pip 설치만 맞추면 됨. cu128이 안 맞으면(드라이버 버전에 따라) [pytorch.org](https://pytorch.org/get-started/locally/)에서 맞는 인덱스 URL 확인.

## 6. 최종 결과 (실제 손그림 17개 기준)

| 구성 | Top-1 | Top-5 | Top-10 | 평균순위 |
|---|---|---|---|---|
| CLIP만 | 17.6% | 47.1% | 47.1% | 20.1 |
| DINOv2만 | 35.3% | 41.2% | 47.1% | 20.9 |
| CLIP+DINOv2 앙상블 (widen policy 수정 전) | 29.4% | 58.8% | 64.7% | 17.4 |
| **CLIP+DINOv2 앙상블 + widen_policy=last_step_exception (현재 기본값)** | **29.4%** | **58.8%** | **70.6%** | - |

성공한 개선: CLIP+DINOv2 앙상블, 필터 widen policy 수정(`last_step_exception`) — 둘 다 확실히 개선됨(트레이드오프 없음).
실패한/트레이드오프인 개선 시도(참고, 재시도 안 해도 됨): 가중치 재조정만으론 안됨, Hu moments 형태매칭, 합성전용 파인튜닝, real데이터 섞은 leave-one-out 파인튜닝, 더 큰 CLIP 백본(ViT-L/14), widen_policy="widest"(1964051 구제되지만 전체 하락), 비율 소프트 페널티(`use_soft_ratio=True`, 탈락 0건이지만 전체 Top-5/10 하락) — 전부 개선 없거나 악화. 이유는 스펙 문서에 자세히 적어둠.

## 7. 모델 선정 근거 (논문, 발표용)

채택한 3개 모델 각각을 왜 골랐는지 논문 근거로 뒷받침. 발표 슬라이드의 "왜 이 모델인가" 섹션에 그대로 쓰면 됨.

| 모델 | 논문 | 이 프로젝트에서의 채택 근거 |
|---|---|---|
| **PiDiNet** | Su et al., *"Pixel Difference Networks for Efficient Edge Detection"*, ICCV 2021 (Oral). [arXiv:2108.07009](https://arxiv.org/abs/2108.07009) | 전통적 엣지 검출 연산자(픽셀 차분)를 CNN에 통합해 가볍고 빠르면서도 사람이 그린 선화(edge map)에 가까운 결과를 낸다고 논문이 주장·검증함. 우리 파이프라인에서 "상품 사진 → 손그림과 같은 도메인의 스케치"로 변환하는 전처리 단계에 그대로 부합하는 목적으로 설계된 모델이라 채택. 논문 기준 파라미터 1M 미만으로 HED 등 기존 딥러닝 엣지 검출기보다 훨씬 가벼워 워커에 상주시키기에도 부담이 적음. |
| **CLIP (ViT-B/32)** | Radford et al., *"Learning Transferable Visual Models From Natural Language Supervision"*, ICML 2021. [arXiv:2103.00020](https://arxiv.org/abs/2103.00020) | 4억 쌍의 (이미지, 텍스트)로 대조학습(contrastive learning)된 임베딩이 도메인 전이(zero-shot transfer)에 강하다는 것이 논문의 핵심 결과. 손그림(스케치)과 실물 사진은 픽셀 통계가 완전히 다른 도메인인데, CLIP은 학습 때부터 다양한 이미지 스타일(그림·사진·아이콘 등)을 언어로 묶어 학습했기 때문에 이런 도메인 갭에 상대적으로 강할 것이라는 가설로 최초 채택. 실측(스펙 문서 §1:1 유사도 실험)에서도 회전·왜곡에 HOG보다 훨씬 덜 깨지는 것으로 확인돼 가설이 뒷받침됨. |
| **DINOv2** | Oquab et al., *"DINOv2: Learning Robust Visual Features without Supervision"*, 2023. [arXiv:2304.07193](https://arxiv.org/abs/2304.07193) | 레이블 없는 자기지도학습(self-distillation)만으로 CLIP 등 텍스트 지도 모델보다 더 정교한 국소 기하/형태 특징을 학습한다는 것이 논문의 주장. CLIP은 "의미가 비슷한 것"을 넓게 묶는 경향(§9-2 한계: 카탈로그 내 유사도 압축 0.81~0.95)이 있어 세밀한 형태 구분에 약한데, DINOv2는 텍스트 감독이 없어 오히려 형태·질감 같은 저수준 시각 특징을 더 잘 보존한다는 논문의 특성이 우리가 겪은 한계와 정확히 맞아떨어져 보완재로 추가. 실측(§6)에서 DINOv2 단독이 CLIP 단독보다 Top-1이 더 높게 나온 것(35.3% vs 17.6%)이 이 가설과 일치. |

**앙상블 채택 근거**: 두 모델은 각각 "의미(semantic, CLIP)"와 "형태(geometric, DINOv2)"라는 서로 다른 축의 특징을 학습하도록 설계됐다는 것이 두 논문의 핵심 차별점이므로, 상호보완적일 것이라는 가설을 세웠고 `eval_clip_dinov2_ensemble.py`의 가중치 스윕 실험(§6)으로 실측 검증함 — 두 논문의 설계 철학 차이가 실제로 Top-5(58.8%)·Top-10(64.7%) 개선으로 이어짐을 확인.

**시도했으나 채택 안 한 것(FG-SBIR 계열)**: Sketch-Based Image Retrieval 전용 논문들(예: Yu et al. "Sketch Me That Shoe", CVPR 2016; Bhunia et al. "Sketch Less for More", CVPR 2020 계열)은 스케치-사진 쌍으로 직접 학습한 임베딩을 제안하지만, 소량의 손그림 데이터(17장)로는 파인튜닝이 오히려 성능을 악화시켰음(§6 실패 기록) — 대규모 스케치 전용 데이터셋(Sketchy, TU-Berlin 등) 없이는 이런 특화 모델의 이점을 못 살린다는 것이 우리 실험의 결론.

## 8. 향후 개선 방향 (논문 근거)

지금 성능(Top-1 29.4%, Top-5 58.8%, Top-10 64.7%)의 한계를 "왜 아직 이런가"로 설명할 때 근거로 쓸 수 있는 최신 논문 3개. 발표에서 "다음 단계"로 연결하기 좋음.

| 논문 | 해결하는 문제 | FurniSketch에 주는 아이디어 |
|---|---|---|
| **MA-SBIR** (WACV 2024) | Sketch↔Photo modality gap | modality-aware feature / 텍스트 기반 alignment |
| **Sketch-Abstraction** (CVPR 2024) | 사람마다 스케치 추상화 정도가 다름 | abstraction-aware retrieval |
| **SketchFusion** (CVPR 2025) | Foundation model의 스케치 표현 한계 | CLIP+SD feature fusion(무작정 fine-tuning 대신 freeze+주입) |

세 논문 다 "지금 겪고 있는 문제"에 직접 대응됨: modality gap(CLIP+DINOv2로 부분 해결 중), 손그림 추상화 정도 편차(현재 미대응), 임베딩 결합 방식(현재는 고정 가중치 앙상블).

**진짜 가져가야 할 메시지**: SketchFusion의 핵심은 "CLIP+SD가 좋다"가 아니라, **단순 결합이나 전체 파인튜닝보다 freeze된 foundation model + 작은 학습 모듈(adapter/aggregator) + feature injection이 스케치 도메인에서 더 효과적**이었다는 것. 이게 지금 우리가 이미 검증한 것과 정확히 연결됨: `finetune_projection.py`로 CLIP에 작은 projection head(adapter류)를 얹어 real 손그림 섞어 학습시켜봤는데, 표본 17개로는 오버피팅만 나서 오히려 악화됐음(§7 FG-SBIR 실패 기록과 같은 맥락). 즉 SketchFusion이 제안하는 "freeze+작은 모듈" 방향 자체는 맞는데, **표본이 논문 수준(PSC6K 등, photo당 5개 페어 x 1250장 이상)과 너무 차이 나서** 지금 시도하면 같은 실패가 반복될 가능성이 높음 — 손그림 표본이 최소 수십 개 단위로 늘어난 뒤 재시도할 방향으로 남겨둠.

## 9. 알려진 한계 (발표에서 정직하게 짚을 것)

1. 속성 필터탈락 1/17(1964051, 기존엔 153988도 포함 2/17이었으나 `widen_policy=last_step_exception` 수정으로 153988은 해결됨) — 153988은 원본 이미지가 합성 비교샷이라 비율계산 자체가 무의미해진 데이터 문제였고 마지막 widen 단계 조기종료 버그 수정으로 구제됨(순위 10). 1964051은 반대로 가장 좁은 tol에서 조기종료하는 케이스라 같은 방식으론 못 고침 — 시도한 대안(`widen_policy=widest`, `use_soft_ratio`) 모두 전체 성능과 트레이드오프라 미채택, 미해결로 남음.
2. CLIP 임베딩 공간이 이 카탈로그(비슷한 소형 조명들) 안에서 압축되어 있음(median 유사도 0.81, max 0.95) — 세밀한 구분이 원래 약함. 이게 낮은 정확도의 근본 원인 중 하나로 추정.
3. `feature/more-data`의 690개 CSV에도 배지 이미지 버그 66개 재발 — 크롤러 자체 수정 필요.
4. Selenium 크롤러 미완성 (lazy-load 타이밍).

## 10. 아직 안 한 것 (남은 작업)

- [ ] FastAPI 서버 실제 코드 (스펙만 있음)
- [ ] Docker / docker-compose 파일
- [ ] Supabase 실제 셋업 (Auth/DB/Storage/pgmq)
- [ ] `data/hand_sketch_targets/`의 나머지 3개 손그림(2588932, 3891708, 2709933) 완성
- [ ] `feature/more-data`(690개) 정제 후 `feature/clip-sketch-pipeline`과 병합
- [ ] 발표 슬라이드 제작 (내용은 스펙 문서 + 이 문서에 다 있음, 형식만 옮기면 됨)
- [ ] PR(`feature/clip-sketch-pipeline` → `main`) 리뷰/머지

## 11. 빠르게 재현하는 법

```bash
cd analysis
python eval_dinov2.py          # 카탈로그 인덱스(CLIP/HOG/DINOv2/비율) 처음 생성, 시간 걸림
python eval_real_sketches.py   # 정답 있는 실제 손그림 17개 전수 평가 (기본값 = CLIP+DINOv2 앙상블)
```
