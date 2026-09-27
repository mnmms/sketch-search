"""오늘의집 크롤링 이미지 검수 도구.

수집(download_ohou_images.py) -> 이 웹으로 육안 확인/삭제 -> "정제본 저장"으로
배지·중복 이미지 뺀 _clean.csv 생성, 3단계를 하나로 묶은 로컬 툴.

실행: python review_app.py  ->  http://localhost:5050

MD5가 같은 이미지(같은 배지/버튼이 여러 상품에 재사용된 크롤러 버그)를 자동으로
묶어서 화면 위쪽에 먼저 보여준다. 정답 확인은 사람 눈으로, 반복 작업(그룹핑)만 자동화.
"""
import hashlib
import json
import os
from pathlib import Path

import pandas as pd
from flask import Flask, jsonify, request, send_from_directory

DATA_ROOT = Path(__file__).resolve().parents[1] / "data"
# OHOU_REVIEW_CSV(파일명만, data/ 기준)로 다른 서브셋(예: 장/단스탠드만 뽑은 CSV)을
# 검수 대상으로 바꿀 수 있음 -- 예:
#   OHOU_REVIEW_CSV=ohou_lighting_products_stand_review.csv python review_app.py
# 정제본 저장 경로는 입력 CSV 이름 기준으로 자동 유도(_clean.csv 접미사) -- 기본 카탈로그의
# 정제본(ohou_lighting_products_final_clean.csv)을 서브셋 검수가 덮어쓰지 않게 분리.
CSV_PATH = DATA_ROOT / os.environ.get("OHOU_REVIEW_CSV", "ohou_lighting_products_final.csv")
IMAGE_DIR = DATA_ROOT / "ohou_lighting_images"
EXCLUDED_PATH = DATA_ROOT / "ohou_excluded_ids.json"  # product_id 기준이라 어느 CSV로 검수하든 공용
CLEAN_CSV_PATH = CSV_PATH.with_name(CSV_PATH.stem + "_clean.csv")

app = Flask(__name__)


def load_excluded() -> set[int]:
    if EXCLUDED_PATH.exists():
        return set(json.loads(EXCLUDED_PATH.read_text(encoding="utf-8")))
    return set()


def save_excluded(ids: set[int]) -> None:
    EXCLUDED_PATH.write_text(json.dumps(sorted(ids)), encoding="utf-8")


def md5_of(path: Path) -> str | None:
    if not path.exists():
        return None
    return hashlib.md5(path.read_bytes()).hexdigest()


@app.get("/")
def index():
    return PAGE_HTML


@app.get("/images/<path:filename>")
def images(filename):
    return send_from_directory(IMAGE_DIR, filename)


@app.get("/api/products")
def api_products():
    df = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
    excluded = load_excluded()

    hashes: dict[int, str | None] = {}
    hash_counts: dict[str, int] = {}
    for _, row in df.iterrows():
        h = md5_of(DATA_ROOT.parent / row["image_path"])
        hashes[row["product_id"]] = h
        if h:
            hash_counts[h] = hash_counts.get(h, 0) + 1

    items = []
    for _, row in df.iterrows():
        pid = int(row["product_id"])
        h = hashes[pid]
        dup_count = hash_counts.get(h, 1) if h else 1
        items.append({
            "product_id": pid,
            "name": row["name"],
            "brand": row.get("brand", ""),
            "price": int(row["price"]) if pd.notna(row["price"]) else None,
            "image_path": row["image_path"],
            "md5": h,
            "dup_count": dup_count,
            "excluded": pid in excluded,
        })

    # 중복 그룹(dup_count>1) 먼저, 그 안에서는 해시로 묶어서 정렬
    items.sort(key=lambda x: (0 if x["dup_count"] > 1 else 1, x["md5"] or "", x["product_id"]))
    return jsonify({"items": items, "excluded_count": len(excluded), "total": len(items)})


@app.post("/api/exclude")
def api_exclude():
    data = request.get_json()
    pid, value = int(data["product_id"]), bool(data["excluded"])
    excluded = load_excluded()
    if value:
        excluded.add(pid)
    else:
        excluded.discard(pid)
    save_excluded(excluded)
    return jsonify({"ok": True, "excluded_count": len(excluded)})


@app.post("/api/exclude_batch")
def api_exclude_batch():
    ids = [int(pid) for pid in request.get_json()["product_ids"]]
    excluded = load_excluded()
    excluded.update(ids)
    save_excluded(excluded)
    return jsonify({"ok": True, "excluded_count": len(excluded)})


@app.post("/api/save_clean")
def api_save_clean():
    df = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
    excluded = load_excluded()
    clean = df[~df["product_id"].isin(excluded)]
    clean.to_csv(CLEAN_CSV_PATH, index=False, encoding="utf-8-sig")
    return jsonify({"ok": True, "kept": len(clean), "excluded": len(excluded), "path": str(CLEAN_CSV_PATH)})


@app.get("/api/clean_products")
def api_clean_products():
    if not CLEAN_CSV_PATH.exists():
        return jsonify({"items": [], "total": 0, "exists": False})
    df = pd.read_csv(CLEAN_CSV_PATH, encoding="utf-8-sig")
    items = [{
        "product_id": int(row["product_id"]),
        "name": row["name"],
        "brand": row.get("brand", ""),
        "price": int(row["price"]) if pd.notna(row["price"]) else None,
        "image_path": row["image_path"],
    } for _, row in df.iterrows()]
    return jsonify({"items": items, "total": len(items), "exists": True})


