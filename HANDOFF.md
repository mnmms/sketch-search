# FurniSketch 작업 인계 문서

마지막 업데이트: 2026-09-18 · 브랜치: `main` (지금은 모든 작업을 main에 직접 커밋하는 중, feature 브랜치들은 다 머지됨)

발표일: **2026-09-22(화) 오후 2시** — 남은 시간 감안해서 우선순위 판단할 것.

## 0. 다음 세션에서 바로 이어할 일

1. **DINOv2 → DINOv3(원본사진) 교체, 프로덕션 기본값으로 채택(2026-09-18)**: §8의 팀원 비교(무필터+21개 gallery)와는 별개로,
   실제 프로덕션 조건(PiDiNet 필터+속성필터+CLIP 앙상블)에 DINOv3를 직접 넣어 재검증함. 핵심 발견 -- **DINOv3는 CLIP/DINOv2와
   반대로 카탈로그를 PiDiNet으로 스케치화하지 않고 원본사진 그대로 넣는 게 훨씬 잘 맞음**(135개 카탈로그 기준 스케치화 시
   Top-5 45%, 원본사진 그대로면 Top-5 70~80%). CLIP은 기존처럼 스케치화된 카탈로그를 쓰고 DINOv3만 원본사진 인덱스를 써서
   앙상블(가중치 0.3:0.7)한 결과, 135개/6074개 카탈로그 둘 다에서 기존 CLIP+DINOv2 대비 확실히 개선됨(상세 수치는 **§6-2**).
   `pipeline.py`의 `search()` 기본값을 `dino_backbone="dinov3"`, `dino_weight`는 backbone별 자동 선택(dinov2=0.3,
   dinov3=0.7)으로 바꿈. DINOv2는 `dino_backbone="dinov2"`로 넘기면 하위호환으로 그대로 씀. 6074 규모 인덱스는
   `analysis/build_index_6074_dinov3.py`로 생성(PiDiNet 단계 없어서 14.8분, 기존 CLIP+DINOv2 인덱싱보다 훨씬 빠름).
2. ~~DINOv3 접근/HF_TOKEN~~ 완료. 처음엔 팀원이 별도 Mac venv에서 진행했고(§8, 21개짜리 무필터 비교),
   이후 이 세션에서도 Windows에서 `hf.exe auth login --token <토큰>`으로 직접 로그인해서(대화형 로그인은 이 환경에서
   막혀서 `--token` 플래그로 우회함) 프로덕션 파이프라인에 실제로 넣는 재검증(위 1번)까지 진행함.
3. **SigLIP2 vs CLIP 비교 완료(2026-09-17)**: SigLIP2 단독 Top-1 41.2%(CLIP 단독 17.6%보다 높음)지만 DINOv2와 앙상블하면 기존 CLIP+DINOv2와 수치 완전 동일(29.4/58.8/70.6) — 교체 근거 없음. (DINOv3 앙상블과는 비교 안 해봄 -- 필요하면 추가 실험 여지 있음)
4. **손그림 36장 추가 + 6074 재검증 완료(2026-09-18)**: 새로 그린 시트 3장에서 크롭해서 표본 18→54개로 확장(§4 참고). 신규 36장이 기존 18개보다 성능이 더 나쁨(필터탈락 비율도 높음: 10/36 vs 6/18) — 상세 수치는 §6-2에 새 기본값 기준으로 갱신함.
5. **쿼리 전처리 자동/수동 분기 옵션 추가(2026-09-18)**: `search(..., query_type="sketch"|"photo")` — 실제 손그림엔 기존 Otsu 정규화가 맞고(PiDiNet 쓰면 오히려 Top-5 11.1%→5.6%로 악화, 검증됨), 스크린샷/아이콘처럼 손그림이 아닌 입력엔 PiDiNet으로 돌리는 게 나음(도메인 갭 줄어듦, 실측 확인). `analysis/pipeline.py`, `analysis/pidinet_sketch.py` 참고.
6. 남은 작업은 §11 참고 — 발표일(9/22) 감안해 우선순위 판단. 발표 슬라이드/스펙 문서에 남아있는 "DINOv2" 언급은
   이번 교체를 반영해 갱신 필요(스펙 문서는 이미 갱신함, ARCHITECTURE.md는 미확인).

