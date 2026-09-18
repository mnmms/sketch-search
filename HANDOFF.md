# FurniSketch 작업 인계 문서

마지막 업데이트: 2026-09-17 · 브랜치: `main` (지금은 모든 작업을 main에 직접 커밋하는 중, feature 브랜치들은 다 머지됨)

발표일: **2026-09-22(화) 오후 2시** — 남은 시간 감안해서 우선순위 판단할 것.

## 0. 다음 세션에서 바로 이어할 일

1. ~~DINOv3 접근/HF_TOKEN~~ 완료(팀원이 별도 Mac venv에서 진행). DINOv3 + 논문 모델 2개(S3BIR-DINOv2, ZSE-SBIR)까지 총 3개
   pretrained 모델을 `data/hand_sketch_targets/`(원본사진 21장 vs 손그림 18개) 기준으로
   비교 실측 완료 -- 상세 내용/표는 **§8** 참고, 코드는 `analysis/models/<모델명>/`. (이 세션에서 별도로 HF_TOKEN 로그인 시도했었으나 팀원 결과로 대체됨, `hf auth login`은 `Scripts/hf.exe` 전체경로로 실행해야 하는 것만 참고로 남김.)
2. **SigLIP2 vs CLIP 비교 완료(2026-09-17)**: SigLIP2 단독 Top-1 41.2%(CLIP 단독 17.6%보다 높음)지만 DINOv2와 앙상블하면 기존 CLIP+DINOv2와 수치 완전 동일(29.4/58.8/70.6) — 교체 근거 없음, 현재 유지. 상세: 스펙 문서 "SigLIP2 비교" 섹션.
3. **손그림 36장 추가 + 6074 재검증 완료(2026-09-18)**: 새로 그린 시트 3장에서 크롭해서 표본 18→54개로 확장(§4 참고). 6074 카탈로그 기준 Top-1 7.4%·Top-5 11.1%·Top-10 11.1%로, 기존 18개만 볼 때(16.7/22.2/22.2)보다 더 하락 — 신규 36장의 성능이 더 나쁨(필터탈락 비율도 높음: 10/36 vs 6/18). 재현: `python eval_6074_partial.py`(`use_raw_blend=False`로 호출하도록 수정됨 -- raw blend 캐시가 135 규모라 6074와 크기 안 맞아서 그대로 두면 IndexError 남).
4. **쿼리 전처리 자동/수동 분기 옵션 추가(2026-09-18)**: `search(..., query_type="sketch"|"photo")` — 실제 손그림엔 기존 Otsu 정규화가 맞고(PiDiNet 쓰면 오히려 Top-5 11.1%→5.6%로 악화, 검증됨), 스크린샷/아이콘처럼 손그림이 아닌 입력엔 PiDiNet으로 돌리는 게 나음(도메인 갭 줄어듦, 실측 확인). `analysis/pipeline.py`, `analysis/pidinet_sketch.py` 참고.
5. 이후 우선순위: §8의 DINOv3/S3BIR-DINOv2/ZSE-SBIR 비교는 21개짜리 작은 세트 기준이라,
   기존 프로덕션 파이프라인(CLIP+DINOv2 앙상블, §6~7)에 DINOv3를 실제로 넣어 135개/6074개
   카탈로그로 재검증할지는 아직 미정. 남은 작업은 §11 참고 — 발표일(9/22) 감안해 우선순위 판단.

## 1. 지금 상태 한 줄 요약

스케치→상품 검색 파이프라인(PiDiNet+CLIP+DINOv2 앙상블 + 원본사진 20% 혼합)을 만들고,
GPU(CUDA) 연결도 완료함. 실제 손그림 17~18개, **135개 카탈로그** 기준
**Top-1 29.4% · Top-5 64.7% · Top-10 64.7%**. 카탈로그를 팀원 데이터까지 합쳐
**6074개로 확장**했더니(전체 인덱스 빌드 완료) 같은 18개 기준 **Top-1 16.7% · Top-5 22.2% · Top-10 22.2%**로
크게 하락함(후보군이 커질수록 어려워지는 게 확인됨, 원본사진 혼합은 아직 6074 규모로 재구축 안 함).
**2026-09-18: 손그림 36장 추가(총 54개)로 6074 재검증** — **Top-1 7.4% · Top-5 11.1% · Top-10 11.1%**
(기존 18개는 수치 그대로 재현되어 검증됨, 신규 36개가 성능을 더 끌어내림 — 상세: §0-1, `analysis/eval_6074_partial.py`).
Docker/FastAPI 실제 구현과 발표 슬라이드는 아직 안 함.

## 2. 브랜치/문서 구조

