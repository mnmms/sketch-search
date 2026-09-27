오늘의집 데이터 수집 작업을 진행한다.

## 0. 먼저 현재 상태 확인

다음을 실행해서 현재 수치를 파악한다 (아래 예시 숫자는 참고용, 실제 실행 결과를 써야 함):
- `data/ohou_lighting_products.csv` 행 수 (헤더 제외)
- `data/ohou_lighting_images/` 파일 개수
- 둘이 다르면 orphan row(이미지 없는 CSV 행) 존재 가능성 — 사용자에게 알림

CSV 컬럼: `product_id,name,brand,price,link,image_url,image_path` / CRLF 줄바꿈 / UTF-8 BOM

## 1. 수집 스크립트

`analysis/ohou_browser_collect/`에 브라우저 콘솔용 자동 수집 스크립트가 있다. 사용자가 스크립트가 필요하다고 하면 용도에 맞는 파일을 읽어서 그대로 보여준다:
- `category_collect.js` — 카테고리 페이지 전용 (붙여넣으면 바로 자동 스크롤+수집)
- `search_collect.js` — 검색어 기준, 여러 키워드 연속 수집 (`ohouSearchCollect([...])` 호출 필요)

사용법은 각 파일 상단 주석 참고.

## 2. JSON 업로드 시 처리 방식

사용자가 그 스크립트로 생성된 `ohou_products_*.json`(배열: product_id/name/brand/price/link/image_url)을 업로드하면 다음을 수행한다:

1. image_url이 있는 항목만 CSV 반영 대상으로 추림. **없는 항목은 버리지 말고 `data/ohou_pending_review.json`에 추가한다** (배열, 각 항목은 `{product_id, name, brand, price, link, reason, query?}` — `reason`은 `no_image_url`/`missing_price`/`missing_brand` 등, `query`는 검색어 기반 수집(search_collect.js)일 때만 채움). 기존 pending 항목과 product_id 중복 금지.
2. 기존 CSV의 product_id 목록과 대조해서 이미 있는 건 건너뜀 (product_id는 오늘의집 고유 상품번호라 겹치면 100% 같은 상품). pending 파일에 이미 있는 product_id도 중복 추가하지 않는다.
3. 신규 항목만 node의 https 모듈로 이미지 다운로드 (User-Agent 헤더 필수. 이미지 도메인이 `prs.ohousecdn.com` 또는 `image.ohousecdn.com` 둘 다 있을 수 있으니 JSON에 있는 image_url을 그대로 사용, 도메인을 임의로 재구성하지 말 것)
4. `data/ohou_lighting_images/{product_id}.jpg`로 저장
5. CSV에 새 줄 추가 (이름에 쉼표 있으면 큰따옴표로 감싸기, CRLF로)
6. 배치 끝나면 반드시 검증:
   - 다운로드한 이미지 파일이 실제로 존재하고 크기가 정상(500바이트 이상)인지
   - CSV의 product_id 컬럼에 중복이 없는지 (`uniq -d`)
   - CSV 줄 수 - 1(헤더) == 이미지 파일 개수인지
   - `data/ohou_pending_review.json`도 product_id 중복 없는지 확인
7. 결과를 "수집 몇 건 / 중복 제거 후 신규 몇 개 / 이미지 있어서 CSV 추가 몇 개 / 이미지 없어서 pending 추가 몇 개"로 요약해서 보고
8. 작업 끝나면 CSV, 이미지, pending 파일, (수정했다면) 이 스킬 파일까지 커밋한다. 커밋 메시지에 CSV 추가 건수와 pending 추가 건수를 구분해서 적는다.

## 참고

- 여러 JSON 파일이 한 번에 올라오면, 배치 내에서도 product_id로 먼저 합치고(중복이면 이미지 있는 쪽 우선) 그다음 CSV와 대조한다.
- 이미지 다운로드 개수가 많으면(수백~수천 개) 백그라운드로 실행하고 완료 알림을 기다린다.
- 대용량 이미지 다운로드는 요청 사이에 약간의 지연(200ms 정도)을 둔다.