7. **UI 목업 추가(2026-09-25)**: 오늘의집 홈 + '그림으로 찾기' 모달(직접 그리기/이미지 업로드/결과 카드)을 `ui/`에 정적
   HTML/CSS/JS로 만들어 둠. **서버/아키텍처(FastAPI, Docker, Supabase 등)가 아직 구현되지 않아 백엔드에는 연동돼 있지 않음.**
   서버·API 경로·응답 스키마는 정해진 게 없어 UI 쪽에서 임의로 정하지 않았음. 연동 방법은 **§3의 `ui/` 행**과
   `ui/README.md` 참고. API 스펙이 정해지면 `ui/app.js`의 `searchApi()`(지금은 지연을 흉내 내는 목업)만 실제 API 호출로 교체하면 됨. 그리기 → 검색하기 → 로딩/결과/빈 결과/오류 UI, 프리셋(검색 예시) 썸네일은 이미 구현돼 있음.

## 1. 지금 상태 한 줄 요약

스케치→상품 검색 파이프라인(PiDiNet+CLIP+**DINOv3**(원본사진) 앙상블 + 원본사진 20% 혼합)을 만들고,
GPU(CUDA) 연결도 완료함. 실제 손그림 20개(135개 카탈로그에 존재하는 것만), **135개 카탈로그** 기준
**Top-1 55.0% · Top-5 80.0% · Top-10 80.0%**(기존 CLIP+DINOv2는 25.0/60.0/65.0 — §6-2 참고).
카탈로그를 팀원 데이터까지 합쳐 **6074개로 확장**하면(전체 인덱스 빌드 완료) 손그림 54개 기준
**Top-1 9.3% · Top-5 22.2% · Top-10 24.1%**(기존 CLIP+DINOv2는 7.4/11.1/11.1)로 여전히 크게
하락하지만(후보군이 커질수록 어려워지는 근본 원인은 그대로), DINOv3 교체 이후로는 Top-5/10이 **약 2배** 개선됨.
**정제본(배지/중복 이미지 검수 제외, 5736개, 2026-09-18)으로도 재검증함 — Top-1 9.4% · Top-5 22.6% · Top-10 24.5%로
6074개 원본과 거의 동일**(±0.5%p) — 정확도가 낮은 원인이 이미지 품질이 아니라 카탈로그 규모 자체임을 재확인.
Docker/FastAPI 실제 구현과 발표 슬라이드는 아직 안 함.

## 2. 브랜치/문서 구조

