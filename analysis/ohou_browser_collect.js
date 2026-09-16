// 오늘의집 카테고리 페이지에서 상품 목록을 자동 수집하는 브라우저 콘솔 스크립트.
//
// 사용법:
//   1. store.ohou.se 카테고리 페이지를 연다
//   2. 개발자도구(F12) > Console 탭에 이 파일 전체를 붙여넣고 Enter
//   3. 자동 스크롤+수집이 끝나면 ohou_products_<timestamp>.json 파일이 자동 다운로드됨
//   4. stopOhouCollect() : 즉시 종료하고 지금까지 모은 것 다운로드
//      resetOhouCollect() : 이 페이지의 저장된 진행상황(localStorage)을 초기화
//   5. 중간에 새로고침해도 localStorage에 진행상황이 남아있어 이어서 수집 가능
//
// 서버에 새로 접속하는 크롤러가 아니라, 이미 열려 있는 브라우저 탭의 DOM을 읽고
// 스크롤만 자동으로 눌러주는 스크립트다.
(function () {
  const STORAGE_KEY = 'ohou_collect_state::' + location.pathname + location.search;

  let results = new Map();
  let timer = null;
  let finished = false;

  // restore previous progress on this exact page (if any)
  let resumedScrollY = 0;
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null');
    if (saved && Array.isArray(saved.items)) {
      saved.items.forEach((p) => results.set(p.product_id, p));
      resumedScrollY = saved.scrollY || 0;
      console.log(
        `[ohou-auto-collect] resumed ${results.size} previously collected items, scrollY=${resumedScrollY}`
      );
    }
  } catch (e) {
    console.warn('[ohou-auto-collect] could not restore previous state', e);
  }

  function saveState() {
    try {
      localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({ items: Array.from(results.values()), scrollY: window.scrollY })
      );
    } catch (e) {
      console.warn('[ohou-auto-collect] could not save state', e);
    }
  }

  function extract() {
    document.querySelectorAll('a[href*="/goods/"]').forEach((a) => {
      const m = a.href.match(/\/goods\/(\d+)/);
      if (!m) return;
      const id = m[1];
      const card = a.closest('article') || a.parentElement;
      if (!card) return;

      const nameEl = card.querySelector('.product-name');
      const brandEl = card.querySelector('.product-brand');
      const priceEl = card.querySelector('.price');
      const imgEl = card.querySelector(
        'img[srcset*="uploads/productions"], img[src*="uploads/productions"]'
      );

      const name = nameEl ? nameEl.textContent.trim() : '';
      if (!name) return;

      const brand = brandEl ? brandEl.textContent.trim() : '';

      let price = '';
      if (priceEl) {
        const nums = priceEl.textContent.match(/[\d,]{3,}/g);
        if (nums && nums.length) price = nums[nums.length - 1].replace(/,/g, '');
      }

      let image_url = '';
      if (imgEl) {
        const raw = imgEl.getAttribute('srcset') || imgEl.getAttribute('src') || '';
        const im = raw.match(
          /https:\/\/[\w.-]+ohousecdn\.com\/[\w\-./]*uploads\/productions\/[\w.-]+\.(?:png|jpg|jpeg)/i
        );
        if (im) image_url = im[0] + '?w=768&h=768&c=c&q=50';
      }

      const existing = results.get(id);
      if (!existing || (!existing.image_url && image_url)) {
        results.set(id, {
          product_id: id,
          name,
          brand,
          price,
          link: `https://store.ohou.se/goods/${id}`,
          image_url,
        });
      }
    });
    saveState();
  }

  function finish() {
    if (finished) return;
    finished = true;
    if (timer) clearInterval(timer);
    setTimeout(() => {
      extract();
      const arr = Array.from(results.values());
      const blob = new Blob([JSON.stringify(arr, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `ohou_products_${Date.now()}.json`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      console.log('[ohou-auto-collect] done. total unique products:', arr.length);
      console.log('[ohou-auto-collect] progress kept in localStorage — re-run the script later to resume.');
    }, 1800);
  }

  window.stopOhouCollect = finish; // finish now and download
  window.resetOhouCollect = function () {
    localStorage.removeItem(STORAGE_KEY);
    console.log('[ohou-auto-collect] checkpoint cleared for this page. Reload and re-run to start fresh.');
  };

  let scrolls = 0;
  const maxScrolls = 400;
  const waitMs = 1800;

  console.log(
    '[ohou-auto-collect] started. stopOhouCollect() = finish & download now. resetOhouCollect() = clear saved progress for this page.'
  );

  // jump to where we left off before starting the scroll loop
  if (resumedScrollY > 0) {
    window.scrollTo(0, resumedScrollY);
  }

  timer = setInterval(() => {
    extract();
    // scroll by ~85% of current viewport height (adapts to zoom level), not a fixed px amount
    const scrollPx = Math.round(window.innerHeight * 0.85);
    window.scrollBy(0, scrollPx);
    scrolls++;

    const atBottom =
      window.innerHeight + window.scrollY >= document.body.scrollHeight - 10;

    if (scrolls >= maxScrolls || atBottom) {
      finish();
    }
  }, waitMs);
})();
