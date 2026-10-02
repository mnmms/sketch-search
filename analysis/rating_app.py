"""정성평가 라벨링 도구: 손그림 x 후보 상품(현재 모델 Top-5 + 정답)에 1~5점.

후보는 build_rating_candidates.py가 만든 data/ratings/candidates.json(순위/정답 여부는 화면에 안 보임).
평가자별로 data/ratings/{이름}.json에 {손그림 id: {상품 id: 점수}}로 저장 -- 같은 손그림을 여러 명이 매기면
/api/summary가 평가자 간 일치도를, 정답 상품 평균 점수로 평가자 신뢰도(정답인데 낮게 줬는지)를 보여준다.

실행: python rating_app.py  ->  http://localhost:5052
키보드: 1~5 점수(다음 미평가 카드로 자동 이동), ←/→ 이전/다음 손그림, Tab 카드 이동
"""
import json
import re
from itertools import combinations
from pathlib import Path

import pandas as pd
from flask import Flask, abort, jsonify, request, send_from_directory

REPO = Path(__file__).resolve().parents[1]
RATINGS_DIR = REPO / "data" / "ratings"
CANDIDATES = json.loads((RATINGS_DIR / "candidates.json").read_text(encoding="utf-8"))
_catalog = pd.read_csv(REPO / "data" / "ohou_lighting_products_stand_labeled.csv", encoding="utf-8-sig")
PRODUCTS = {int(r.product_id): {"name": r.name, "image": r.image_path, "price": r.price} for r in _catalog.itertuples()}
RATER_RE = re.compile(r"^[\w가-힣-]{1,30}$")  # 파일명으로 쓰므로 경로 문자 차단

app = Flask(__name__)


def rater_path(rater: str) -> Path:
    if not RATER_RE.match(rater or ""):
        abort(400, "평가자 이름은 한글/영문/숫자/-/_ 30자 이내")
    return RATINGS_DIR / f"{rater}.json"


def load_ratings(rater: str) -> dict:
    p = rater_path(rater)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


@app.get("/")
def index():
    return PAGE_HTML


@app.get("/file/<path:rel>")
def file(rel):
    return send_from_directory(REPO, rel)  # send_from_directory가 REPO 밖 경로(..)는 막아줌


@app.get("/api/items")
def items():
    return jsonify([{
        "sketch_id": it["sketch_id"], "sketch": it["sketch"], "label": it["label"],
        "candidates": [{"product_id": c["product_id"], **PRODUCTS[c["product_id"]]} for c in it["candidates"]],
    } for it in CANDIDATES])  # rank/is_gt/score는 일부러 안 내보냄(blind)


@app.get("/api/ratings/<rater>")
def get_ratings(rater):
    return jsonify(load_ratings(rater))


@app.post("/api/ratings/<rater>")
def put_rating(rater):
    body = request.get_json()
    sketch_id, product_id, rating = str(body["sketch_id"]), str(body["product_id"]), int(body["rating"])
    if not 1 <= rating <= 5:
        abort(400, "점수는 1~5")
    data = load_ratings(rater)
    data.setdefault(sketch_id, {})[product_id] = rating
    tmp = rater_path(rater).with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(rater_path(rater))  # 쓰다가 죽어도 기존 파일은 안 깨지게
    return jsonify({"ok": True})


def summarize(all_ratings: dict[str, dict]) -> dict:
    """평가자별 진행/정답 평균 점수 + 평가자 쌍별 일치도(같은 (손그림, 상품)을 둘 다 매긴 것만)."""
    gt = {(str(it["sketch_id"]), str(c["product_id"])) for it in CANDIDATES for c in it["candidates"] if c["is_gt"]}
    flat = {r: {(s, p): v for s, d in data.items() for p, v in d.items()} for r, data in all_ratings.items()}
    raters = {}
    for r, f in flat.items():
        gt_scores = [v for k, v in f.items() if k in gt]
        raters[r] = {"pairs": len(f), "sketches_done": sum(
            len(all_ratings[r].get(str(it["sketch_id"]), {})) == len(it["candidates"]) for it in CANDIDATES),
            "gt_mean": round(sum(gt_scores) / len(gt_scores), 2) if gt_scores else None}
    agreement = []
    for a, b in combinations(sorted(flat), 2):
        common = flat[a].keys() & flat[b].keys()
        if common:
            agreement.append({"raters": [a, b], "n": len(common),
                              "exact": round(sum(flat[a][k] == flat[b][k] for k in common) / len(common), 3),
                              "within1": round(sum(abs(flat[a][k] - flat[b][k]) <= 1 for k in common) / len(common), 3)})
    return {"total_sketches": len(CANDIDATES), "raters": raters, "agreement": agreement}