- **`main`**: 이제 전부 여기로 합쳐짐(PR #2, #3 머지 + 이후 직접 커밋). 예전엔 `feature/clip-sketch-pipeline`/`feature/more-data`로 나뉘어 있었는데 지금은 다 통합됨.
- **스펙 문서**(`docs/superpowers/specs/2026-09-14-inference-architecture-design.md`)가 아키텍처 설계+실험 전체 로그. 이 HANDOFF는 그 요약+인계용.
- `ARCHITECTURE.md`: 아키텍처 요약(발표/온보딩용, 실험 로그 없이 구조만).

## 3. 핵심 파일 맵 (`analysis/`)

| 파일 | 역할 |
|---|---|
| `../ui/` (`index.html`, `style.css`, `app.js`, `presets/`) | (analysis 밖) 프런트 UI 목업. 프레임워크/빌드 없는 정적 페이지. 오늘의집 홈 + 서브메뉴 '3D인테리어' 옆 **'그림으로 찾기'** → 모달(직접 그리기/이미지 업로드, 검색하기 버튼, 프리셋 썸네일, 결과 영역). 로컬 확인: `python -m http.server 5173 --directory ui` (`.claude/launch.json`에도 등록). **백엔드 미연동.** 연동 지점: `app.js`의 `searchApi(detail)`(목업 → fetch로 교체; 그리기=캔버스 PNG·`query_type="sketch"`, 업로드=`File`·`"photo"`)와 `renderProducts()`(응답 필드 맞추기). 프리셋은 `presets/presets.js`(현재 장/단스탠드만 활성, 나머지 비활성, 벽등 포함 6개, 목록이 넘치면 좌우 스크롤, 프리셋 영역 위 빨간 글씨는 협업자 안내용 임시 표시(`.dev-note`), SVG는 임시 도형). 상세는 `ui/README.md`. 데스크톱 전용(min-width 1240px) |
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
| `single_model_comparison/` | DINOv3 / S3BIR-DINOv2 / ZSE-SBIR을 **앙상블 없이 단일 모델로만** 서로 비교하는 별도 트랙(§8). 모델별 폴더(`dinov3/`, `s3bir_dinov2/`, `zse_sbir/`) + 공통 전처리(`_preprocess.py`) + 결과/시각화 노트북(`model-result-1.ipynb`=21장 gallery 첫 실험(3모델), `model-result-2.ipynb`=6074장(전체 카탈로그) 확장판(ZSE-SBIR 제외 2모델)) |
| `stand_sketch_to_product_search_analysis/` | 장/단스탠드 카탈로그(2,375개)에서 손스케치로 정답 상품을 얼마나 찾는지, 실패 원인(허브 상품·배경 제거·비율 필터·CLIP 가중치·도메인 갭·엉뚱한 결과)을 분석한 폴더. 초기 EDA(`eda.py`)와는 별개로, 파이프라인 확정 후 추가로 진행한 분석. 노트북부터 열어보면 되고 자세한 내용은 폴더 안 `README.md` 참고. 이 폴더의 수치는 스탠드 카탈로그 기준이라 이 문서의 135개/6,074개 수치와 직접 비교 불가 |
| `ohou_browser_collect/category_collect.js` | 브라우저 콘솔에 붙여넣는 오늘의집 **카테고리 페이지 전용** 자동 수집 스크립트. 붙여넣으면 바로 스크롤+수집 시작, 끝나면 JSON 다운로드. 사용법은 파일 상단 주석 참고 |
| `ohou_browser_collect/search_collect.js` | 브라우저 콘솔에 붙여넣는 오늘의집 **검색어 기준** 자동 수집 스크립트. 붙여넣은 뒤 `ohouSearchCollect(['키워드1', '키워드2'])`로 여러 키워드를 연속 수집(키워드마다 끝까지 스크롤 후 자동 다음 키워드 이동). 사용법은 파일 상단 주석 참고 |

## 4. 데이터 상태

**주의: 카탈로그 CSV가 여러 개 있고 용도가 다름.**

- `data/ohou_lighting_products_clean.csv` (135개): `pipeline.py`/`clip_similarity_search.py`의 **기본 CSV_PATH**. 135개 카탈로그 기준 수치(§6-2의 Top-1 55.0% 등)는 전부 이 파일.
- `data/ohou_lighting_products_final.csv` (6074개): 팀원 데이터까지 합친 실제 서비스급 카탈로그(원본, 검수 전). 이걸로 평가하려면 `analysis/build_index_6074.py`로 별도 인덱스(`eda_out/idx6074_*.npy`, gitignore됨)를 먼저 만들어야 함(체크포인트 저장하며 진행, 중단돼도 재실행하면 이어서 함). GPU 있으면 ~75분, CPU면 6시간 이상.
- `data/ohou_lighting_products_final_clean.csv` (5736개, 2026-09-18 전체 재검수): `review_app.py`로 6074개 전체를 검수해서 배지/중복 이미지 338장 제외한 정제본. **6074 규모 헤드라인 수치는 이제 이 파일 기준**(§6-2). `eval_6074_partial.py`가 이 파일을 기본으로 씀(원본 6074 인덱스 캐시에서 이 파일에 남은 ID만 필터링해서 재사용, 재인덱싱 불필요). 정제 전(6074개)과 수치 차이는 거의 없었음(±0.5%p) — 참고로만 알아두면 됨.
- `data/ohou_pending_review.json`: 수집했지만 `_final.csv`에 그대로 반영하기엔 데이터가 불완전한 상품 보류 목록. 각 항목에 `reason` 필드로 사유 표시 — `no_image_url`(레이지로딩 타이밍 때문에 썸네일 URL을 못 잡아서 카탈로그에서 아예 제외된 항목), `missing_brand`/`missing_price`(다른 값은 다 있어서 `_final.csv`엔 포함됐지만 해당 필드만 원본 사이트에 없었던 항목). 나중에 상품 페이지 재방문해서 값 채워 넣을 때 참고용.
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

**이 표는 DINOv2 시절 기록이라 역사적 참고용으로 남김. 현재 프로덕션 기본값은 아래 §6-2 참고.**

## 6-2. DINOv2 → DINOv3(원본사진) 교체 (2026-09-18, 현재 프로덕션 기본값)

핵심 발견: DINOv3는 CLIP/DINOv2와 반대로 카탈로그를 PiDiNet으로 스케치화하지 않고
**원본사진 그대로** 넣을 때 압도적으로 더 잘 맞았다. CLIP은 기존처럼 스케치화된 카탈로그를
쓰고, DINOv3만 원본사진 인덱스를 써서 앙상블(0.3:0.7)한다 -- `pipeline.py`의
`search()`가 `dino_backbone="dinov3"`을 기본값으로 자동 적용(가중치도 backbone별 자동 선택).

| 카탈로그 규모 | 구성 | Top-1 | Top-5 | Top-10 |
|---|---|---|---|---|
| 135개(20개 표본, 유효 19) | CLIP+DINOv2(기존, w=0.3) | 25.0% | 60.0% | 65.0% |
| 135개(20개 표본, 유효 19) | **CLIP+DINOv3(원본사진, w=0.7)** | **55.0%** | **80.0%** | **80.0%** |
| 6074개 원본(54개 표본, 유효 38) | CLIP+DINOv2(기존, w=0.3) | 7.4% | 11.1% | 11.1% |
| 6074개 원본(54개 표본, 유효 38) | **CLIP+DINOv3(원본사진, w=0.7)** | **9.3%** | **22.2%** | **24.1%** |
| 5736개 정제본(53개 표본, 유효 37) | CLIP+DINOv2(기존, w=0.3) | 5.7% | 9.4% | 9.4% |
| 5736개 정제본(53개 표본, 유효 37) | **CLIP+DINOv3(원본사진, w=0.7)** | **9.4%** | **22.6%** | **24.5%** |

- 두 카탈로그 규모(135/6074) 모두에서 일관되게 개선됨(우연한 노이즈가 아니라는 근거) -- 특히
  Top-5/10이 6074 규모에서 **약 2배**로 개선됨(프로젝트 우선순위 지표가 Top-1보다 Top-5/10이라
  더 중요한 개선)
- 원인 추정: CLIP은 대조학습이라 "사진-스케치가 다른 도메인"임을 명시적으로 안 알려주면
  못 맞춰서 PiDiNet으로 도메인을 맞춰줘야 하는데, DINOv3는 방대한 자기지도학습으로 이미
  도메인 불변적 특징을 학습해서 오히려 원본사진의 디테일(색감/질감/형태)이 남아있는 게
  도움이 됨 -- PiDiNet 스케치화가 정보를 깎아내는 손해로 작용(135개 카탈로그 기준 DINOv3
  단독 성능도 스케치화 시 Top-5 45%, 원본사진이면 70~80%로 확인됨)
- **정제본 검증(2026-09-18)**: review_app.py로 6074개 전체를 검수해서 배지/중복 이미지 338장 제외한
  5736개 정제본으로도 재측정 — 원본 6074개와 수치 거의 동일(±0.5%p). 카탈로그 규모 자체(6074/5736개
  안에 비슷한 소형 조명이 너무 많음)가 근본 원인이지 이미지 품질 문제가 아니라는 걸 재확인. **헤드라인
  수치는 이후 정제본(5736개) 기준으로 통일**(더 실서비스에 가까운 상태라서)
- 재현: `analysis/build_index_6074_dinov3.py`(6074 규모 DINOv3 원본사진 인덱스 생성, PiDiNet
  단계가 없어서 14.8분 -- 기존 CLIP+DINOv2 인덱싱(~75분)보다 훨씬 빠름), `analysis/eval_dinov3.py`
  (135 규모 단독/앙상블 실험), `analysis/eval_6074_partial.py`(정제본 5736개 기준 최종 재현,
  원본 6074개 인덱스 캐시에서 정제본 ID만 필터링해서 재사용 -- 재인덱싱 불필요)
- DINOv2는 하위호환용으로 `dino_backbone="dinov2"`를 명시하면 그대로 씀(코드/캐시 삭제 안 함)
- 아직 안 해본 것: raw_blend(CLIP 원본사진 혼합, §6)와의 상호작용은 135 규모에서만 확인(같이
  써도 수치 동일하게 나옴, 6074 규모는 raw_blend 캐시 크기 안 맞아 미검증); SigLIP2/DINOv3
  조합도 아직 안 해봄

## 7. 모델 선정 근거 (논문, 발표용)

채택한 3개 모델 각각을 왜 골랐는지 논문 근거로 뒷받침. 발표 슬라이드의 "왜 이 모델인가" 섹션에 그대로 쓰면 됨.

| 모델 | 논문 | 이 프로젝트에서의 채택 근거 |
|---|---|---|
| **PiDiNet** | Su et al., *"Pixel Difference Networks for Efficient Edge Detection"*, ICCV 2021 (Oral). [arXiv:2108.07009](https://arxiv.org/abs/2108.07009) | 전통적 엣지 검출 연산자(픽셀 차분)를 CNN에 통합해 가볍고 빠르면서도 사람이 그린 선화(edge map)에 가까운 결과를 낸다고 논문이 주장·검증함. 우리 파이프라인에서 "상품 사진 → 손그림과 같은 도메인의 스케치"로 변환하는 전처리 단계에 그대로 부합하는 목적으로 설계된 모델이라 채택. 논문 기준 파라미터 1M 미만으로 HED 등 기존 딥러닝 엣지 검출기보다 훨씬 가벼워 워커에 상주시키기에도 부담이 적음. |
| **CLIP (ViT-B/32)** | Radford et al., *"Learning Transferable Visual Models From Natural Language Supervision"*, ICML 2021. [arXiv:2103.00020](https://arxiv.org/abs/2103.00020) | 4억 쌍의 (이미지, 텍스트)로 대조학습(contrastive learning)된 임베딩이 도메인 전이(zero-shot transfer)에 강하다는 것이 논문의 핵심 결과. 손그림(스케치)과 실물 사진은 픽셀 통계가 완전히 다른 도메인인데, CLIP은 학습 때부터 다양한 이미지 스타일(그림·사진·아이콘 등)을 언어로 묶어 학습했기 때문에 이런 도메인 갭에 상대적으로 강할 것이라는 가설로 최초 채택. 실측(스펙 문서 §1:1 유사도 실험)에서도 회전·왜곡에 HOG보다 훨씬 덜 깨지는 것으로 확인돼 가설이 뒷받침됨. |
| **DINOv3** (ViT-L/16) | Siméoni et al., *"DINOv3"*, Meta AI, 2025. [arXiv:2508.10104](https://arxiv.org/abs/2508.10104) | DINOv2와 같은 계열(레이블 없는 자기지도 self-distillation)의 후속작으로, 더 큰 규모(1.7B 이미지)와 개선된 학습 기법으로 도메인 불변적인 시각 특징을 더 강하게 학습한다는 것이 핵심 주장. 처음엔 DINOv2를 썼었는데(§6, 텍스트 감독 없이 형태·질감 같은 저수준 특징을 더 잘 보존한다는 논문 특성이 CLIP의 한계(§10-2: 카탈로그 내 유사도 압축)를 보완할 거라는 가설로 채택), DINOv3로 교체 실측(§6-2)해보니 135/6074개 카탈로그 둘 다에서 확실히 더 개선됨(Top-5 60%→80%, 11.1%→22.2%). 단, DINOv3는 CLIP과 반대로 원본사진 그대로 넣어야 하는데(스케치화하면 오히려 손해), 이건 논문이 직접 검증한 결과라기보다 이 프로젝트에서 실측으로 발견한 것 -- 방대한 자기지도학습 덕에 도메인 불변적 특징을 이미 학습해서, 스케치화로 정보를 깎기보다 원본 디테일을 살리는 쪽이 유리했다는 게 우리 해석. |

**앙상블 채택 근거**: CLIP은 "의미(semantic)", DINOv3는 "형태(geometric)"라는 서로 다른 축의 특징을 학습하도록 설계됐다는 게 두 논문의 핵심 차별점이므로, 상호보완적일 것이라는 가설을 세웠고 가중치 스윕 실험(§6-2)으로 실측 검증함 — Top-5(80.0%, 135개 기준)·Top-10(80.0%)로 개선됨을 확인.

**시도했으나 채택 안 한 것(FG-SBIR 계열)**: Sketch-Based Image Retrieval 전용 논문들(예: Yu et al. "Sketch Me That Shoe", CVPR 2016; Bhunia et al. "Sketch Less for More", CVPR 2020 계열)은 스케치-사진 쌍으로 직접 학습한 임베딩을 제안하지만, 소량의 손그림 데이터(17장)로는 파인튜닝이 오히려 성능을 악화시켰음(§6 실패 기록) — 대규모 스케치 전용 데이터셋(Sketchy, TU-Berlin 등) 없이는 이런 특화 모델의 이점을 못 살린다는 것이 우리 실험의 결론.

## 8. DINOv3 / S3BIR-DINOv2 / ZSE-SBIR 비교 실험 (2026-09-17)

기존 프로덕션 파이프라인(§4~7, CLIP+DINOv2 앙상블)과는 별개 트랙으로, 스케치→상품 검색에 쓸 수 있는
다른 backbone/논문 모델 3개를 서로 공정 비교했다. 발표 슬라이드에서 "왜 최종적으로 CLIP+DINOv2를
썼는가"를 뒷받침하는 추가 근거로 쓸 수 있음.

**프로토콜(3개 모델 동일)**: `data/hand_sketch_targets/` 하나로 자기완결 -- gallery = 원본 상품
사진 21장, query = 손그림 18개. PiDiNet 스케치화·속성 필터·CLIP 앙상블 등 이 프로젝트만의 파이프라인
트릭은 전혀 적용하지 않고, 각 모델의 공식 pretrained 가중치로 **재학습 없이** 이미지 임베딩만 뽑아
코사인 유사도로 랭킹(§4~7의 프로덕션 파이프라인 수치와는 카탈로그 규모가 달라 직접 비교 불가 --
"이 3개 모델끼리"만 비교하는 용도). 코드는 `analysis/single_model_comparison/<모델명>/`에 모델별로
정리(스크립트 + 공식 repo vendored 코드 + 체크포인트 + 결과), 시각화 포함 전체 과정은
`analysis/single_model_comparison/model-result-1.ipynb`(아래 결과 표가 이 버전 기준).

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

**이후 진행**: 이 3개 모델 중 DINOv3를 실제 프로덕션 파이프라인에 넣어보는 실험은 이후 별도로
진행해서 채택함(§6-2, 2026-09-18) -- 원본사진 그대로 넣어야 한다는 걸 발견한 게 핵심. 나머지
S3BIR-DINOv2/ZSE-SBIR은 프로덕션 파이프라인엔 아직 안 넣어봄.

**result-2(완료, 2026-09-21)**: ZSE-SBIR은 이후 비교에서 제외(파일은 남겨둠, 삭제 안 함)하고
DINOv3/S3BIR-DINOv2 둘만 **전체 카탈로그(6074장) 기준, 원본 이미지만으로** 비교함. 애초 계획은
자동 확장 gallery(76장, 손그림 있는 상품만) 기준 원본 vs `rembg_outline` 전처리 비교도 같이
보는 것이었는데, 아래 두 가지 이유로 **빠짐**:
- rembg 전처리가 이미지당 몇 초씩 걸려 전체 표본에 돌리기엔 오래 걸림
- 76장짜리 gallery는 실제 서비스 규모(6074장)에 비해 표본이 너무 작아 비교로서 의미가 없다고 판단함

데이터/코드도 정리함:
- `data/hand_sketch_targets/`에 중복으로 있던 원본 상품 사진 41장 삭제(전부 `data/ohou_lighting_images/`
  전체 카탈로그에도 동일 pid로 있어서 `find_image()`의 카탈로그 폴백으로 대체됨, 손그림은 그새 73개
  파일로 늘었음 -- 다만 `sketch_48222.jpg`+`.png`처럼 같은 상품을 두 번 그린/스캔한 경우가 있어
  고유 상품 수 기준으론 72개)
- `collect_pids()` 버그 수정: **손그림-상품은 1:1이 아님**(같은 상품을 여러 장 그릴 수 있음)이라는
  전제가 빠져 있었음 -- 예전 코드는 pid로 스케치 파일을 다시 찾는 방식(`find_image(pid, sketch=True)`)
  이라 같은 pid의 스케치가 여러 장이어도 항상 같은 파일(확장자 우선순위상 `.jpg`)만 평가되고 있었음.
  스케치 파일 경로를 직접 들고 다니도록 고쳐서 각 스케치 파일이 독립된 쿼리로 평가되게 함(gallery는
  여전히 상품당 1장). 결과 CSV에 `sketch_file` 컬럼 추가

| 모델 | gallery | query(스케치) | Top-1 | Top-3 | Top-5 | 평균순위 |
|---|---|---|---|---|---|---|
| DINOv3 | 6074장(전체 카탈로그, 원본만) | 72개(전체) | 8.3% | 20.8% | 25.0% | 293.3 |
| S3BIR-DINOv2 | 6074장(전체 카탈로그, 원본만) | 72개(전체) | 9.7% | 16.7% | 22.2% | 333.8 |

전체 결과는 `model-result-2.ipynb` 참고(완성됨, nbconvert로 직접 실행해서 셀 출력도 최신화함).
이 재실행은 리포에 이미 있는 Windows `.venv`(GPU)로 돌림 -- Mac 전용 venv나 HuggingFace 로그인
없이도(DINOv3 가중치가 로컬 캐시에 있으면 `HF_HUB_OFFLINE=1`로) 재현 가능.

Top-1은 S3BIR-DINOv2가 근소하게 높지만 Top-3/Top-5/평균순위는 DINOv3가 더 나아서 이 규모에서는
어느 한쪽이 뚜렷하게 우세하다고 보기 어려움(result-1의 21장 규모에서 DINOv3가 확실히 앞섰던
것과 다른 양상). gallery를 21→6074장으로 키우면 두 모델 다 Top-1이 한 자릿수%대로 떨어짐 --
§1의 프로덕션 파이프라인(6074 기준 Top-1 9.3%)과 비슷한 수준까지 내려와서, "gallery가 커질수록
어려워진다"는 이미 알려진 결론이 이 트랙에서도 재확인됨. 앙상블 없이 단일 모델만으로는 대규모
카탈로그에서 한계가 뚜렷함.

## 9. 향후 개선 방향 (논문 근거)

지금 성능(135개 카탈로그 기준 Top-1 55.0%, Top-5 80.0%, Top-10 80.0% -- §6-2)의 한계를 "왜 아직 이런가"로 설명할 때 근거로 쓸 수 있는 최신 논문 3개. 발표에서 "다음 단계"로 연결하기 좋음. (아래 표는 DINOv2 시절에 작성된 것이라 논문 인용 자체는 유효하지만 수치는 §6-2로 갱신됨)

| 논문 | 해결하는 문제 | FurniSketch에 주는 아이디어 |
|---|---|---|
| **MA-SBIR** (WACV 2024) | Sketch↔Photo modality gap | modality-aware feature / 텍스트 기반 alignment |
| **Sketch-Abstraction** (CVPR 2024) | 사람마다 스케치 추상화 정도가 다름 | abstraction-aware retrieval |
| **SketchFusion** (CVPR 2025) | Foundation model의 스케치 표현 한계 | CLIP+SD feature fusion(무작정 fine-tuning 대신 freeze+주입) |

세 논문 다 "지금 겪고 있는 문제"에 직접 대응됨: modality gap(CLIP+DINOv3로 부분 해결 중), 손그림 추상화 정도 편차(현재 미대응), 임베딩 결합 방식(현재는 고정 가중치 앙상블).

**진짜 가져가야 할 메시지**: SketchFusion의 핵심은 "CLIP+SD가 좋다"가 아니라, **단순 결합이나 전체 파인튜닝보다 freeze된 foundation model + 작은 학습 모듈(adapter/aggregator) + feature injection이 스케치 도메인에서 더 효과적**이었다는 것. 이게 지금 우리가 이미 검증한 것과 정확히 연결됨: `finetune_projection.py`로 CLIP에 작은 projection head(adapter류)를 얹어 real 손그림 섞어 학습시켜봤는데, 표본 17개로는 오버피팅만 나서 오히려 악화됐음(§7 FG-SBIR 실패 기록과 같은 맥락). 즉 SketchFusion이 제안하는 "freeze+작은 모듈" 방향 자체는 맞는데, **표본이 논문 수준(PSC6K 등, photo당 5개 페어 x 1250장 이상)과 너무 차이 나서** 지금 시도하면 같은 실패가 반복될 가능성이 높음 — 손그림 표본이 최소 수십 개 단위로 늘어난 뒤 재시도할 방향으로 남겨둠.

## 10. 알려진 한계 (발표에서 정직하게 짚을 것)

1. 속성 필터탈락 1/20(1964051, 기존엔 153988도 포함 2/17이었으나 `widen_policy=last_step_exception` 수정으로 153988은 해결됨) — 153988은 원본 이미지가 합성 비교샷이라 비율계산 자체가 무의미해진 데이터 문제였고 마지막 widen 단계 조기종료 버그 수정으로 구제됨(순위 10). 1964051은 반대로 가장 좁은 tol에서 조기종료하는 케이스라 같은 방식으론 못 고침 — 시도한 대안(`widen_policy=widest`, `use_soft_ratio`) 모두 전체 성능과 트레이드오프라 미채택, 미해결로 남음. (필터 로직 자체는 DINOv3 교체와 무관하게 그대로임)
2. CLIP 임베딩 공간이 이 카탈로그(비슷한 소형 조명들) 안에서 압축되어 있음(median 유사도 0.81, max 0.95) — 세밀한 구분이 원래 약함. 이게 낮은 정확도의 근본 원인 중 하나로 추정.
3. `feature/more-data`의 690개 CSV에도 배지 이미지 버그 66개 재발 — 크롤러 자체 수정 필요.
4. Selenium 크롤러 미완성 (lazy-load 타이밍).

## 11. 아직 안 한 것 (남은 작업)

- [x] UI 목업(`ui/`) — 완료(2026-09-25), 백엔드 미연동
- [ ] UI ↔ 서버 연동 (서버 구현 후: 검색 API 호출 + 결과 카드 교체 + 실제 상품 이미지 반영)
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
python eval_real_sketches.py   # 정답 있는 실제 손그림 20개 전수 평가 (기본값 = CLIP+DINOv3(원본사진) 앙상블, Top-1 55.0%/Top-5 80.0%/Top-10 80.0%)
                                # 캐시(pipeline_features.npy, dinov3_raw_features.npy 등) 없으면 처음 실행 시 자동 생성, 시간 걸림
python eval_6074_partial.py    # 정제본 5736개 카탈로그 기준(53개 표본, Top-1 9.4%/Top-5 22.6%/Top-10 24.5%). idx6074_dinov3_raw.npy 없으면 build_index_6074.py로 CLIP/비율 인덱스부터 만들고 build_index_6074_dinov3.py로 DINOv3 인덱스 생성(14.8분)
```

`analysis/eval_dinov3.py`는 135 규모 DINOv2 vs DINOv3 단독/앙상블 비교 실험 스크립트(§6-2 근거),
`analysis/build_index_6074_dinov3.py`는 6074 규모 DINOv3 원본사진 인덱스 생성용. **주의**: 아래
§8 팀원 실험에도 같은 이름의 `eval_dinov3.py`가 `analysis/single_model_comparison/dinov3/`에 따로
있는데, 그건 무필터+21개 gallery 비교용으로 완전히 다른 스크립트임(경로로 구분).

§8의 3모델 비교(DINOv3/S3BIR-DINOv2/ZSE-SBIR)는 모델별 폴더로 분리돼 있음(폴더명은
`single_model_comparison` -- §1~7의 프로덕션 파이프라인은 CLIP+DINOv3 **앙상블**인 반면, 여기는
각 모델을 앙상블 없이 단독으로만 비교하는 트랙이라는 뜻으로 명명). 원래(2026-09-17) 팀원이 Mac
Intel 전용 별도 venv(torch 2.2.2 고정)에서 시작했지만, Mac 전용 제약은 아님 -- 2026-09-21
result-2 재실행은 리포 루트의 Windows `.venv`(GPU)로 그대로 돌아감(DINOv3는 HuggingFace 게이트
모델이라 가중치가 로컬 캐시에 없으면 최초 1회 `hf auth login` 필요, 캐시된 뒤로는
`HF_HUB_OFFLINE=1`로 로그인 없이도 실행 가능). 즉 특정 OS/venv에 종속되지 않고 일반적인 Python
환경(torch+transformers+rembg)이면 어디서든 재현 가능:

```bash
source .venv/bin/activate
cd analysis/single_model_comparison/dinov3        && python eval_dinov3.py         # HF 게이트 모델, hf auth login 필요
cd ../s3bir_dinov2 && python eval_s3bir_dinov2.py                 # 체크포인트 없으면 자동 다운로드(339MB)
cd ../zse_sbir     && python eval_zse_sbir.py                     # 체크포인트는 수동 배치 필요(single_model_comparison/zse_sbir/checkpoints/, Google Drive 390MB)
```

각 스크립트는 `--preprocess rembg_outline`(배경제거+외곽선) 또는 `--preprocess rembg_crop_outline`
(+ rembg 알파 마스크 기반 자동 크롭, 하드코딩 좌표 없음)로 gallery 전처리를 켤 수 있음 --
`analysis/single_model_comparison/_preprocess.py` 참고. 세 모델 다 원본보다 개선됐고 크롭 효과는
모델마다 갈림(DINOv3는 크롭까지 하는 게 최선, ZSE-SBIR은 크롭 없이 외곽선만이 최선).

세 결과 비교/시각화는 `analysis/single_model_comparison/model-result-1.ipynb` 참고(gallery 21장
기준, 위 결과 표와 동일). 2모델(ZSE-SBIR 제외) 확장판(전체 카탈로그 6074장, 원본만)은
`model-result-2.ipynb` -- 자세한 내용은 §8의 "result-2" 항목 참고.