PAGE_HTML = """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<title>오늘의집 이미지 검수</title>
<style>
  body { font-family: sans-serif; background: #f5f5f5; margin: 0; padding: 16px; }
  h1 { font-size: 18px; }
  #bar { position: sticky; top: 0; background: #f5f5f5; padding: 8px 0; z-index: 10; }
  #bar button { padding: 8px 14px; margin-right: 8px; cursor: pointer; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 10px; margin-top: 10px; }
  .card { background: #fff; border-radius: 6px; overflow: hidden; box-shadow: 0 1px 3px rgba(0,0,0,.15); cursor: pointer; }
  .card img { width: 100%; height: 150px; object-fit: cover; display: block; }
  .card .info { padding: 6px; font-size: 11px; }
  .card .name { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .card.excluded { opacity: 0.3; }
  .card.excluded img { filter: grayscale(1); }
  .dup { background: #ffcc00; color: #000; font-size: 10px; padding: 1px 5px; border-radius: 3px; display: inline-block; margin-bottom: 3px; }
</style>
</head>
<body>
<div id="bar">
  <h1>오늘의집 이미지 검수 (<span id="count"></span>)</h1>
  <button id="btn-all" onclick="showAll()">전체 보기</button>
  <button id="btn-clean" onclick="showClean()">정제본 보기</button>
  <button id="btn-excluded" onclick="showExcluded()">제외된 항목 보기</button>
  <button onclick="excludeDuplicates()">중복 전부 제외</button>
  <button onclick="saveClean()">정제본 저장 (_clean.csv)</button>
  <span id="status"></span>
</div>
<div class="grid" id="grid"></div>
<script>
let items = [];
let mode = 'all'; // 'all' | 'clean'

async function load() {
  const res = await fetch('/api/products');
  const data = await res.json();
  items = data.items;
  items.sort((a, b) => (a.excluded === b.excluded) ? 0 : (a.excluded ? 1 : -1));
  document.getElementById('count').textContent =
    `전체 ${data.total} / 정제본 ${data.total - data.excluded_count} / 제외됨 ${data.excluded_count}`;
  mode = 'all';
  render();
}

async function loadClean() {
  const res = await fetch('/api/clean_products');
  const data = await res.json();
  if (!data.exists) {
    document.getElementById('status').textContent = ' -> 아직 정제본 저장 안 함';
    return;
  }
  items = data.items.map(it => ({...it, excluded: false, dup_count: 1}));
  document.getElementById('count').textContent = `정제본 ${data.total}개`;
  mode = 'clean';
  render();
}

function showAll() { return load(); }
function showClean() { return loadClean(); }

async function showExcluded() {
  const res = await fetch('/api/products');
  const data = await res.json();
  items = data.items.filter(it => it.excluded);
  document.getElementById('count').textContent = `제외된 항목 ${items.length}개`;
  mode = 'excluded';
  render();
}

function render() {
  const grid = document.getElementById('grid');
  grid.innerHTML = '';
  for (const it of items) {
    const card = document.createElement('div');
    // 제외된 항목 보기에서는 전부 제외 상태라 흐리게 처리하면 오히려 보기 어려워서 dim 생략
    card.className = 'card' + (mode !== 'excluded' && it.excluded ? ' excluded' : '');
    card.onclick = () => toggle(it.product_id);
    card.innerHTML = `
      <img src="/images/${encodeURIComponent(it.image_path.split('/').pop())}" loading="lazy">
      <div class="info">
        ${it.dup_count > 1 ? `<span class="dup">중복 ${it.dup_count}개</span><br>` : ''}
        <div class="name">#${it.product_id} ${it.name}</div>
        <div>${it.price ? it.price.toLocaleString() + '원' : ''}</div>
      </div>`;
    grid.appendChild(card);
  }
}

async function toggle(pid) {
  const it = items.find(x => x.product_id === pid);
  it.excluded = !it.excluded;
  // 제외된 항목 보기에서 복구(체크 해제)하면 그 즉시 목록에서 빠짐
  if (mode === 'excluded' && !it.excluded) {
    items = items.filter(x => x.product_id !== pid);
  }
  render();
  await fetch('/api/exclude', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({product_id: pid, excluded: it.excluded})
  });
  if (mode === 'excluded') {
    document.getElementById('count').textContent = `제외된 항목 ${items.length}개`;
    return;
  }
  const excludedNow = items.filter(x => x.excluded).length;
  document.getElementById('count').textContent = mode === 'clean'
    ? `정제본 ${items.length} / 이번에 제외 ${excludedNow} (정제본 저장 눌러야 최종 반영)`
    : `전체 ${items.length} / 정제본 ${items.length - excludedNow} / 제외됨 ${excludedNow}`;
}

async function excludeDuplicates() {
  if (mode !== 'all') { await showAll(); }
  const dupIds = items.filter(x => x.dup_count > 1 && !x.excluded).map(x => x.product_id);
  if (dupIds.length === 0) {
    document.getElementById('status').textContent = ' -> 제외할 중복 없음';
    return;
  }
  for (const pid of dupIds) {
    items.find(x => x.product_id === pid).excluded = true;
  }
  render();
  document.getElementById('count').textContent =
    `전체 ${items.length} / 제외됨 ${items.filter(x => x.excluded).length}`;
  await fetch('/api/exclude_batch', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({product_ids: dupIds})
  });
  document.getElementById('status').textContent = ` -> 중복 ${dupIds.length}개 제외 처리`;
}

async function saveClean() {
  const res = await fetch('/api/save_clean', {method: 'POST'});
  const data = await res.json();
  document.getElementById('status').textContent =
    ` -> 저장됨: ${data.kept}개 유지, ${data.excluded}개 제외 (${data.path})`;
  await loadClean();
}

load();
</script>
</body>
</html>"""


if __name__ == "__main__":
    app.run(port=5050, debug=True)
