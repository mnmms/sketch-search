# ui/ — '그림으로 찾기' 프런트 목업

오늘의집 홈 화면 + 서브메뉴(3D인테리어 옆) **그림으로 찾기** → 모달(직접 그리기 / 이미지 업로드 / 결과 카드).
프레임워크·빌드 도구 없는 정적 페이지(`index.html`, `style.css`, `app.js`).

## 상태
- **서버/아키텍처는 팀원이 세팅 중**이고, 완료되면 그 위에 이 UI를 적용할 예정이다.
- 그래서 이 UI는 **백엔드에 연동돼 있지 않고**(검색은 `searchApi` 목업), API 경로/스키마도 가정하지 않았다.
- 상품 카드는 목업 데이터, 히어로/상품 이미지는 placeholder(그라데이션·아이콘)다.

## 로컬 확인
```bash
python -m http.server 5173 --directory ui
```
→ http://localhost:5173 (데스크톱 전용, min-width 1240px)

## 서버 연동 시 바꿀 곳 (`app.js`)
| 위치 | 현재 | 연동 시 |
|---|---|---|
| `searchApi(detail)` | 1.6초 지연 후 목업 상품 6개를 돌려주는 가짜 API | `fetch`로 교체. `detail = {queryType, image}` (그리기=캔버스 PNG dataURL, 업로드=`File`) |
| 응답 필드 | `name, price, rating, sim(0~1)` + 임시 썸네일(`a,b,kind`) | 실제 응답의 상품명/가격/평점/유사도/`image_url`로 `renderProducts()` 수정 |
| `sketch:search` 이벤트 | 검색 클릭 시 `document`에 발생(외부 훅) | 필요 없으면 제거 |

## 검색 상태 UI
"검색하기" 클릭 → 결과 영역 `data-state`가 아래 순서로 바뀐다 (`setState()`).
`idle`(**검색 전: 전체 상품 목록**, 유사도 없음) → `loading`(버튼 "검색 중..."+스피너, 스켈레톤 카드 6개) → `done`(**검색 결과** 카드+개수+유사도 배지) / `empty`(결과 없음 안내) / `error`(실패 안내+다시 시도).
- 중복 클릭은 버튼 비활성으로 막고, 늦게 도착한 이전 응답은 무시한다(`reqId`).
- 목업 상태 확인: 주소 뒤에 `?mock=empty`, `?mock=error` 를 붙인다.
- CSS/JS 수정 시 `index.html`의 `?v=` 숫자를 올려 캐시를 우회한다.

참고: 쿼리 종류에 따라 전처리가 다르다 — 손그림은 `query_type="sketch"`, 업로드한 사진/아이콘은 `"photo"`
(`analysis/pipeline.py`, HANDOFF.md §0-5). 탭(그리기/업로드)에 따라 이 값을 나눠 보내면 된다.

## 프리셋 (임시)
"검색 예시" 영역의 이미지 썸네일 = 프리셋(클릭 없이 바로 보임). `presets/presets.js`의 `window.PRESETS` 목록으로 만들고, 클릭하면 `presets/*.svg` 예시 스케치를 캔버스에 로드한다(이어 그리기 가능).
- 현재 **장스탠드/단스탠드만 활성(`enabled: true`)**, 펜던트·천장등·무드등은 비활성(회색, 클릭 불가). 벽등도 목록에 있으나 비활성. 목록이 넘치면 **좌우 스크롤**(화살표/휠/스와이프)된다. 지원 범위가 늘면 `enabled`만 바꾼다.
- 프리셋 영역 위의 **빨간 글씨는 협업자 안내용 임시 표시**다(`index.html`의 `.dev-note`, 확정 후 삭제).
- **SVG는 레이아웃 확인용 임의 도형**이며 실제 검색 성능은 검증 전이다. 프리셋은 선 스케치이므로 검색 시 `query_type="sketch"`(PiDiNet 미적용) 경로를 탄다.

## 파일
- `index.html` 마크업 / `style.css` 스타일 / `app.js` 모달·캔버스(펜·지우개·색·굵기·undo/redo·지우기)·업로드·결과 카드
- `../.claude/launch.json`의 `ui` 항목은 미리보기 서버용(팀원 세팅과 충돌하면 삭제해도 됨)
