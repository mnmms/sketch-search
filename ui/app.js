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
  let uploadFile = null;  // 드롭한 파일은 file.files에 안 들어가므로 따로 보관
  function showFile(f) {
    uploadFile = f;
    preview.src = URL.createObjectURL(f);
    preview.hidden = false; $("uploadEmpty").hidden = true; updateSearchBtn();
  }
  function resetUpload() { uploadFile = null; preview.hidden = true; preview.removeAttribute("src"); $("uploadEmpty").hidden = false; file.value = ""; updateSearchBtn(); }

  // ---- 서버 연동 설정 (backend/api/main.py, backend/README.md) ----
  // Windows 로컬은 localhost 대신 127.0.0.1 (backend/README.md "Windows 로컬 주의")
  const API_BASE = "http://127.0.0.1:8000";
  const POLL_MS = 1000, POLL_TIMEOUT_MS = 60000;
  // 임시 인증: 로그인 UI가 아직 없어서 Supabase access token을 localStorage에 직접 넣어 쓴다. 로그인 구현 시 교체.
  //   브라우저 콘솔에서: localStorage.setItem("furnisketch_token", "<Supabase access_token>")
  const getToken = () => { try { return localStorage.getItem("furnisketch_token") || ""; } catch { return ""; } };

  // ---- 검색하기 ----
  const results = $("results"), grid = $("resultGrid"), msg = $("resultMsg");
  const btn = $("searchBtn");
  const btnHTML = btn.innerHTML;
  let reqId = 0, lastDetail = null;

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
      renderProducts(MOCK, false);
    } else if (state === "done") {     // 검색 후: 유사도 순 결과
      $("resultTitle").textContent = "검색 결과";
      $("resultCount").textContent = `${info.items.length}개`;
      renderProducts(info.items, true);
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
    const detail = { image: activeTab === "draw" ? await sketchBlob() : uploadFile };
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
  // a/b(썸네일 임시 색), kind(임시 아이콘)는 목업 전용 — 서버 결과엔 공개 이미지 URL이 없어 placeholder로 표시
  const MOCK = [
    ["루이스폴센 팔라딘 조명", 219000, "#efe8dc", "#d8cbb5", "table", .94],
    ["PH5 펜던트 조명", 395000, "#e6e1d8", "#bdb3a3", "pendant", .91],
    ["플로어 스탠드 조명", 189000, "#f0e9dd", "#c9b99c", "floor", .88],
    ["LED 벽등 조명", 89000, "#e9d9a8", "#c9a75a", "wall", .85],
    ["테이블 램프", 129000, "#ede6da", "#d3c5ad", "pleat", .83],
    ["직사각 펜던트 조명", 249000, "#efe9df", "#cbbfa8", "bar", .80],
  ].map(([name, price, a, b, kind, score]) => ({ name, price, a, b, kind, score }));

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

    const headers = { Authorization: `Bearer ${getToken()}` };
    const form = new FormData();
    form.append("file", detail.image, detail.image.name || "sketch.png");
    const res = await fetch(`${API_BASE}/jobs?job_type=sketch_search`, { method: "POST", headers, body: form });
    if (!res.ok) throw new Error(`POST /jobs ${res.status}: ${await res.text()}`);
    const { job_id } = await res.json();

    const deadline = Date.now() + POLL_TIMEOUT_MS;
    while (Date.now() < deadline) {
      await sleep(POLL_MS);
      if (isStale()) return [];
      const r = await fetch(`${API_BASE}/jobs/${job_id}`, { headers });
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
      <div class="thumb" style="--a:${it.a || "#eceef2"};--b:${it.b || "#dfe3ea"}">${lamps[it.kind] || ""}
        ${showSim ? `<span class="sim">유사도 ${Math.round(it.score * 100)}%</span>` : ""}
        <svg class="heart" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 20s-7-4.4-7-10a4 4 0 017-2.6A4 4 0 0119 10c0 5.600-7 10-7 10z"/></svg>
      </div>
      <div class="name">${esc(it.name || "상품명 없음")}</div><div class="price">${won(it.price)}</div>
    </a>`).join("");
  }

  setState("idle");
  updateUI();
})();