@app.get("/api/summary")
def summary():
    files = [p for p in RATINGS_DIR.glob("*.json") if p.name != "candidates.json"]
    return jsonify(summarize({p.stem: json.loads(p.read_text(encoding="utf-8")) for p in files}))


PAGE_HTML = r"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><title>정성평가 라벨링</title>
<style>
  body{margin:0;font-family:system-ui,"Malgun Gothic",sans-serif;background:#f5f6f8;color:#222;}
  header{position:sticky;top:0;background:#fff;border-bottom:1px solid #ddd;padding:10px 20px;display:flex;gap:16px;align-items:center;flex-wrap:wrap;z-index:1;}
  header input{padding:5px 8px;width:110px;}
  .rubric{font-size:12px;color:#555;display:flex;gap:12px;flex-wrap:wrap;}
  .rubric b{color:#222;}
  #summary{font-size:12px;color:#555;margin-left:auto;}
  main{display:flex;gap:20px;padding:20px;align-items:flex-start;}
  .sketch{flex:0 0 340px;background:#fff;border-radius:8px;padding:12px;position:sticky;top:80px;}
  .sketch img{width:100%;height:340px;object-fit:contain;background:#fff;}
  .nav{display:flex;justify-content:space-between;align-items:center;margin-top:8px;}
  .grid{flex:1;display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:14px;}
  .card{background:#fff;border-radius:8px;padding:10px;border:2px solid transparent;outline:none;}
  .card:focus{border-color:#3b82f6;}
  .card.done{background:#f0f7ff;}
  .card img{width:100%;height:190px;object-fit:contain;}
  .name{font-size:12px;height:32px;overflow:hidden;margin:6px 0;}
  .stars{display:flex;gap:4px;}
  .stars button{flex:1;padding:6px 0;border:1px solid #ccc;background:#fff;border-radius:4px;cursor:pointer;font-weight:700;}
  .stars button.on{background:#3b82f6;color:#fff;border-color:#3b82f6;}
  button.navbtn{padding:6px 12px;cursor:pointer;}
  .bar{height:6px;background:#e5e7eb;border-radius:3px;margin-top:8px;}
  .bar i{display:block;height:100%;background:#3b82f6;border-radius:3px;}
</style></head><body>
<header>
  <label>평가자 <input id="rater" placeholder="이름"></label>
  <div class="rubric">
    <span><b>5</b> 같은 상품·같은 디자인</span><span><b>4</b> 형태 거의 같음(세부만 다름)</span>
    <span><b>3</b> 실루엣 비슷, 부분이 다름</span><span><b>2</b> 같은 종류, 형태 다름</span><span><b>1</b> 전혀 다름</span>
  </div>
  <div id="summary"></div>
</header>
<main>
  <div class="sketch">
    <img id="sketchImg" alt="손그림">
    <div class="nav"><button class="navbtn" id="prev">← 이전</button><span id="pos"></span><button class="navbtn" id="next">다음 →</button></div>
    <div class="bar"><i id="progress"></i></div>
    <div style="font-size:12px;color:#777;margin-top:8px;">이 손그림을 그린 사람이 찾던 상품과 얼마나 비슷한가? · 키보드 1~5 / ←→</div>
  </div>
  <div class="grid" id="grid"></div>
</main>
<script>
let items = [], ratings = {}, idx = 0;
const $ = (id) => document.getElementById(id);
const rater = () => $("rater").value.trim();
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const doneCount = (it) => Object.keys(ratings[it.sketch_id] || {}).length;
const isDone = (it) => doneCount(it) === it.candidates.length;

function render() {
  const it = items[idx], r = ratings[it.sketch_id] || {};
  $("sketchImg").src = "/file/" + it.sketch;
  $("pos").textContent = `${idx + 1} / ${items.length} · ${it.label}`;
  const done = items.filter(isDone).length;
  $("progress").style.width = (done / items.length * 100) + "%";
  $("grid").innerHTML = it.candidates.map((c) => `
    <div class="card${r[c.product_id] ? " done" : ""}" tabindex="0" data-pid="${c.product_id}">
      <img src="/file/${esc(c.image)}" alt="">
      <div class="name">${esc(c.name)}</div>
      <div class="stars">${[1,2,3,4,5].map((v) => `<button class="${r[c.product_id] === v ? "on" : ""}" data-v="${v}" tabindex="-1">${v}</button>`).join("")}</div>
    </div>`).join("");
  focusNextUnrated();
}

function focusNextUnrated(after) {
  const cards = [...document.querySelectorAll(".card")];
  const start = after ? cards.indexOf(after) + 1 : 0;
  const next = [...cards.slice(start), ...cards.slice(0, start)].find((c) => !c.classList.contains("done"));
  (next || cards[0]).focus();
}

async function rate(card, v) {
  if (!rater()) { alert("평가자 이름부터 입력"); $("rater").focus(); return; }
  const it = items[idx], pid = card.dataset.pid;
  const res = await fetch(`/api/ratings/${encodeURIComponent(rater())}`, {method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({sketch_id: it.sketch_id, product_id: pid, rating: v})});
  if (!res.ok) { alert("저장 실패: " + await res.text()); return; }
  (ratings[it.sketch_id] ||= {})[pid] = v;
  card.classList.add("done");
  card.querySelectorAll("button").forEach((b) => b.classList.toggle("on", +b.dataset.v === v));
  if (isDone(it)) { loadSummary(); if (idx < items.length - 1) { idx++; render(); } }
  else focusNextUnrated(card);
}

$("grid").addEventListener("click", (e) => { const b = e.target.closest("button[data-v]"); if (b) rate(b.closest(".card"), +b.dataset.v); });
document.addEventListener("keydown", (e) => {
  if (e.target === $("rater")) return;
  const card = document.activeElement.closest?.(".card");
  if (/^[1-5]$/.test(e.key) && card) rate(card, +e.key);
  else if (e.key === "ArrowRight" && idx < items.length - 1) { idx++; render(); }
  else if (e.key === "ArrowLeft" && idx > 0) { idx--; render(); }
});
$("next").onclick = () => { if (idx < items.length - 1) { idx++; render(); } };
$("prev").onclick = () => { if (idx > 0) { idx--; render(); } };

async function loadRater() {
  try { localStorage.setItem("rater", rater()); } catch {}
  ratings = rater() ? await fetch(`/api/ratings/${encodeURIComponent(rater())}`).then((r) => r.ok ? r.json() : {}) : {};
  idx = Math.max(0, items.findIndex((it) => !isDone(it)));  // 이어하기: 첫 미완료 손그림부터
  render(); loadSummary();
}
async function loadSummary() {
  const s = await fetch("/api/summary").then((r) => r.json());
  const me = s.raters[rater()];
  const agree = s.agreement.filter((a) => a.raters.includes(rater()))
    .map((a) => `${a.raters.find((x) => x !== rater())}와 일치 ${Math.round(a.exact * 100)}% (±1점 ${Math.round(a.within1 * 100)}%, ${a.n}쌍)`);
  // gt_mean(정답 상품 평균 점수)은 일부러 화면에 안 띄움 -- 후보 중 정답이 있다는 힌트가 돼서 blind가 깨짐. /api/summary로 확인
  $("summary").textContent = me ? [`완료 ${me.sketches_done}/${s.total_sketches}`, ...agree].join(" · ") : "";
}
$("rater").addEventListener("change", loadRater);

(async () => {
  items = await fetch("/api/items").then((r) => r.json());
  try { $("rater").value = localStorage.getItem("rater") || ""; } catch {}
  loadRater();
})();
</script></body></html>"""


if __name__ == "__main__":
    app.run(port=5052, debug=False)
