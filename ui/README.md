# ui/ — '그림으로 찾기' 프런트 목업

오늘의집 홈 화면 + 서브메뉴(3D인테리어 옆) **그림으로 찾기** → 모달(직접 그리기 / 이미지 업로드 / 결과 카드).
프레임워크·빌드 도구 없는 정적 페이지(`index.html`, `style.css`, `app.js`).

## 상태
- 검색은 `backend/` API(FastAPI + pgmq 워커)에 연동돼 있다. 흐름은 아래 "서버 연동" 참고.
- **인증은 임시 처리**다. 로그인 UI가 없어서 Supabase access token을 localStorage에 직접 넣어 쓴다(로그인은 추후 구현).
- 검색 전 상품 목록은 여전히 목업이다. 서버에 공개 상품 목록 API가 없고, `GET /products`는 판매자 본인 상품 전용이다.
- 상품 이미지는 placeholder(그라데이션·아이콘)다. 검색 결과에는 private 버킷 경로(`storage_path`)만 있고, 브라우저에서 바로 쓸 수 있는 이미지 URL은 없다.

## 로컬 확인
```bash
python -m http.server 5173 --directory ui
```
→ http://127.0.0.1:5173 (데스크톱 전용, min-width 1240px)

- 서버 없이 UI만 볼 때: 주소 뒤에 `?mock=done` / `?mock=empty` / `?mock=error`
- 실제 서버로 검색할 때: `backend/`를 띄운 뒤(`backend/README.md`) 브라우저 콘솔에서 토큰을 넣는다.
  ```js
  localStorage.setItem("furnisketch_token", "<Supabase access_token>")
  ```
  서버 주소는 `app.js`의 `API_BASE`(기본값 `http://127.0.0.1:8000`)에서 바꾼다.

## 서버 연동 (`app.js`의 `searchApi`)
1. `POST /jobs?job_type=sketch_search`: multipart `file`, `Authorization: Bearer <token>` → `{job_id}`
2. `GET /jobs/{job_id}`를 1초 간격으로 폴링(최대 60초) → `status`: `pending` → `processing` → `done` | `failed`
3. `done`이면 `result.matches[]`(`id, name, price, storage_path, clip_sim, dino_sim, score`)를 카드로 렌더링한다. `failed`나 시간 초과면 오류 상태가 된다.

- 그리기 탭은 캔버스를 **흰 배경에 합성한 PNG**로 보낸다. 캔버스 배경이 투명이라 그대로 보내면, 서버 정규화(흑백 변환 → Otsu)에서 배경이 검정으로 바뀐다.
- 업로드 탭은 선택한 파일을 그대로 보낸다. 서버는 jpeg/png/webp와 10MB 이하만 받는다.
- 카드의 유사도 배지는 `score`(CLIP 0.3 + DINOv3 0.7 가중합)를 %로 표시한 것이다. 확률이 아니라 상대 순위용 점수다.
- 손그림/사진 구분(`query_type`)은 보내지 않는다. 현재 API에 해당 파라미터가 없고, 서버는 모든 입력을 손그림 경로(Otsu 정규화)로 처리한다.

## 검색 상태 UI
"검색하기" 클릭 → 결과 영역 `data-state`가 아래 순서로 바뀐다 (`setState()`).
`idle`(**검색 전: 전체 상품 목록**, 유사도 없음) → `loading`(버튼 "검색 중..."+스피너, 스켈레톤 카드 6개, job 폴링 중) → `done`(**검색 결과** 카드+개수+유사도 배지) / `empty`(결과 없음 안내) / `error`(실패 안내+다시 시도).
- 중복 클릭은 버튼 비활성으로 막는다. 이전 요청은 응답을 무시하고 폴링도 멈춘다(`reqId`).
- 실패 원인(401, CORS, 시간 초과 등)은 화면에는 안 나오고 브라우저 콘솔(`검색 실패:`)에 찍힌다.
- CSS/JS 수정 시 `index.html`의 `?v=` 숫자를 올려 캐시를 우회한다.

## 프리셋 (임시)
"검색 예시" 영역의 이미지 썸네일 = 프리셋(클릭 없이 바로 보임). `presets/presets.js`의 `window.PRESETS` 목록으로 만들고, 클릭하면 `presets/*.svg` 예시 스케치를 캔버스에 로드한다(이어 그리기 가능).
- 현재 **장스탠드/단스탠드만 활성(`enabled: true`)**, 펜던트·천장등·무드등은 비활성(회색, 클릭 불가). 벽등도 목록에 있으나 비활성. 목록이 넘치면 **좌우 스크롤**(화살표/휠/스와이프)된다. 지원 범위가 늘면 `enabled`만 바꾼다.
- 프리셋 영역 위의 **빨간 글씨는 협업자 안내용 임시 표시**다(`index.html`의 `.dev-note`, 확정 후 삭제).
- **SVG는 레이아웃 확인용 임의 도형**이며 실제 검색 성능은 검증 전이다. 프리셋은 선 스케치이므로 검색 시 `query_type="sketch"`(PiDiNet 미적용) 경로를 탄다.

## 모달 제목 영역
협업자 피드백("모달이어도 제목 형태가 딱 들어갔으면")에 따라 헤더를 분리된 바(band)로 구성했다: 옅은 파란 배경 + 하단 구분선(`.modal-head`), 원형 색 배지 아이콘(`.head-badge`), 제목(굵게)+통합 부제 한 줄, 닫기 버튼은 헤더 세로 중앙 정렬. 본문(`.modal-body`, 결과 영역)은 `.modal-content`로 감싸 헤더와 분리했다.

## 파일
- `index.html` 마크업 / `style.css` 스타일 / `app.js` 모달·캔버스(펜·지우개·색·굵기·undo/redo·지우기)·업로드·결과 카드
- `../.claude/launch.json`의 `ui` 항목은 미리보기 서버용(다른 서버 설정과 충돌하면 삭제해도 됨)
