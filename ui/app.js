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
    reset();
  };
  // 닫으면 처음 상태로: 그림/업로드/탭/도구/카테고리/예시 선택/결과. 굵기·격자 표시는 사용자 설정이라 유지
  function reset() {
    reqId++;                                    // 진행 중인 검색 결과는 무시
    clearCanvas(); undoStack = []; redoStack = [];
    resetUpload();
    document.querySelector('.tab[data-tab="draw"]').click();
    setTool("pen"); if (closeOpenFlyout) closeOpenFlyout();
    $("category").value = "";
    chips.querySelectorAll(".preset.on").forEach((x) => x.classList.remove("on"));
    setState("idle");
    updateUI();
  }
  $("openSketch").addEventListener("click", (e) => { e.preventDefault(); open(); });
  $("closeSketch").addEventListener("click", close);
  modal.addEventListener("mousedown", (e) => { if (e.target === modal) close(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !modal.hidden) close(); });

  // ---- 캔버스 ----
  const canvas = $("canvas");
  const ctx = canvas.getContext("2d");
  const placeholder = $("placeholder");
  let tool = "pen"; // "pen" | "eraser" | "line" | "rect" | "ellipse" | "eraseArea"
  const SHAPE_TOOLS = ["line", "rect", "ellipse"];       // 시작점 고정 + 미리보기로 그리는 도구들(자유 곡선 아님)
  const PREVIEW_TOOLS = [...SHAPE_TOOLS, "eraseArea"];   // + 영역 선택 지우기(미리보기 방식은 같지만 결과는 지우기)
  let drawing = false;
  let last = null;        // 자유 그리기: 직전 점 / 도형·영역 도구: 시작점(고정)
  let shapeBase = null;   // 도형·영역 도구 미리보기용 스냅샷(오프스크린 캔버스, 동기 복원)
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

  // 직선 도구용 동기 스냅샷: toDataURL/Image 왕복(비동기) 대신 캔버스 픽셀을 바로 복사해
  // 마우스를 움직일 때마다 지연 없이 미리보기를 지웠다 다시 그릴 수 있게 한다.
  function snapshotSync() {
    const off = document.createElement("canvas");
    off.width = canvas.width; off.height = canvas.height;
    off.getContext("2d").drawImage(canvas, 0, 0);
    return off;
  }
  function restoreSync(off) {
    ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(off, 0, 0);
    ctx.restore();
  }
  // Shift를 누른 채 그리면 15° 단위(수평/수직 포함)로 각도를 고정 — "일자로 안 그려짐" 보완
  function snapAngle(from, to, enabled) {
    if (!enabled) return to;
    const dx = to.x - from.x, dy = to.y - from.y;
    const len = Math.hypot(dx, dy);
    if (len < 1) return to;
    const step = Math.PI / 12; // 15°
    const angle = Math.round(Math.atan2(dy, dx) / step) * step;
    return { x: from.x + Math.cos(angle) * len, y: from.y + Math.sin(angle) * len };
  }
  // 도형 도구(직선/사각형/원형) 미리보기 한 번 그리기. Shift를 누르면 정사각형/정원으로 고정.
  function drawShapePreview(t, a, b, shiftKey) {
    ctx.globalCompositeOperation = "source-over";
    ctx.strokeStyle = $("color").value;
    ctx.lineWidth = +$("size").value;
    ctx.beginPath();
    if (t === "line") {
      const p = snapAngle(a, b, shiftKey);
      ctx.moveTo(a.x, a.y); ctx.lineTo(p.x, p.y);
    } else {
      let w = b.x - a.x, h = b.y - a.y;
      if (shiftKey) {                              // 정사각형/정원으로 고정(부호는 드래그 방향 유지)
        const s = Math.max(Math.abs(w), Math.abs(h));
        w = (w < 0 ? -1 : 1) * s; h = (h < 0 ? -1 : 1) * s;
      }
      if (t === "rect") ctx.rect(a.x, a.y, w, h);
      else ctx.ellipse(a.x + w / 2, a.y + h / 2, Math.abs(w) / 2, Math.abs(h) / 2, 0, 0, Math.PI * 2);
    }
    ctx.stroke();
  }
  // 영역 선택 지우기: 드래그 중엔 파란 점선 사각형만 보여주고(실제로 지우지 않음),
  // 놓는 순간 그 사각형만큼 clearRect로 한 번에 지운다.
  function rectOf(a, b) {
    return { x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), w: Math.abs(b.x - a.x), h: Math.abs(b.y - a.y) };
  }
  function drawEraseSelection(a, b) {
    const { x, y, w, h } = rectOf(a, b);
    ctx.save();
    ctx.setLineDash([5, 4]); ctx.lineWidth = 1.5; ctx.strokeStyle = "#3b6fd8";
    ctx.fillStyle = "rgba(59,111,216,.1)";
    ctx.fillRect(x, y, w, h); ctx.strokeRect(x, y, w, h);
    ctx.restore();
  }
  function eraseArea(a, b) {
    const { x, y, w, h } = rectOf(a, b);
    ctx.clearRect(x, y, w, h);
  }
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
    if (PREVIEW_TOOLS.includes(tool)) shapeBase = snapshotSync();  // 시작점만 찍고, move에서 미리보기로 그림
    else stroke(last, last);
    updateUI();
  });
  canvas.addEventListener("pointermove", (e) => {
    if (!drawing) return;
    const p = pos(e);
    if (tool === "eraseArea") {
      restoreSync(shapeBase);              // 이전 선택 미리보기 지우고
      drawEraseSelection(last, p);         // 시작점→현재점 점선 사각형(아직 실제로 지우지 않음)
    } else if (SHAPE_TOOLS.includes(tool)) {
      restoreSync(shapeBase);                         // 이전 미리보기 지우고
      drawShapePreview(tool, last, p, e.shiftKey);     // 시작점→현재점으로 다시 그림(시작점 고정)
    } else {
      stroke(last, p); last = p;
    }
  });
  const end = (e) => {
    if (tool === "eraseArea" && drawing && shapeBase) {
      restoreSync(shapeBase);              // 점선 미리보기를 지우고 원래 그림으로 되돌린 뒤
      eraseArea(last, pos(e));             // 그 사각형만큼 실제로 지운다
    }
    drawing = false; last = null; shapeBase = null;
  };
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
  $("lineTool").addEventListener("click", () => setTool("line"));
  // 도구 버튼 -> 하이라이트할 요소 id. 지우개/도형처럼 한 버튼에 방식이 여럿 묶인 경우 같은 id를 공유한다.
  const TOOL_BTN = { pen: "pen", line: "lineTool", rect: "shapeTool", ellipse: "shapeTool", eraser: "eraserTool", eraseArea: "eraserTool" };
  function setTool(t) {
    tool = t;
    new Set(Object.values(TOOL_BTN)).forEach((id) => $(id).classList.remove("active"));
    $(TOOL_BTN[t]).classList.add("active");
  }

  // 도구 플라이아웃(지우개/도형): 메인 버튼을 누르면 마지막에 고른 방식(처음엔 기본값)이 바로 적용되고,
  // 위쪽에 팝업이 떠서 다른 방식을 고를 수 있다. 팝업 바깥을 누르거나 캔버스에 그리기 시작하면 닫힌다.
  let closeOpenFlyout = null; // 동시에 하나만 열리도록 현재 열린 팝업의 close 함수를 기억해둔다
  function setupFlyout(flyoutId, mainId, popoverId, defaultMode) {
    const flyout = $(flyoutId), main = $(mainId), popover = $(popoverId);
    const options = [...popover.querySelectorAll(".tool-option")];
    let current = defaultMode;
    const markCurrent = () => options.forEach((o) => o.classList.toggle("active", o.dataset.mode === current));
    const onOutside = (e) => { if (!flyout.contains(e.target)) close(); };
    function open() {
      if (closeOpenFlyout && closeOpenFlyout !== close) closeOpenFlyout(); // 다른 팝업이 열려 있으면 먼저 닫기
      popover.hidden = false; main.setAttribute("aria-expanded", "true");
      document.addEventListener("pointerdown", onOutside, true); closeOpenFlyout = close;
    }
    function close() {
      popover.hidden = true; main.setAttribute("aria-expanded", "false");
      document.removeEventListener("pointerdown", onOutside, true);
      if (closeOpenFlyout === close) closeOpenFlyout = null;
    }
    main.addEventListener("click", () => {
      setTool(current);                        // 클릭하면 기본(마지막) 방식이 바로 적용되고
      popover.hidden ? open() : close();        // 팝업은 토글
    });
    options.forEach((o) => o.addEventListener("click", () => {
      current = o.dataset.mode; setTool(current); markCurrent(); close();
    }));
    canvas.addEventListener("pointerdown", close);  // 그리기 시작하면 팝업 닫기
    markCurrent();
  }
  setupFlyout("shapeFlyout", "shapeTool", "shapePopover", "rect");
  setupFlyout("eraserFlyout", "eraserTool", "eraserPopover", "eraser");

  // 격자 표시(그리기 가이드용 시각 안내선 — 캔버스에는 그려지지 않아 검색 이미지에 섞이지 않음)
  $("gridToggle").addEventListener("click", () => {
    $("stage").classList.toggle("grid-on");
    $("gridToggle").classList.toggle("active");
  });

  // ---- 탭 (직접 그리기 / 이미지 업로드) ----
  let activeTab = "draw";
  document.querySelectorAll(".tab").forEach((btn) => btn.addEventListener("click", () => {
    activeTab = btn.dataset.tab;
    document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b === btn));
    $("stage").hidden = activeTab !== "draw";
    $("stage").style.display = activeTab === "draw" ? "" : "none";
    $("uploadZone").hidden = activeTab !== "upload";
    document.querySelectorAll("#undo,#redo,#pen,#lineTool,#shapeFlyout,#eraserFlyout,#gridToggle,.color-wrap,#size").forEach((el) => {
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
  let uploadFile = null;  // 드롭한 파일은 file.files에 안 들어가므로 따로 보관
  function showFile(f) {
    uploadFile = f;
    preview.src = URL.createObjectURL(f);
    preview.hidden = false; $("uploadEmpty").hidden = true; updateSearchBtn();
  }
  function resetUpload() { uploadFile = null; preview.hidden = true; preview.removeAttribute("src"); $("uploadEmpty").hidden = false; file.value = ""; updateSearchBtn(); }

  // ---- 서버 연동 설정 (backend/api/main.py, backend/README.md) ----
  // Windows 로컬은 localhost 대신 127.0.0.1 (backend/README.md "Windows 로컬 주의")
  // 구매자 검색은 로그인 없음(sketch_search는 API가 인증 없이 허용). 주소에 ?api= 로 서버 주소 변경 가능
  const API_BASE = new URLSearchParams(location.search).get("api") || "http://127.0.0.1:8000";
  const POLL_MS = 1000, POLL_TIMEOUT_MS = 60000;

  // ---- 검색하기 ----
  const results = $("results"), grid = $("resultGrid"), msg = $("resultMsg");
  const btn = $("searchBtn");
  const btnHTML = btn.innerHTML;
  let reqId = 0, lastDetail = null;

  // 처음엔 VISIBLE_INITIAL개만, "더보기" 누르면 전부(서버 검색은 k=10개 반환)
  const VISIBLE_INITIAL = 6;
  let shown = { items: [], showSim: false };
  function showItems(items, showSim) {
    shown = { items, showSim };
    renderProducts(items.slice(0, VISIBLE_INITIAL), showSim);
    $("moreLink").hidden = items.length <= VISIBLE_INITIAL;
  }
  $("moreLink").addEventListener("click", (e) => {
    e.preventDefault();
    renderProducts(shown.items, shown.showSim);
    $("moreLink").hidden = true;
  });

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
    $("moreLink").hidden = true;
    if (state === "idle") {            // 검색 전: 전체 상품(추천) 목록
      $("resultTitle").textContent = "이런 상품을 찾을 수 있어요";
      $("resultCount").textContent = "";
      showItems(MOCK, false);
    } else if (state === "done") {     // 검색 후: 유사도 순 결과
      $("resultTitle").textContent = "검색 결과";
      $("resultCount").textContent = `${info.items.length}개`;
      showItems(info.items, true);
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
      const items = await searchApi(detail, () => id !== reqId);
      if (id !== reqId) return;                 // 더 최신 요청이 있으면 무시
      setState(items.length ? "done" : "empty", { items });
    } catch (e) {
      console.error("검색 실패:", e);
      if (id === reqId) setState("error");
    }
  }

  // 캔버스는 배경이 투명이라 그대로 보내면 서버 정규화(convert("L") → Otsu)에서 배경이 검정이 된다 → 흰 배경에 합성
  function sketchBlob() {
    const out = document.createElement("canvas");
    out.width = canvas.width; out.height = canvas.height;
    const o = out.getContext("2d");
    o.fillStyle = "#fff"; o.fillRect(0, 0, out.width, out.height);
    o.drawImage(canvas, 0, 0);
    return new Promise((res) => out.toBlob(res, "image/png"));
  }

  btn.addEventListener("click", async () => {
    const detail = { image: activeTab === "draw" ? await sketchBlob() : uploadFile, category: $("category").value };
    document.dispatchEvent(new CustomEvent("sketch:search", { detail })); // 외부 연동용 훅
    runSearch(detail);
  });

  // ---- 프리셋(검색 예시 썸네일) ----
  // presets/presets.js 목록으로 썸네일 표시(enabled:false는 비활성). 클릭 시 예시 스케치를 캔버스에 로드(이어 그리기 가능).
  // 임시 이미지 사용 중 — 서버 세팅 후 목록/파일 출처를 바꿀 수 있음.
  const chips = $("chips");
  const bust = (url) => url + (url.includes("?") ? "&" : "?") + "t=" + Date.now(); // 이미지 캐시 우회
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
    img.src = bust(p.file);
  }
  // presets.js를 <script> 태그가 아니라 fetch(cache:"no-store")+실행으로 불러온다.
  // <script src>는 브라우저가 같은 URL을 강하게 캐시해서, 이미지 파일만 바꿔치기해도
  // 목록 자체가 갱신 안 된 것처럼 보일 수 있다(썸네일 교체가 반영 안 되는 문제의 원인).
  async function loadPresets() {
    try {
      const src = await fetch("presets/presets.js", { cache: "no-store" }).then((r) => r.text());
      (0, eval)(src); // window.PRESETS 설정 (신뢰된 로컬 파일)
    } catch (e) {
      console.error("프리셋 목록 로드 실패:", e);
    }
    (window.PRESETS || []).forEach((p) => {
      const b = document.createElement("button");
      b.className = "preset";
      b.innerHTML = `<span class="thumb-img"><img src="${bust(p.file)}" alt=""></span><span>${p.label}</span>`;
      if (p.enabled) b.addEventListener("click", () => loadPreset(p, b));
      else { b.disabled = true; b.title = "준비 중이에요"; }
      chips.appendChild(b);
      const opt = new Option(p.enabled ? p.label : `${p.label} (준비 중)`, p.id); // 값(id)은 backend/shared/categories.py 키와 같음
      opt.disabled = !p.enabled;                                                  // 검색 예시와 같이 비활성
      $("category").add(opt);
    });
    syncArrows();
  }
  loadPresets();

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

  // ---- 결과 카드 ----
  const lamps = {
    table:   '<svg class="lamp" viewBox="0 0 40 50"><path d="M6 24a14 12 0 0128 0z" fill="#fff"/><path d="M20 24v16M12 42h16" stroke="#fff" stroke-width="2" fill="none"/></svg>',
    pendant: '<svg class="lamp" viewBox="0 0 40 50"><path d="M20 0v14M6 26l14-12 14 12zM10 32h20" stroke="#fff" stroke-width="2" fill="#fff"/></svg>',
    floor:   '<svg class="lamp" viewBox="0 0 40 50"><path d="M10 14a10 8 0 0120 0z" fill="#fff"/><path d="M20 14v30M13 46h14" stroke="#fff" stroke-width="2" fill="none"/></svg>',
    wall:    '<svg class="lamp" viewBox="0 0 40 50"><circle cx="20" cy="25" r="15" fill="#fff" opacity=".9"/></svg>',
    pleat:   '<svg class="lamp" viewBox="0 0 40 50"><path d="M12 8h16l6 22H6z" fill="#fff"/><path d="M20 30v12M14 44h12" stroke="#fff" stroke-width="2" fill="none"/></svg>',
    bar:     '<svg class="lamp" viewBox="0 0 40 50"><path d="M4 18h32v6H4zM8 0v18M32 0v18" stroke="#fff" stroke-width="1.5" fill="#fff"/></svg>',
  };
  // 목업 상품: 검색 전 목록(서버에 공개 상품 목록 API가 없음) + ?mock= 검색 결과.
  // 필드는 서버 검색 결과(result.matches[])와 맞춤: name, price(숫자|null), score(0~1 앙상블 점수)
  // a/b(썸네일 임시 색), kind(임시 아이콘)는 목업 전용 — 서버 결과는 image_url(signed URL, 1시간)로 실제 사진 표시
  const MOCK = [
    ["루이스폴센 팔라딘 조명", 219000, "#efe8dc", "#d8cbb5", "table", .94],
    ["PH5 펜던트 조명", 395000, "#e6e1d8", "#bdb3a3", "pendant", .91],
    ["플로어 스탠드 조명", 189000, "#f0e9dd", "#c9b99c", "floor", .88],
    ["LED 벽등 조명", 89000, "#e9d9a8", "#c9a75a", "wall", .85],
    ["테이블 램프", 129000, "#ede6da", "#d3c5ad", "pleat", .83],
    ["직사각 펜던트 조명", 249000, "#efe9df", "#cbbfa8", "bar", .80],
  ].map(([name, price, a, b, kind, score]) => ({ name, price, a, b, kind, score }));
  // 서버 k=10에 맞춰 앞 4개를 반복해 10개로 채움(더보기 확인용)
  MOCK.push(...MOCK.slice(0, 4).map((it) => ({ ...it, name: `${it.name} 2`, score: it.score - 0.2 })));

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  /**
   * 스케치 검색: POST /jobs?job_type=sketch_search (multipart file) → job_id
   *   → GET /jobs/{id} 폴링 → status "done"이면 result.matches, "failed"면 에러.
   * 주소에 ?mock=done / ?mock=empty / ?mock=error 를 붙이면 서버 없이 목업으로 동작.
   * isStale(): 더 최신 검색이 시작됐으면 true — 이전 요청의 폴링을 멈춘다.
   */
  async function searchApi(detail, isStale) {
    const mode = new URLSearchParams(location.search).get("mock");
    if (mode) {
      await sleep(1600);
      if (mode === "error") throw new Error("mock error");
      return mode === "empty" ? [] : MOCK;
    }

    const form = new FormData();
    form.append("file", detail.image, detail.image.name || "sketch.png");
    const q = new URLSearchParams({ job_type: "sketch_search" });
    if (detail.category) q.set("category", detail.category);   // 빈 값 = 전체 카테고리
    const res = await fetch(`${API_BASE}/jobs?${q}`, { method: "POST", body: form });
    if (!res.ok) throw new Error(`POST /jobs ${res.status}: ${await res.text()}`);
    const { job_id } = await res.json();

    const deadline = Date.now() + POLL_TIMEOUT_MS;
    while (Date.now() < deadline) {
      await sleep(POLL_MS);
      if (isStale()) return [];
      const r = await fetch(`${API_BASE}/jobs/${job_id}`);
      if (!r.ok) throw new Error(`GET /jobs/${job_id} ${r.status}: ${await r.text()}`);
      const job = await r.json();
      if (job.status === "done") return job.result?.matches || [];
      if (job.status === "failed") throw new Error(job.error_message || "job failed");
    }
    throw new Error(`검색 시간 초과(${POLL_TIMEOUT_MS / 1000}초)`);
  }

  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const won = (p) => (p == null ? "가격 정보 없음" : `${Math.round(p).toLocaleString("ko-KR")}원`);

  function renderProducts(items, showSim) {
    grid.innerHTML = items.map((it) => `
    <a class="card" href="#">
      <div class="thumb${it.image_url ? " photo" : ""}" style="--a:${it.a || "#eceef2"};--b:${it.b || "#dfe3ea"}">${it.image_url
        ? `<img src="${esc(it.image_url)}" alt="" style="width:100%;height:100%;object-fit:contain">`
        : lamps[it.kind] || ""}
        ${showSim ? `<span class="sim">유사도 ${Math.round(it.score * 100)}%</span>` : ""}
        <svg class="heart" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 20s-7-4.4-7-10a4 4 0 017-2.6A4 4 0 0119 10c0 5.600-7 10-7 10z"/></svg>
      </div>
      <div class="name">${esc(it.name || "상품명 없음")}</div><div class="price">${won(it.price)}</div>
    </a>`).join("");
  }

  setState("idle");
  updateUI();
})();