- **`main`**: 이제 전부 여기로 합쳐짐(PR #2, #3 머지 + 이후 직접 커밋). 예전엔 `feature/clip-sketch-pipeline`/`feature/more-data`로 나뉘어 있었는데 지금은 다 통합됨.
- **스펙 문서**(`docs/superpowers/specs/2026-09-14-inference-architecture-design.md`)가 아키텍처 설계+실험 전체 로그. 이 HANDOFF는 그 요약+인계용.
- `ARCHITECTURE.md`: 아키텍처 요약(발표/온보딩용, 실험 로그 없이 구조만).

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

**주의: 카탈로그 CSV가 2개 있고 용도가 다름.**

- `data/ohou_lighting_products_clean.csv` (135개): `pipeline.py`/`clip_similarity_search.py`의 **기본 CSV_PATH**. 지금까지 나온 대부분의 실측 수치(Top-1 29.4% 등)는 이 135개 기준.
- `data/ohou_lighting_products_final.csv` (6074개): 팀원 데이터까지 합친 실제 서비스급 카탈로그. 이걸로 평가하려면 `analysis/build_index_6074.py`로 별도 인덱스(`eda_out/idx6074_*.npy`, gitignore됨)를 먼저 만들어야 함(체크포인트 저장하며 진행, 중단돼도 재실행하면 이어서 함). GPU 있으면 ~75분, CPU면 6시간 이상.
- `data/hand_sketch_targets/`: 실제 손그림 검증용. `sketch_{product_id}.{jpg,png}` **54장**(기존 18 + 2026-09-18에 신규 36장 추가). **미완성 3개: `2588932`, `3891708`(안 그려짐), `2709933`(그려졌다고 들었으나 파일 확인 안 됨 -- 재확인 필요)**. 신규 36장 중에서도 2개(`135350`, `149133`)는 사진에서 잘려서 못 건짐 -- 다시 찍으면 채울 수 있음
- 새 캐시 파일(`analysis/eda_out/*.npy`)은 `.gitignore`돼 있어서 커밋 안 됨 — **다른 PC에서 처음 실행하면 자동 재생성됨**, GPU 있으면 몇 분~십수 분, CPU면 훨씬 오래 걸림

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
| **DINOv2** | Oquab et al., *"DINOv2: Learning Robust Visual Features without Supervision"*, 2023. [arXiv:2304.07193](https://arxiv.org/abs/2304.07193) | 레이블 없는 자기지도학습(self-distillation)만으로 CLIP 등 텍스트 지도 모델보다 더 정교한 국소 기하/형태 특징을 학습한다는 것이 논문의 주장. CLIP은 "의미가 비슷한 것"을 넓게 묶는 경향(§10-2 한계: 카탈로그 내 유사도 압축 0.81~0.95)이 있어 세밀한 형태 구분에 약한데, DINOv2는 텍스트 감독이 없어 오히려 형태·질감 같은 저수준 시각 특징을 더 잘 보존한다는 논문의 특성이 우리가 겪은 한계와 정확히 맞아떨어져 보완재로 추가. 실측(§6)에서 DINOv2 단독이 CLIP 단독보다 Top-1이 더 높게 나온 것(35.3% vs 17.6%)이 이 가설과 일치. |

**앙상블 채택 근거**: 두 모델은 각각 "의미(semantic, CLIP)"와 "형태(geometric, DINOv2)"라는 서로 다른 축의 특징을 학습하도록 설계됐다는 것이 두 논문의 핵심 차별점이므로, 상호보완적일 것이라는 가설을 세웠고 `eval_clip_dinov2_ensemble.py`의 가중치 스윕 실험(§6)으로 실측 검증함 — 두 논문의 설계 철학 차이가 실제로 Top-5(58.8%)·Top-10(64.7%) 개선으로 이어짐을 확인.

**시도했으나 채택 안 한 것(FG-SBIR 계열)**: Sketch-Based Image Retrieval 전용 논문들(예: Yu et al. "Sketch Me That Shoe", CVPR 2016; Bhunia et al. "Sketch Less for More", CVPR 2020 계열)은 스케치-사진 쌍으로 직접 학습한 임베딩을 제안하지만, 소량의 손그림 데이터(17장)로는 파인튜닝이 오히려 성능을 악화시켰음(§6 실패 기록) — 대규모 스케치 전용 데이터셋(Sketchy, TU-Berlin 등) 없이는 이런 특화 모델의 이점을 못 살린다는 것이 우리 실험의 결론.

## 8. DINOv3 / S3BIR-DINOv2 / ZSE-SBIR 비교 실험 (2026-09-17)

기존 프로덕션 파이프라인(§4~7, CLIP+DINOv2 앙상블)과는 별개 트랙으로, 스케치→상품 검색에 쓸 수 있는
다른 backbone/논문 모델 3개를 서로 공정 비교했다. 발표 슬라이드에서 "왜 최종적으로 CLIP+DINOv2를
썼는가"를 뒷받침하는 추가 근거로 쓸 수 있음.

**프로토콜(3개 모델 동일)**: `data/hand_sketch_targets/` 하나로 자기완결 -- gallery = 원본 상품
사진 21장, query = 손그림 18개. PiDiNet 스케치화·속성 필터·CLIP 앙상블 등 이 프로젝트만의 파이프라인
트릭은 전혀 적용하지 않고, 각 모델의 공식 pretrained 가중치로 **재학습 없이** 이미지 임베딩만 뽑아
코사인 유사도로 랭킹(§4~7의 프로덕션 파이프라인 수치와는 카탈로그 규모가 달라 직접 비교 불가 --
"이 3개 모델끼리"만 비교하는 용도). 코드는 `analysis/models/<모델명>/`에 모델별로 정리(스크립트 +
공식 repo vendored 코드 + 체크포인트 + 결과), 시각화 포함 전체 과정은 `analysis/model-result.ipynb`.

| 모델 | 방식 | 근거 | Top-1 | Top-3 | Top-5 | 평균순위 |
|---|---|---|---|---|---|---|
| **DINOv3** (ViT-L/16) | 범용 zero-shot 백본, SBIR 특화 학습 없음 | Meta, `facebook/dinov3-vitl16-pretrain-lvd1689m` (HF) | **55.6%** | **77.8%** | **94.4%** | **2.3** |
| **S3BIR-DINOv2** | DINOv2 백본 + modality prompt, Flickr+의사스케치로 자기지도 대조학습 | "A study on self-supervised sketch-based image retrieval on unpaired data (S3BIR)", Neural Computing and Applications, 2025 ([mpizarrot/S3BIR-DINO](https://github.com/mpizarrot/S3BIR-DINO)) | 44.4% | 72.2% | 83.3% | 3.1 |
| **ZSE-SBIR** (`sa` 모드) | ViT self-attention + cross-attention + relation network, Sketchy Ext로 지도학습 | Lin et al., "Zero-Shot Everything Sketch-Based Image Retrieval, and in Explainable Style", CVPR 2023 Highlight ([buptLinfy/ZSE-SBIR](https://github.com/buptLinfy/ZSE-SBIR)) | 33.3% | 55.6% | 66.7% | 5.9 |

**해석**:
- 의외로 SBIR 전용 논문 둘(S3BIR-DINOv2, ZSE-SBIR)보다 범용 DINOv3 zero-shot이 이 데이터에서는 더
  좋았음. 두 논문 다 Sketchy/TU-Berlin류의 깨끗한 선화 스케치·자연 사진 도메인에 맞춰 학습/튜닝됐는데,
  우리 데이터(실제 손그림 사진, 가구/조명 상품)는 그 분포와 다를 수 있다는 게 가장 그럴듯한 설명.
- ZSE-SBIR은 논문이 제공하는 두 검색 모드(`rn`=관계망 쌍별 점수, `sa`=self-attention cls-token) 중
  `sa`만 이 비교 프로토콜(독립 임베딩 + 코사인 유사도)과 호환됨 -- 논문 헤드라인 성능은 `rn`이 더
  높지만 쌍마다 forward가 필요해 임베딩을 미리 뽑아 캐싱하는 방식 자체가 안 됨. 즉 위 ZSE-SBIR
  수치는 논문이 보여줄 수 있는 최선이 아니라 "우리 프로토콜에 맞춘 더 약한 옵션" 기준.
- 체크포인트 자체에 저장된 ZSE-SBIR의 논문 자체 벤치마크 성능은 Sketchy Ext 기준 mAP 0.6969,
  precision@100 0.6517 -- 우리 21개짜리 풀에서 나온 수치와 전혀 다름. 데이터셋이 바뀌면 같은 모델도
  얼마나 다르게 나오는지 보여주는 예시.

**아직 안 한 것**: 이 3개 모델을 실제 프로덕션 파이프라인(§4~7)에 넣어 CLIP+DINOv2 앙상블을 대체하는
실험은 안 함 -- 이번 비교는 "모델 자체 성능"만 보는 게 목적이었음.

## 9. 향후 개선 방향 (논문 근거)

지금 성능(Top-1 29.4%, Top-5 58.8%, Top-10 64.7%)의 한계를 "왜 아직 이런가"로 설명할 때 근거로 쓸 수 있는 최신 논문 3개. 발표에서 "다음 단계"로 연결하기 좋음.

| 논문 | 해결하는 문제 | FurniSketch에 주는 아이디어 |
|---|---|---|
| **MA-SBIR** (WACV 2024) | Sketch↔Photo modality gap | modality-aware feature / 텍스트 기반 alignment |
| **Sketch-Abstraction** (CVPR 2024) | 사람마다 스케치 추상화 정도가 다름 | abstraction-aware retrieval |
| **SketchFusion** (CVPR 2025) | Foundation model의 스케치 표현 한계 | CLIP+SD feature fusion(무작정 fine-tuning 대신 freeze+주입) |

세 논문 다 "지금 겪고 있는 문제"에 직접 대응됨: modality gap(CLIP+DINOv2로 부분 해결 중), 손그림 추상화 정도 편차(현재 미대응), 임베딩 결합 방식(현재는 고정 가중치 앙상블).

**진짜 가져가야 할 메시지**: SketchFusion의 핵심은 "CLIP+SD가 좋다"가 아니라, **단순 결합이나 전체 파인튜닝보다 freeze된 foundation model + 작은 학습 모듈(adapter/aggregator) + feature injection이 스케치 도메인에서 더 효과적**이었다는 것. 이게 지금 우리가 이미 검증한 것과 정확히 연결됨: `finetune_projection.py`로 CLIP에 작은 projection head(adapter류)를 얹어 real 손그림 섞어 학습시켜봤는데, 표본 17개로는 오버피팅만 나서 오히려 악화됐음(§7 FG-SBIR 실패 기록과 같은 맥락). 즉 SketchFusion이 제안하는 "freeze+작은 모듈" 방향 자체는 맞는데, **표본이 논문 수준(PSC6K 등, photo당 5개 페어 x 1250장 이상)과 너무 차이 나서** 지금 시도하면 같은 실패가 반복될 가능성이 높음 — 손그림 표본이 최소 수십 개 단위로 늘어난 뒤 재시도할 방향으로 남겨둠.

## 10. 알려진 한계 (발표에서 정직하게 짚을 것)

1. 속성 필터탈락 1/17(1964051, 기존엔 153988도 포함 2/17이었으나 `widen_policy=last_step_exception` 수정으로 153988은 해결됨) — 153988은 원본 이미지가 합성 비교샷이라 비율계산 자체가 무의미해진 데이터 문제였고 마지막 widen 단계 조기종료 버그 수정으로 구제됨(순위 10). 1964051은 반대로 가장 좁은 tol에서 조기종료하는 케이스라 같은 방식으론 못 고침 — 시도한 대안(`widen_policy=widest`, `use_soft_ratio`) 모두 전체 성능과 트레이드오프라 미채택, 미해결로 남음.
2. CLIP 임베딩 공간이 이 카탈로그(비슷한 소형 조명들) 안에서 압축되어 있음(median 유사도 0.81, max 0.95) — 세밀한 구분이 원래 약함. 이게 낮은 정확도의 근본 원인 중 하나로 추정.
3. `feature/more-data`의 690개 CSV에도 배지 이미지 버그 66개 재발 — 크롤러 자체 수정 필요.
4. Selenium 크롤러 미완성 (lazy-load 타이밍).

## 11. 아직 안 한 것 (남은 작업)

- [ ] FastAPI 서버 실제 코드 (스펙만 있음)
- [ ] Docker / docker-compose 파일
- [ ] Supabase 실제 셋업 (Auth/DB/Storage/pgmq)
- [ ] `data/hand_sketch_targets/`의 나머지 3개 손그림(2588932, 3891708, 2709933) 완성
- [ ] `feature/more-data`(690개) 정제 후 `feature/clip-sketch-pipeline`과 병합
- [ ] 발표 슬라이드 제작 (내용은 스펙 문서 + 이 문서에 다 있음, 형식만 옮기면 됨)
- [ ] PR(`feature/clip-sketch-pipeline` → `main`) 리뷰/머지

## 12. 빠르게 재현하는 법

```bash
cd analysis
python eval_dinov2.py          # 카탈로그 인덱스(CLIP/HOG/DINOv2/비율) 처음 생성, 시간 걸림
python eval_real_sketches.py   # 정답 있는 실제 손그림 17개 전수 평가 (기본값 = CLIP+DINOv2 앙상블)
```

§8의 3모델 비교(DINOv3/S3BIR-DINOv2/ZSE-SBIR)는 별도 venv(`.venv/`, torch 2.2.2 고정 -- 이 Mac이
Intel이라 그 이상 버전이 없음)와 모델별 폴더로 분리돼 있음:

```bash
source .venv/bin/activate
cd analysis/models/dinov3        && python eval_dinov3.py         # HF 게이트 모델, hf auth login 필요
cd ../s3bir_dinov2 && python eval_s3bir_dinov2.py                 # 체크포인트 없으면 자동 다운로드(339MB)
cd ../zse_sbir     && python eval_zse_sbir.py                     # 체크포인트는 수동 배치 필요(models/zse_sbir/checkpoints/, Google Drive 390MB)
```

세 결과 비교/시각화는 `analysis/model-result.ipynb` 참고.
