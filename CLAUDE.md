# FurniSketch 작업 규칙

손그림 스케치로 오늘의집 조명 상품을 찾는 스케치 기반 이미지 검색(SBIR) 프로젝트다. 문서 지도:

- `EXPERIMENTS.md`: 실험 전체를 시간순으로 정리한 문서. **실험 조건표**(필터, 원본사진 섞기, 어댑터, 배경 제거, 카탈로그·표본 크기와 확인 수준)가 들어 있다.
- `ARCHITECTURE.md`: 서비스 구조 요약
- `HANDOFF.md`: 9/18까지의 인계 기록 (역사적 기록, 최신 기본값과 다를 수 있음)
- `docs/superpowers/specs/2026-09-14-inference-architecture-design.md`: 설계와 초기 실험 로그

## 실험 결과를 다룰 때 지킬 것

### 1. 실험 조건은 코드로 확인하고 말한다

- "그 실험엔 X가 켜져/꺼져 있었다"고 말하기 전에, 그 결과를 만든 **점수 계산 코드를 직접 읽는다**.
  - 예: 스탠드 분석은 `analysis/stand_sketch_to_product_search_analysis/analyze_stand.py`의 `score_all()`
- 필터, 원본사진 섞기, CLIP 어댑터, 배경 제거, 카테고리 좁힘은 **요소마다 따로** 확인한다. 하나를 확인했다고 나머지를 묶어서 말하지 않는다.
- 레포에서 확인할 수 없으면 짐작으로 채우지 말고 **"문서 기준"** 또는 **"확인 안 됨"**이라고 밝힌다.
  - `analysis/eval_*.py`, `analysis/finetune_*.py`, `analysis/single_model_comparison/*/eval_*.py`는 원래 `.gitignore`로 로컬 전용이었다. 2026-10-03에 ignore를 풀었지만, 커밋되기 전까지는 레포에 없다(9/16 이전 버전 일부만 git 히스토리 `6df0e8a`에 있음). 레포에 올라온 스크립트는 코드로 확인한다.
  - 이 스크립트들로 낸 수치는 문서 서술과 당시 `pipeline.py` 기본값(`git show <커밋>:analysis/pipeline.py`)으로만 추정할 수 있다. 스크립트가 기본값을 덮어썼을 수 있다.
- README의 요약 문장("파이프라인 코드는 바꾸지 않고…" 등)이나 폴더 성격만 보고 조건을 추론하지 않는다.

### 2. 새 실험을 제안하기 전에 기존 결과부터 찾는다

- `EXPERIMENTS.md`의 조건표와 아래 위치에서 같은 비교가 이미 있는지 확인한다.
  - `analysis/**/out/` (요약 txt/csv)
  - 노트북 셀 출력
- 결과 표의 **행 이름이 곧 실험 설계**다. 숫자만 뽑아 쓰지 말고, 어떤 구성끼리 비교한 표인지 읽는다.
- 이미 있으면 그 결과를 인용하고, 정말 빠진 조건만 새 실험으로 제안한다.

### 3. 서로 다른 단계의 수치를 직접 비교하지 않는다

- 카탈로그 크기(135 / 2,375 / 5,736~6,074 / 9,758)와 손그림 표본 수가 단계마다 다르다. 같은 표 안의 행끼리만 비교한다.
- 이름이 같아도 처리가 다를 수 있다.
  - 예: "배경 제거"는 9단계(배경 제거 + Canny 외곽선)와 14단계(배경 제거 + 크롭 사진)가 다르다.

### 4. 틀렸으면 정확히 정정한다

- 어느 문장의 어느 부분이 틀렸는지 짚는다. 넓게 "틀렸다"고 뭉뚱그리면 맞았던 부분까지 지우게 된다.

### 5. 실험을 추가하거나 기본값을 바꾸면 문서도 갱신한다

- `EXPERIMENTS.md`에 본문 단계와 **조건표 행**을 함께 추가한다. 확인 수준도 표시한다.
- 기본값이 바뀌면 `ARCHITECTURE.md`와 `backend/README.md`의 해당 서술도 맞춘다.

## 현재 검색 기본값 (2026-10-03)

| 항목 | 값 | 위치 |
|---|---|---|
| 앙상블 | CLIP 0.3 (PiDiNet 갤러리 + 원본사진 20% 섞기) : DINOv3 0.7 (원본 사진 갤러리) | `analysis/pipeline.py` |
| 비율 속성 필터 | 꺼짐 | analysis: `DEFAULT_USE_ATTRIBUTE_FILTER`, 백엔드: `backend/worker/pipeline.py`의 `USE_RATIO_FILTER` |
| 손그림 쿼리 전처리 | Otsu 이진화 + 선 굵기 정규화 (`query_type="sketch"`) | `analysis/pipeline.py` |
| 백엔드 CLIP 쿼리 어댑터 | 켜짐 (장/단스탠드로만 학습됨) | `backend/worker/model_loader.py` |
| 백엔드 원본사진 섞기 | 없음 (analysis와 다름) | `backend/README.md` 알려진 한계 |
