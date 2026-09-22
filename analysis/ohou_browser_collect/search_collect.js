// 오늘의집 "검색어" 기준 자동 수집 스크립트 (여러 키워드를 연속으로 수집).
//
// 서버에 새로 접속하는 크롤러가 아니라, 이미 열려 있는 브라우저 탭의 DOM을 읽고
// 스크롤/페이지 이동만 자동으로 눌러주는 스크립트다. 카테고리 페이지 하나만
// 수집하면 되는 경우는 이 폴더의 category_collect.js를 쓴다(더 단순함).
//
// ── 사용법 ────────────────────────────────────────────────────────────────
//   1. 먼저 검색어 하나로 직접 검색해서 "상품 결과가 보이는 페이지"를 연다
//      (이 페이지의 URL 형태를 그대로 재사용하므로 이 단계가 중요)
//   2. F12 > Console 에 이 파일 전체를 붙여넣고 Enter
//      → 바로 시작하지 않고 대기한다
//   3. 수집할 키워드 목록을 넘긴다:
//        ohouSearchCollect(['플로어 조명', '펜던트 조명', '벽등'])
//        ohouSearchCollect(['플로어 조명', '펜던트 조명'], { targetPerKeyword: 200 })
//      키워드마다 끝까지 스크롤한 뒤 다음 키워드로 자동 이동한다.
//
//   stopOhouCollect()  : 즉시 종료하고 지금까지 모은 것 JSON으로 다운로드
//   resetOhouCollect() : 저장된 진행상황(localStorage) 초기화
//   ohouDiag()         : 현재 페이지에서 뭐가 잡히는지 진단 출력 (0개일 때 확인용)
//   중간에 새로고침해도 진행상황이 남아있어 다시 붙여넣으면 이어서 수집한다.
(function () {
  const SEARCH_PARAM_KEYS = ['query', 'q', 'keyword'];
  const url = new URL(location.href);
  const searchParamKey = SEARCH_PARAM_KEYS.find((k) => url.searchParams.has(k)) || 'query';

  // 검색 모드는 키워드가 바뀌어도 결과를 한 곳에 누적해야 하므로 키를 고정한다.
  const STORAGE_KEY = 'ohou_collect_state::search';

  let results = new Map();
  let timer = null;
  let finished = false;
  let queue = [];
  let queueIndex = 0;
  let targetPerKeyword = Infinity;
  let currentQuery = url.searchParams.get(searchParamKey) || '';
  let graceTicks = 0; // 페이지 전환 직후 바닥 판정을 잠시 무시

  let resumedScrollY = 0;
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null');
    if (saved && Array.isArray(saved.items)) {
      saved.items.forEach((p) => results.set(p.product_id, p));
      resumedScrollY = saved.scrollY || 0;
      if (Array.isArray(saved.queue)) {
        queue = saved.queue;
        queueIndex = saved.queueIndex || 0;
        targetPerKeyword = saved.targetPerKeyword || Infinity;
      }
      console.log(
        `[ohou-search-collect] resumed ${results.size} previously collected items` +
          (queue.length ? `, keyword ${queueIndex + 1}/${queue.length}` : '')
      );
    }
  } catch (e) {
    console.warn('[ohou-search-collect] could not restore previous state', e);
  }

  function saveState() {
    try {
      localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({
          items: Array.from(results.values()),
          scrollY: window.scrollY,
          queue,
          queueIndex,
          targetPerKeyword: targetPerKeyword === Infinity ? null : targetPerKeyword,
        })
      );
    } catch (e) {
      console.warn('[ohou-search-collect] could not save state', e);
    }
  }

  // ── 카드 파싱 (category_collect.js와 동일 로직) ────────────────────────
  // 카테고리 페이지와 검색 결과 페이지는 마크업이 다르다(article/.product-name 이
  // 없을 수 있고 링크도 /goods/ 대신 /productions/ 형태). 특정 클래스명에 기대지 않고
  // "상품 링크 → 가장 가까운 카드 컨테이너 → 그 안의 텍스트/이미지" 순으로 훑는다.
  const LINK_SELECTOR =
    'a[href*="/goods/"], a[href*="/productions/"], a[href*="/store/product/"]';
  const ID_RE = /\/(?:goods|productions|product)\/(\d+)/;

  function findCard(a) {
    let el = a;
    let fallback = null;
    for (let i = 0; i < 6 && el && el !== document.body; i++) {
      if (el.tagName === 'ARTICLE' || el.tagName === 'LI') return el;
      if (!fallback && el.querySelector && el.querySelector('img') && el.textContent.trim().length > 5) {
        fallback = el;
      }
      el = el.parentElement;
    }
    return fallback || a.parentElement || a;
  }

  function cleanText(s) {
    return (s || '').replace(/\s+/g, ' ').trim();
  }

  // 실제 검색 결과 DOM(개발자도구로 확인)은 emotion CSS-in-JS라 클래스명이 전부
  // "css-o773ax" 같은 해시값이고 product-name/brand 같은 의미 있는 클래스가 없다.
  // 그래서 클래스명이 아니라 "카드 안의 각 줄 텍스트 중 가격/할인율/배송뱃지가
  // 아닌 것" 기준으로 이름·브랜드를 가른다. data-ds-component 속성이 있으면
  // (디자인시스템 QA 훅으로 보임) 그걸 최우선으로 쓴다.
  function isNoiseLine(t) {
    if (!t) return true;
    if (/^\d+%$/.test(t)) return true; // 할인율
    if (/원\s*$/.test(t)) return true; // 가격
    if (/리뷰/.test(t)) return true; // 리뷰 수
    if (/^★?[\d.]+$/.test(t)) return true; // 평점
    if (/까지\s*결제/.test(t)) return true; // "평일 12:00까지 결제시"
    if (/^(오늘출발|무료배송|로켓배송|새벽배송|품절|반품무료|무이자할부)$/.test(t)) return true;
    return false;
  }

  function cardLines(card) {
    // 줄바꿈을 먼저 기준으로 나눈 뒤에 각 줄을 다듬어야 한다. cleanText를 먼저
    // 적용하면 줄바꿈이 공백으로 뭉개져 카드 전체가 한 줄이 되어버린다.
    return (card.innerText || '')
      .split(/\n+/)
      .map(cleanText)
      .filter(Boolean);
  }

  function pickName(card) {
    const hook = card.querySelector(
      '[data-ds-component*="name" i], .product-name, [class*="product-name" i]'
    );
    if (hook && cleanText(hook.textContent)) return cleanText(hook.textContent);

    const lines = cardLines(card).filter((t) => !isNoiseLine(t));
    if (lines.length) return lines.sort((a, b) => b.length - a.length)[0];

    const img = card.querySelector('img[alt]');
    const alt = cleanText(img && img.alt);
    if (alt && !/^(썸네일|thumbnail|이미지|image)$/i.test(alt)) return alt;
    return '';
  }

  function pickBrand(card) {
    const hook = card.querySelector(
      '[data-ds-component*="brand" i], .product-brand, [class*="product-brand" i]'
    );
    if (hook) return cleanText(hook.textContent);

    // 이름으로 뽑힌 줄을 제외한, 남은 줄 중 짧은(=브랜드다운) 첫 줄
    const name = pickName(card);
    const cand = cardLines(card)
      .filter((t) => !isNoiseLine(t) && t !== name && t.length <= 20)
      .find(() => true);
    return cand || '';
  }

  function pickPrice(card) {
    const hook = card.querySelector('[data-ds-component*="price" i], .price, [class*="price" i]');
    if (hook) {
      const nums = hook.textContent.match(/[\d,]{3,}/g);
      if (nums && nums.length) return nums[nums.length - 1].replace(/,/g, '');
    }
    // "30% 12,900원" 처럼 할인율이 앞에 붙으므로 '원'이 붙은 금액을 찾는다.
    const won = (card.innerText || '').match(/([\d,]{3,})\s*원/);
    return won ? won[1].replace(/,/g, '') : '';
  }

  function pickImage(card) {
    // 상품 썸네일만 uploads/productions 경로를 쓴다. img 태그의 src/srcset뿐 아니라
    // background-image 스타일로 넣는 경우도 있어 카드 안쪽 HTML 전체를 정규식으로 훑는다.
    // 배지/아이콘을 상품 사진으로 잘못 받으면 데이터셋이 오염되므로, 못 찾으면
    // 빈 값(=보류 항목)으로 둔다. (레이지로딩 때문에 카드가 화면에 막 들어온 직후엔
    // 아직 못 찾을 수 있다 — extract()가 이후 스크롤에서 다시 채운다)
    const m = (card.innerHTML || '').match(
      /https:\/\/[\w.-]*ohousecdn\.com\/[^\s"'()]*uploads\/productions\/[^\s"'()]+?\.(?:png|jpe?g|webp)/i
    );
    if (!m) return '';
    return m[0].split('?')[0] + '?w=768&h=768&c=c&q=50';
  }

  function extract() {
    document.querySelectorAll(LINK_SELECTOR).forEach((a) => {
      const m = (a.href || '').match(ID_RE);
      if (!m) return;
      const id = m[1];

      const card = findCard(a);
      if (!card) return;

      const name = pickName(card);
      if (!name) return;

      const image_url = pickImage(card);

      const existing = results.get(id);
      if (!existing || (!existing.image_url && image_url)) {
        results.set(id, {
          product_id: id,
          name,
          brand: pickBrand(card),
          price: pickPrice(card),
          link: `https://store.ohou.se/goods/${id}`,
          image_url,
          query: currentQuery,
        });
      }
    });
    saveState();
  }

  // ── 진단 ────────────────────────────────────────────────────────────────
  window.ohouDiag = function () {
    const links = document.querySelectorAll(LINK_SELECTOR);
    console.log('[ohou-diag] 상품 링크 수:', links.length);
    if (!links.length) {
      const all = Array.from(document.querySelectorAll('a[href]'))
        .map((a) => a.getAttribute('href'))
        .filter((h) => h && h.startsWith('/'));
      const shapes = {};
      all.forEach((h) => {
        const key = h.split('?')[0].replace(/\d+/g, '<num>');
        shapes[key] = (shapes[key] || 0) + 1;
      });
      console.log(
        '[ohou-diag] 상품 링크를 못 찾음. 이 페이지의 링크 형태 상위 15개:',
        Object.entries(shapes).sort((a, b) => b[1] - a[1]).slice(0, 15)
      );
      return;
    }
    const a = links[0];
    const card = findCard(a);
    console.log('[ohou-diag] 첫 카드', {
      href: a.href,
      card: card && card.tagName + '.' + (card.className || ''),
      name: pickName(card),
      brand: pickBrand(card),
      price: pickPrice(card),
      image_url: pickImage(card),
    });
  };

  // ── 종료 / 다운로드 ─────────────────────────────────────────────────────
  function finish() {
    if (finished) return;
    finished = true;
    if (timer) clearInterval(timer);
    setTimeout(() => {
      extract();
      const arr = Array.from(results.values());
      const blob = new Blob([JSON.stringify(arr, null, 2)], { type: 'application/json' });
      const href = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = href;
      link.download = `ohou_products_${Date.now()}.json`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      const withImg = arr.filter((p) => p.image_url).length;
      console.log(
        `[ohou-search-collect] done. total unique products: ${arr.length} (이미지 있음 ${withImg}, 없음 ${arr.length - withImg})`
      );
      console.log('[ohou-search-collect] progress kept in localStorage — re-run the script later to resume.');
    }, 1800);
  }

  window.stopOhouCollect = finish;
  window.resetOhouCollect = function () {
    localStorage.removeItem(STORAGE_KEY);
    console.log('[ohou-search-collect] checkpoint cleared. Reload and re-run to start fresh.');
  };

  // ── 키워드 이동 ─────────────────────────────────────────────────────────
  function searchUrlFor(keyword) {
    const u = new URL(location.href);
    u.searchParams.set(searchParamKey, keyword);
    return u.pathname + u.search;
  }

  // Next.js SPA 라우터로 이동하면 페이지가 리로드되지 않아 이 스크립트가 살아남는다.
  // 라우터를 못 잡으면 전체 이동이라 스크립트가 죽으므로, 사용자에게 재붙여넣기를 안내한다.
  function navigate(keyword) {
    const target = searchUrlFor(keyword);
    currentQuery = keyword;
    saveState();
    const router = window.next && window.next.router;
    if (router && typeof router.push === 'function') {
      router.push(target);
      window.scrollTo(0, 0);
      graceTicks = 3;
      return true;
    }
    console.warn(
      '[ohou-search-collect] SPA 라우터를 못 찾아 페이지를 새로 엽니다. ' +
        '로드된 뒤 이 스크립트를 다시 붙여넣으면 이어서 진행됩니다.'
    );
    location.href = target;
    return false;
  }

  function nextKeyword() {
    queueIndex++;
    saveState();
    if (queueIndex >= queue.length) {
      console.log('[ohou-search-collect] 모든 키워드 완료');
      finish();
      return;
    }
    const kw = queue[queueIndex];
    console.log(`[ohou-search-collect] → 키워드 ${queueIndex + 1}/${queue.length}: "${kw}"`);
    navigate(kw);
  }

  // ── 스크롤 루프 ─────────────────────────────────────────────────────────
  // 검색 결과 페이지는 카테고리 페이지보다 다음 페이지 로딩이 느릴 수 있다(스크롤 후
  // 비동기 fetch 딜레이). document.body.scrollHeight만 보고 "바닥"이라고 바로
  // 판단하면 아직 로딩 중인 콘텐츠를 다 못 기다리고 카테고리 방식보다 훨씬
  // 일찍(적은 개수에서) 끝나버려서, 키워드마다
  // 몇 개씩만 모이고 사용자가 ohouSearchCollect()를 여러 번 다시 호출해야 하는
  // 문제가 있었다(그때마다 이전 결과 + 조금 더 얹히는 식으로 누적되어 카테고리처럼
  // "한 번 실행에 끝까지 스크롤하며 누적"되는 것과 다르게 동작함).
  // 그래서 바닥에 닿아도 새 상품이 더 안 잡히는 상태가 STALL_LIMIT틱만큼
  // 연속으로 이어질 때만 "이 키워드는 끝났다"고 판단한다(카테고리와 동일하게
  // 계속 스크롤하며 누적하되, 검색 결과 페이지의 로딩 지연만 추가로 견뎌줌).
  let scrolls = 0;
  const maxScrolls = 400;
  const waitMs = 1800;
  const STALL_LIMIT = 5; // 새 항목이 안 늘어도 이만큼은 더 기다렸다가 다음 키워드로 넘어감
  let countAtKeywordStart = 0;
  let stallTicks = 0;

  function startLoop() {
    if (timer) return;
    countAtKeywordStart = results.size;
    stallTicks = 0;
    timer = setInterval(() => {
      const sizeBefore = results.size;
      extract();
      window.scrollBy(0, Math.round(window.innerHeight * 0.85));
      scrolls++;

      if (graceTicks > 0) {
        graceTicks--;
        countAtKeywordStart = results.size;
        stallTicks = 0;
        return;
      }

      const grew = results.size > sizeBefore;
      const atBottom = window.innerHeight + window.scrollY >= document.body.scrollHeight - 10;
      const hitTarget = results.size - countAtKeywordStart >= targetPerKeyword;

      if (grew) stallTicks = 0;
      else if (atBottom) stallTicks++;

      const stalled = atBottom && stallTicks >= STALL_LIMIT;

      if (stalled || hitTarget) {
        if (queue.length && queueIndex < queue.length - 1) {
          countAtKeywordStart = results.size;
          scrolls = 0;
          stallTicks = 0;
          nextKeyword();
          return;
        }
        finish();
        return;
      }
      if (scrolls >= maxScrolls) finish();
    }, waitMs);
  }

  window.ohouSearchCollect = function (keywords, opts) {
    if (!Array.isArray(keywords) || !keywords.length) {
      console.error("[ohou-search-collect] 사용법: ohouSearchCollect(['플로어 조명', '펜던트 조명'])");
      return;
    }
    queue = keywords;
    queueIndex = 0;
    targetPerKeyword = (opts && opts.targetPerKeyword) || Infinity;
    finished = false;
    console.log(`[ohou-search-collect] 검색어 ${keywords.length}개 수집 시작: "${keywords[0]}"`);
    navigate(keywords[0]);
    startLoop();
  };

  console.log(
    '[ohou-search-collect] 로드됨. 키워드 목록을 넘겨 시작하세요:\n' +
      "  ohouSearchCollect(['플로어 조명', '펜던트 조명', '벽등'])\n" +
      '  잡히는 게 없으면 ohouDiag() 로 진단'
  );
  if (queue.length) {
    // 전체 리로드로 끊겼던 키워드 수집 재개
    currentQuery = queue[queueIndex];
    console.log(`[ohou-search-collect] 키워드 ${queueIndex + 1}/${queue.length} "${currentQuery}" 이어서 수집`);
    startLoop();
  } else if (resumedScrollY > 0) {
    window.scrollTo(0, resumedScrollY);
  }
})();
