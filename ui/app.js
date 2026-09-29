(() => {
  const $ = (id) => document.getElementById(id);

  // 프로모션 배너 닫기
  $("promoClose").addEventListener("click", () => $("promo").classList.add("closed"));

  // ---- 모달 열기/닫기 ----
  const modal = $("sketchModal");
  const open = () => {
    modal.hidden = false;
    document.body.classList.add("modal-open");
    resizeCanvas();
  };
  const close = () => {
    modal.hidden = true;
    document.body.classList.remove("modal-open");
  };
  $("openSketch").addEventListener("click", (e) => { e.preventDefault(); open(); });
  $("closeSketch").addEventListener("click", close);
  modal.addEventListener("mousedown", (e) => { if (e.target === modal) close(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !modal.hidden) close(); });

  // ---- 캔버스 ----
  const canvas = $("canvas");
  const ctx = canvas.getContext("2d");
  const placeholder = $("placeholder");
  let tool = "pen";
  let drawing = false;
  let last = null;
  let undoStack = [];
  let redoStack = [];

  function resizeCanvas() {
    const r = canvas.getBoundingClientRect();
    if (!r.width) return;
    const dpr = window.devicePixelRatio || 1;
    const snapshot = undoStack.length ? undoStack[undoStack.length - 1] : null;
    canvas.width = r.width * dpr;
    canvas.height = r.height * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.lineCap = ctx.lineJoin = "round";
    if (snapshot) restore(snapshot);
  }
  window.addEventListener("resize", () => { if (!modal.hidden) resizeCanvas(); });

  const snap = () => canvas.toDataURL();
  function restore(url) {
    return new Promise((res) => {
      const img = new Image();
      img.onload = () => {
        ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0);
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        ctx.drawImage(img, 0, 0);
        ctx.restore(); res();
      };
      img.src = url;
    });
  }
  function clearCanvas() { ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, canvas.width, canvas.height); ctx.restore(); }
  function updateUI() {
    $("undo").disabled = undoStack.length === 0;
    $("redo").disabled = redoStack.length === 0;
    placeholder.classList.toggle("hidden", undoStack.length > 0 || drawing);
    updateSearchBtn();
  }
  function updateSearchBtn() {
    const ready = activeTab === "draw" ? undoStack.length > 0 : !preview.hidden;
    $("searchBtn").disabled = !ready;
  }

  const pos = (e) => { const r = canvas.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };

  canvas.addEventListener("pointerdown", (e) => {
    canvas.setPointerCapture(e.pointerId);
    // 획 시작 전 상태를 undo 스택에 저장
    undoStack.push(snap()); redoStack = [];
    drawing = true; last = pos(e);
    stroke(last, last);
    updateUI();
  });
  canvas.addEventListener("pointermove", (e) => {
    if (!drawing) return;
    const p = pos(e); stroke(last, p); last = p;
  });
  const end = () => { drawing = false; last = null; };
  canvas.addEventListener("pointerup", end);
  canvas.addEventListener("pointercancel", end);

  function stroke(a, b) {
    ctx.globalCompositeOperation = tool === "eraser" ? "destination-out" : "source-over";
    ctx.strokeStyle = $("color").value;
    ctx.lineWidth = tool === "eraser" ? +$("size").value * 2.5 : +$("size").value;
    ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
  }

  $("undo").addEventListener("click", async () => {
    if (!undoStack.length) return;
    redoStack.push(snap());
    await restore(undoStack.pop()); updateUI();
  });
  $("redo").addEventListener("click", async () => {
    if (!redoStack.length) return;
    undoStack.push(snap());
    await restore(redoStack.pop()); updateUI();
  });
  $("clear").addEventListener("click", () => {
    if (activeTab === "upload") { resetUpload(); return; }
    clearCanvas(); undoStack = []; redoStack = []; updateUI();
  });
  $("pen").addEventListener("click", () => setTool("pen"));
  $("eraser").addEventListener("click", () => setTool("eraser"));
  function setTool(t) {
    tool = t;
    $("pen").classList.toggle("active", t === "pen");
    $("eraser").classList.toggle("active", t === "eraser");
  }

  // ---- 탭 (직접 그리기 / 이미지 업로드) ----
  let activeTab = "draw";
  document.querySelectorAll(".tab").forEach((btn) => btn.addEventListener("click", () => {
    activeTab = btn.dataset.tab;
    document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b === btn));
    $("stage").hidden = activeTab !== "draw";
    $("stage").style.display = activeTab === "draw" ? "" : "none";
    $("uploadZone").hidden = activeTab !== "upload";
    document.querySelectorAll("#undo,#redo,#pen,#eraser,#color,#size").forEach((el) => {
      el.style.visibility = activeTab === "draw" ? "" : "hidden";
    });
    if (activeTab === "draw") resizeCanvas();
    updateSearchBtn();
  }));

  // ---- 이미지 업로드 ----
  const zone = $("uploadZone"), file = $("fileInput"), preview = $("uploadPreview");
  zone.addEventListener("click", () => file.click());
  file.addEventListener("change", () => file.files[0] && showFile(file.files[0]));
  ["dragenter", "dragover"].forEach((ev) => zone.addEventListener(ev, (e) => { e.preventDefault(); zone.classList.add("drag"); }));
  ["dragleave", "drop"].forEach((ev) => zone.addEventListener(ev, (e) => { e.preventDefault(); zone.classList.remove("drag"); }));
  zone.addEventListener("drop", (e) => { const f = e.dataTransfer.files[0]; if (f && f.type.startsWith("image/")) showFile(f); });
  function showFile(f) {
    preview.src = URL.createObjectURL(f);
    preview.hidden = false; $("uploadEmpty").hidden = true; updateSearchBtn();
  }
  function resetUpload() { preview.hidden = true; preview.removeAttribute("src"); $("uploadEmpty").hidden = false; file.value = ""; updateSearchBtn(); }

  // ---- 검색하기 ----
  // 그리기=손그림(query_type "sketch"), 업로드=사진/아이콘("photo") — HANDOFF.md §0-5
  const results = $("results"), grid = $("resultGrid"), msg = $("resultMsg");
  const btn = $("searchBtn");
  const btnHTML = btn.innerHTML;
  let reqId = 0, lastDetail = null;
  let currentFullItems = [], currentShowSim = false;

  /** 결과 영역 상태: idle | loading | done | empty | error */
  function setState(state, info = {}) {
    results.dataset.state = state;
    btn.classList.toggle("loading", state === "loading");
    if (state === "loading") {
      btn.disabled = true;
      btn.innerHTML = '<span class="spinner"></span>검색 중...';
      $("resultTitle").textContent = "비슷한 상품을 찾고 있어요";
      $("resultCount").textContent = "";
      $("moreLink").hidden = true;
      grid.innerHTML = Array(6).fill(`<div class="card skeleton"><div class="thumb"></div><i></i><i></i><i></i></div>`).join("");
      return;
    }
    btn.innerHTML = btnHTML; updateSearchBtn();
    $("moreLink").hidden = !(state === "idle" || state === "done");
    if (state === "idle") {            // 검색 전: 전체 상품(추천) 목록
      $("resultTitle").textContent = "이런 상품을 찾을 수 있어요";
      $("resultCount").textContent = "";
      currentFullItems = MOCK_MORE; currentShowSim = false;
      renderProducts(currentFullItems.slice(0, VISIBLE_INITIAL), currentShowSim);
      $("moreLink").hidden = false;
    } else if (state === "done") {     // 검색 후: 유사도 순 결과
      $("resultTitle").textContent = "검색 결과";
      $("resultCount").textContent = `${info.items.length}개`;
      currentFullItems = info.items; currentShowSim = true;
      renderProducts(currentFullItems.slice(0, VISIBLE_INITIAL), currentShowSim);
      $("moreLink").hidden = currentFullItems.length <= VISIBLE_INITIAL;
    } else {
      $("resultTitle").textContent = state === "empty" ? "검색 결과가 없어요" : "검색에 실패했어요";
      $("resultCount").textContent = "";
      msg.innerHTML = {
        empty: "<b>비슷한 상품을 찾지 못했어요</b>핵심 형태만 더 단순하게 그리거나, 예시 이미지를 참고해 다시 시도해보세요.",
        error: '<b>일시적인 문제로 검색하지 못했어요</b>잠시 후 다시 시도해주세요.<button id="retryBtn">다시 시도</button>',
      }[state];
      const retry = $("retryBtn"); if (retry) retry.addEventListener("click", () => runSearch(lastDetail));
    }
  }

  async function runSearch(detail) {
    const id = ++reqId; lastDetail = detail;
    setState("loading");
    results.scrollIntoView({ behavior: "smooth", block: "nearest" });
    try {
      const items = await searchApi(detail);
      if (id !== reqId) return;                 // 더 최신 요청이 있으면 무시
      setState(items.length ? "done" : "empty", { items });
    } catch (e) {
      if (id === reqId) setState("error");
    }
  }

  btn.addEventListener("click", () => {
    const detail = activeTab === "draw"
      ? { queryType: "sketch", image: canvas.toDataURL("image/png") }
      : { queryType: "photo", image: file.files[0] || null };
    document.dispatchEvent(new CustomEvent("sketch:search", { detail })); // 외부 연동용 훅
    runSearch(detail);
  });

  // ---- 프리셋(검색 예시 썸네일) ----
  // presets/presets.js 목록으로 썸네일 표시(enabled:false는 비활성). 클릭 시 예시 스케치를 캔버스에 로드(이어 그리기 가능).
  // 임시 SVG 사용 중 — 서버 세팅 후 목록/파일 출처를 바꿀 수 있음.
  const chips = $("chips");
  function loadPreset(p, chip) {
    chips.querySelectorAll(".preset").forEach((x) => x.classList.toggle("on", x === chip));
    document.querySelector('.tab[data-tab="draw"]').click(); // 그리기 탭으로 전환
    const img = new Image();
    img.onload = () => {
      const w = canvas.clientWidth, h = canvas.clientHeight;
      const s = Math.min(w / img.width, h / img.height) * 0.85;
      undoStack.push(snap()); redoStack = [];
      clearCanvas();
      ctx.globalCompositeOperation = "source-over";
      ctx.drawImage(img, (w - img.width * s) / 2, (h - img.height * s) / 2, img.width * s, img.height * s);
      updateUI();
    };
    img.src = p.file;
  }
  (window.PRESETS || []).forEach((p) => {
    const b = document.createElement("button");
    b.className = "preset";
    b.innerHTML = `<span class="thumb-img"><img src="${p.file}" alt=""></span><span>${p.label}</span>`;
    if (p.enabled) b.addEventListener("click", () => loadPreset(p, b));
    else { b.disabled = true; b.title = "준비 중이에요"; }
    chips.appendChild(b);
  });

  // 프리셋 좌우 스크롤 (화살표 + 휠/스와이프)
  const prev = $("chipsPrev"), next = $("chipsNext");
  const syncArrows = () => {
    prev.hidden = chips.scrollLeft < 4;
    next.hidden = chips.scrollLeft + chips.clientWidth >= chips.scrollWidth - 4;
  };
  prev.addEventListener("click", () => chips.scrollBy({ left: -chips.clientWidth * 0.8, behavior: "smooth" }));
  next.addEventListener("click", () => chips.scrollBy({ left: chips.clientWidth * 0.8, behavior: "smooth" }));
  chips.addEventListener("scroll", syncArrows);
  chips.addEventListener("wheel", (e) => {           // 세로 휠을 가로 스크롤로
    if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) { chips.scrollLeft += e.deltaY; e.preventDefault(); }
  }, { passive: false });
  window.addEventListener("resize", syncArrows);
  new MutationObserver(syncArrows).observe(modal, { attributes: true, attributeFilter: ["hidden"] });
  syncArrows();

  // ---- 결과 카드 (목업 데이터. 추후 검색 API 응답으로 교체) ----
  const lamps = {
    table:   '<svg class="lamp" viewBox="0 0 40 50"><path d="M6 24a14 12 0 0128 0z" fill="#fff"/><path d="M20 24v16M12 42h16" stroke="#fff" stroke-width="2" fill="none"/></svg>',
    pendant: '<svg class="lamp" viewBox="0 0 40 50"><path d="M20 0v14M6 26l14-12 14 12zM10 32h20" stroke="#fff" stroke-width="2" fill="#fff"/></svg>',
    floor:   '<svg class="lamp" viewBox="0 0 40 50"><path d="M10 14a10 8 0 0120 0z" fill="#fff"/><path d="M20 14v30M13 46h14" stroke="#fff" stroke-width="2" fill="none"/></svg>',
    wall:    '<svg class="lamp" viewBox="0 0 40 50"><circle cx="20" cy="25" r="15" fill="#fff" opacity=".9"/></svg>',
    pleat:   '<svg class="lamp" viewBox="0 0 40 50"><path d="M12 8h16l6 22H6z" fill="#fff"/><path d="M20 30v12M14 44h12" stroke="#fff" stroke-width="2" fill="none"/></svg>',
    bar:     '<svg class="lamp" viewBox="0 0 40 50"><path d="M4 18h32v6H4zM8 0v18M32 0v18" stroke="#fff" stroke-width="1.5" fill="#fff"/></svg>',
  };
  // 목업 상품(검색 전 전체 목록 + 검색 결과 겸용). 서버 연동 시 searchApi 응답(같은 필드)으로 대체.
  // 필드: name, price, rating, sim(0~1 유사도), a/b(썸네일 임시 색), kind(임시 아이콘) — 실제로는 image_url 등
  const MOCK = [
    ["루이스폴센 팔라딘 조명", "219,000원", "4.8 (1,234)", "#efe8dc", "#d8cbb5", "table", .94],
    ["PH5 펜던트 조명", "395,000원", "4.9 (856)", "#e6e1d8", "#bdb3a3", "pendant", .91],
    ["플로어 스탠드 조명", "189,000원", "4.7 (432)", "#f0e9dd", "#c9b99c", "floor", .88],
    ["LED 벽등 조명", "89,000원", "4.6 (321)", "#e9d9a8", "#c9a75a", "wall", .85],
    ["테이블 램프", "129,000원", "4.8 (642)", "#ede6da", "#d3c5ad", "pleat", .83],
    ["직사각 펜던트 조명", "249,000원", "4.7 (513)", "#efe9df", "#cbbfa8", "bar", .80],
  ].map(([name, price, rating, a, b, kind, sim]) => ({ name, price, rating, a, b, kind, sim }));

  // "더보기" 누르면 20개까지 보여주기 위한 확장 목업(실서비스면 검색 API가 더 많이 반환).
  // MOCK 6개를 순환시키면서 가격/평점/유사도만 살짝 바꿔 20개를 채운다.
  const VISIBLE_INITIAL = 6, VISIBLE_MORE = 20;
  function expandMock(base, n) {
    return Array.from({ length: n }, (_, i) => {
      const src = base[i % base.length];
      const variant = Math.floor(i / base.length);
      return {
        ...src,
        name: variant ? `${src.name} ${variant + 1}` : src.name,
        sim: Math.max(0.5, src.sim - variant * 0.05 - (i % base.length) * 0.002),
      };
    });
  }
  const MOCK_MORE = expandMock(MOCK, VISIBLE_MORE);

  /**
   * 검색 API. backend(POST /jobs -> GET /jobs/{id} 폴링) 호출, 로그인 없음.
   * API 주소는 ?api= 로 바꿀 수 있음(기본 docker compose의 127.0.0.1:8010).
   * 목업으로 상태 확인: ?mock=done / ?mock=empty / ?mock=error
   */
  const params = new URLSearchParams(location.search);
  const API_BASE = params.get("api") || "http://127.0.0.1:8010";

  async function realSearchApi(detail) {
    const blob = typeof detail.image === "string" ? await (await fetch(detail.image)).blob() : detail.image;
    const form = new FormData();
    form.append("file", blob, blob.name || "sketch.png");
    const res = await fetch(`${API_BASE}/jobs?job_type=sketch_search`, { method: "POST", body: form });
    if (!res.ok) throw new Error(`POST /jobs ${res.status}`);
    const { job_id } = await res.json();
    for (let i = 0; i < 90; i++) {                 // 1초 간격, 최대 90초(워커 콜드스타트 고려)
      await new Promise((r) => setTimeout(r, 1000));
      const job = await (await fetch(`${API_BASE}/jobs/${job_id}`)).json();
      if (job.status === "failed") throw new Error(job.error_message);
      if (job.status === "done") {
        return job.result.matches.map((m) => ({
          name: m.name || `상품 #${m.id}`,
          price: m.price != null ? `${Math.round(m.price).toLocaleString()}원` : "",
          rating: "",
          sim: m.score,
          image_url: m.image_url,
        }));
      }
    }
    throw new Error("검색 시간 초과");
  }

  async function searchApi(detail) {
    const mode = params.get("mock");
    if (!mode) return realSearchApi(detail);
    await new Promise((r) => setTimeout(r, 1600));
    if (mode === "error") throw new Error("mock error");
    return mode === "empty" ? [] : MOCK_MORE;
  }

  $("moreLink").addEventListener("click", (e) => {
    e.preventDefault();
    renderProducts(currentFullItems, currentShowSim);
    $("moreLink").hidden = true;
  });

  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`); // 상품명은 판매자 입력이라 이스케이프
  function renderProducts(items, showSim) {
    grid.innerHTML = items.map((it) => `
    <a class="card" href="#">
      <div class="thumb" style="--a:${it.a};--b:${it.b}">${it.image_url
        ? `<img src="${esc(it.image_url)}" alt="" style="width:100%;height:100%;object-fit:contain;background:#fff">`
        : lamps[it.kind] || ""}
        ${showSim ? `<span class="sim">유사도 ${Math.round(it.sim * 100)}%</span>` : ""}
        <svg class="heart" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 20s-7-4.4-7-10a4 4 0 017-2.6A4 4 0 0119 10c0 5.600-7 10-7 10z"/></svg>
      </div>
      <div class="name">${esc(it.name)}</div><div class="price">${esc(it.price)}</div><div class="rate">${esc(it.rating)}</div>
    </a>`).join("");
  }

  setState("idle");
  updateUI();
})();
