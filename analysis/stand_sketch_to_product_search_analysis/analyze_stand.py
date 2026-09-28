"""장/단스탠드 손스케치 EDA: 정답 유사도 분포 / 정답 순위 분포 / 장단 비교 + 실패 사례.

스케치는 data/hand_sketch_targets/ 를 매번 새로 읽는다(파일명 sketch_<product_id>.*).
스케치가 늘면 그냥 다시 실행하면 되고, 새 스케치의 임베딩만 추가 계산한다(캐시).
카탈로그 인덱스는 build_stand_index.py 로 먼저 만들어야 한다.

실행: cd analysis/stand_sketch_to_product_search_analysis && python analyze_stand.py [--per-label 100] [--seed 0]
  --per-label N : 라벨(장/단)별 최대 N개만 사용(기본: 전부). 균형 비교하고 싶을 때 사용.
결과: analysis/stand_sketch_to_product_search_analysis/out/ (PNG + results.csv)
"""
import argparse
import os
import pickle
import re
import sys
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd
from PIL import Image

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import PercentFormatter  # noqa: E402

ANALYSIS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ANALYSIS))

from clip_similarity_search import DATA_ROOT, extract_feature as clip_embed  # noqa: E402
from pipeline import (DINOV3_WEIGHT, RAW_WEIGHT, _cosine_all, _filter_with_widening,  # noqa: E402
                      _normalize_query_sketch, aspect_ratio, dinov3_embed)

CSV_PATH = DATA_ROOT / "data" / "ohou_lighting_products_stand_labeled.csv"
SKETCH_DIR = DATA_ROOT / "data" / "hand_sketch_targets"
INDEX_PATH = ANALYSIS / "eda_out" / "stand_index.npz"
QUERY_CACHE = ANALYSIS / "eda_out" / "stand_query_cache.pkl"
OUT_DIR = Path(os.environ.get("STAND_ANALYSIS_OUT", Path(__file__).resolve().parent / "out"))

plt.rcParams["font.family"] = "Malgun Gothic"
plt.rcParams["axes.unicode_minus"] = False

CONFIGS = {
    "CLIP(원본사진)": "clip_raw",
    "CLIP(PiDiNet)": "clip_pid",
    "DINOv3(원본사진)": "dino_raw",
    "앙상블(0.3:0.7)": "ens",
    "앙상블+가로세로필터": "ens_filter",
}
UNUSED = {"앙상블+가로세로필터"}   # 채택하지 않는 구성: 그림에서 흑백(회색)으로만 표시
GRAYS = ["#374151", "#6b7280", "#9ca3af", "#d1d5db"]
# 주의: 마지막 구간의 상한이 10**9라서 rank=np.inf(정답이 가로세로 필터에 걸려 후보에서 탈락한 스케치)는
# 어느 구간에도 들어가지 않는다. 그래서 "앙상블+가로세로필터" 막대는 합이 100%가 아니라 92%다(나머지 8%=탈락).
# 필터 없는 구성은 후보 전체를 비교하므로 rank가 항상 유한해 합이 100%다. 의도적으로 np.inf로 바꾸지 않았고,
# 탈락 비율은 ② 그림에 "필터에서 탈락 N%"로 직접 표시한다. Top-k 곡선/표는 탈락을 실패로 세므로 별도 보정이 필요 없다.
BUCKETS = [("1등", 1, 1), ("2~10등", 2, 10), ("11~100등", 11, 100), ("101등 이하", 101, 10**9)]


def find_queries(df, per_label, seed):
    label_of = dict(zip(df["product_id"], df["label"]))
    rows = []
    for f in sorted(SKETCH_DIR.glob("sketch_*.*")):
        m = re.match(r"sketch_(\d+)\.", f.name)
        if m and int(m.group(1)) in label_of:
            rows.append({"file": f, "product_id": int(m.group(1)), "label": label_of[int(m.group(1))]})
    q = pd.DataFrame(rows)
    if per_label:
        q = pd.concat([g.sample(min(len(g), per_label), random_state=seed) for _, g in q.groupby("label")],
                      ignore_index=True)
    return q


def embed_queries(q):
    cache = pickle.loads(QUERY_CACHE.read_bytes()) if QUERY_CACHE.exists() else {}
    for f in q["file"]:
        key = (f.name, f.stat().st_mtime_ns)
        if key not in cache:
            cleaned = _normalize_query_sketch(Image.open(f))
            cache[key] = (clip_embed(cleaned), dinov3_embed(cleaned), aspect_ratio(np.array(cleaned)))
    QUERY_CACHE.write_bytes(pickle.dumps(cache))
    return [cache[(f.name, f.stat().st_mtime_ns)] for f in q["file"]]


def score_all(qc, qd, qr, idx):
    """설정별 (점수 배열, 후보 마스크). ens는 pipeline.search()의 기본 계산과 동일."""
    s_pid = _cosine_all(qc, idx["clip_pid"])
    s_raw = _cosine_all(qc, idx["clip_raw"])
    s_dino = _cosine_all(qd, idx["dino_raw"])
    clip_blend = (1 - RAW_WEIGHT) * s_pid + RAW_WEIGHT * s_raw
    ens = (1 - DINOV3_WEIGHT) * clip_blend + DINOV3_WEIGHT * s_dino
    n = len(ens)
    min_c = 15 if n <= 200 else max(15, int(0.15 * n))
    keep, _ = _filter_with_widening(idx["ratio"], qr, min_candidates=min_c, policy="last_step_exception")
    mask = np.zeros(n, bool)
    mask[keep] = True
    full = np.ones(n, bool)
    return {"clip_raw": (s_raw, full), "clip_pid": (s_pid, full), "dino_raw": (s_dino, full),
            "ens": (ens, full), "ens_filter": (ens, mask)}


def bootstrap_ci(hits, n_boot=2000, seed=0):
    rng = np.random.default_rng(seed)
    hits = np.asarray(hits, float)
    means = [rng.choice(hits, len(hits)).mean() for _ in range(n_boot)]
    return np.percentile(means, [2.5, 97.5])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-label", type=int, default=None)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    df = pd.read_csv(CSV_PATH)
    z = np.load(INDEX_PATH)
    idx = {k: z[k] for k in z.files}
    pos = {int(p): i for i, p in enumerate(idx["ids"])}
    q = find_queries(df, args.per_label, args.seed)
    q = q[q["product_id"].isin(pos)].reset_index(drop=True)
    print(f"카탈로그 {len(idx['ids'])}개 / 쿼리 스케치 {len(q)}개 -> {q['label'].value_counts().to_dict()}")
    emb = embed_queries(q)

    records = []          # 쿼리 x 설정 -> 순위
    correct_scores = {c: [] for c in CONFIGS}
    wrong_scores = {c: [] for c in CONFIGS}
    top1_wrong = []       # 앙상블 기준 1등 상품 index
    for (qc, qd, qr), (_, row) in zip(emb, q.iterrows()):
        t = pos[row["product_id"]]
        scores = score_all(qc, qd, qr, idx)
        rec = {"file": row["file"].name, "product_id": row["product_id"], "label": row["label"]}
        for name, key in CONFIGS.items():
            s, mask = scores[key]
            if not mask[t]:
                rank = np.inf
            else:
                rank = 1 + int((s[mask] > s[t]).sum())
            rec[name] = rank
            correct_scores[name].append(s[t])
            other = mask.copy(); other[t] = False
            wrong_scores[name].append(s[other])
        s, mask = scores["ens"]
        top1_wrong.append(int(np.argmax(np.where(mask, s, -np.inf))))
        records.append(rec)
    res = pd.DataFrame(records)
    res.to_csv(OUT_DIR / "results.csv", index=False, encoding="utf-8-sig")

    # ---- 요약표 (Top-k + 95% 부트스트랩 CI) ----
    lines = [f"쿼리 {len(res)}개 (장 {(res.label == '장스탠드').sum()} / 단 {(res.label == '단스탠드').sum()}), 카탈로그 {len(idx['ids'])}개"]
    for scope, sub in [("전체", res), ("장스탠드", res[res.label == "장스탠드"]), ("단스탠드", res[res.label == "단스탠드"])]:
        lines.append(f"\n[{scope}] n={len(sub)}")
        for name in CONFIGS:
            parts = []
            for k in (1, 5, 10):
                hit = (sub[name] <= k).to_numpy()
                lo, hi = bootstrap_ci(hit)
                parts.append(f"Top-{k} {hit.mean():5.1%} ({lo:4.0%}~{hi:4.0%})")
            lines.append(f"  {name:<16} " + " | ".join(parts) + f" | 중앙순위 {np.median(sub[name][np.isfinite(sub[name])]):.0f}")
    summary = "\n".join(lines)
    print(summary)
    (OUT_DIR / "summary.txt").write_text(summary, encoding="utf-8")

    # ---- ① 정답 vs 오답 유사도 분포 ----
    fig, axes = plt.subplots(1, len(CONFIGS), figsize=(4 * len(CONFIGS), 3.6), sharey=False)
    for ax, name in zip(axes, CONFIGS):
        w = np.concatenate(wrong_scores[name])
        gray = name in UNUSED
        c_wrong, c_right = ("#d1d5db", "#4b5563") if gray else ("#94a3b8", "#dc2626")
        ax.hist(w, bins=50, density=True, alpha=0.6, color=c_wrong, label="오답 상품")
        ax.hist(correct_scores[name], bins=25, density=True, alpha=0.75, color=c_right, label="정답 상품")
        mc, mw = float(np.mean(correct_scores[name])), float(w.mean())
        ax.axvline(mc, color=c_right, ls="--", lw=1); ax.axvline(mw, color="#6b7280" if gray else "#64748b", ls="--", lw=1)
        ax.set_title(f"{name}\n정답 평균 {mc:.3f} · 오답 평균 {mw:.3f} (차이 {mc - mw:+.3f})", fontsize=9,
                     color="#6b7280" if gray else "black")
        ax.set_xlabel("유사도")
    axes[0].legend(fontsize=8)
    fig.suptitle("① 정답 vs 오답 유사도 분포 (겹칠수록 구분이 어려움)")
    fig.tight_layout()
    fig.savefig(OUT_DIR / "1_similarity_distribution.png", dpi=150)
    plt.close(fig)

    # ---- ② 정답 순위 분포 ----
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.2))
    x = np.arange(len(CONFIGS)); bottom = np.zeros(len(CONFIGS))
    colors = ["#16a34a", "#84cc16", "#f59e0b", "#dc2626"]
    is_gray = [n in UNUSED for n in CONFIGS]
    for b, ((lbl, lo, hi), c) in enumerate(zip(BUCKETS, colors)):
        frac = np.array([((res[n] >= lo) & (res[n] <= hi)).mean() for n in CONFIGS])
        bar_colors = [GRAYS[b] if g else c for g in is_gray]
        bars = axes[0].bar(x, frac, bottom=bottom, color=bar_colors, label=lbl)
        for bar, v, g in zip(bars, frac, is_gray):
            if v >= 0.06:
                dark = b < 2 if g else c in ("#16a34a", "#dc2626")
                axes[0].text(bar.get_x() + bar.get_width() / 2, bar.get_y() + v / 2, f"{v:.0%}",
                             ha="center", va="center", fontsize=8, color="white" if dark else "black")
        bottom += frac
    for i, n in enumerate(CONFIGS):     # 필터 탈락(rank=inf)은 어느 구간에도 없어 막대가 100%보다 짧다 (BUCKETS 주석 참고)
        excl = float(np.isinf(res[n]).mean())
        if excl > 0:
            axes[0].text(x[i], bottom[i] + 0.01, f"필터에서 탈락 {excl:.0%}\n(순위 없음)", ha="center", va="bottom",
                         fontsize=7, color="#6b7280")
    axes[0].set_xticks(x); axes[0].set_xticklabels(list(CONFIGS), rotation=20, fontsize=8)
    for t in axes[0].get_xticklabels():
        if t.get_text() in UNUSED:
            t.set_color("#6b7280")
    axes[0].yaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
    axes[0].set_ylim(0, 1.2); axes[0].set_yticks(np.linspace(0, 1, 6))
    axes[0].set_ylabel("스케치 비율"); axes[0].legend(fontsize=8, ncol=4, loc="upper center"); axes[0].set_title("정답 순위 구간별 비율")
    ks = np.arange(1, 101)
    for name in CONFIGS:
        top = {k: (res[name] <= k).mean() for k in (1, 10, 100)}
        axes[1].plot(ks, [(res[name] <= k).mean() for k in ks],
                     **({"color": "#9ca3af", "ls": "--"} if name in UNUSED else {}),
                     label=f"{name} (Top-1 {top[1]:.1%} / Top-10 {top[10]:.1%} / Top-100 {top[100]:.1%})")
    axes[1].set_xscale("log"); axes[1].set_xlabel("k"); axes[1].set_ylabel("Top-k 정확도")
    axes[1].yaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
    axes[1].set_title("Top-k 누적 곡선"); axes[1].legend(fontsize=7, loc="upper left")
    fig.suptitle("② 정답이 몇 등에 나오나")
    fig.tight_layout()
    fig.savefig(OUT_DIR / "2_rank_distribution.png", dpi=150)
    plt.close(fig)

    # ---- ③ 장/단 비교 ----
    fig, ax = plt.subplots(figsize=(9, 4.2))
    w = 0.38
    for j, (lab, col) in enumerate([("장스탠드", "#4338ca"), ("단스탠드", "#d97706")]):
        sub = res[res.label == lab]
        vals = [(sub[n] <= 10).mean() for n in CONFIGS]
        bars = ax.bar(np.arange(len(CONFIGS)) + (j - 0.5) * w, vals, w, color=col, label=f"{lab} (n={len(sub)})")
        for bar, n in zip(bars, CONFIGS):
            if n in UNUSED:
                bar.set_color(GRAYS[1 + 2 * j])     # 장: 진한 회색, 단: 연한 회색
        ax.bar_label(bars, labels=[f"{v:.1%}" for v in vals], padding=2, fontsize=8)
    ax.set_ylim(0, ax.get_ylim()[1] * 1.08)
    ax.yaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
    ax.set_xticks(np.arange(len(CONFIGS))); ax.set_xticklabels(list(CONFIGS), rotation=20, fontsize=8)
    for t in ax.get_xticklabels():
        if t.get_text() in UNUSED:
            t.set_color("#6b7280")
    ax.set_ylabel("Top-10 정확도"); ax.legend(); ax.set_title("③ 장/단스탠드별 Top-10")
    fig.tight_layout()
    fig.savefig(OUT_DIR / "3_label_comparison.png", dpi=150)
    plt.close(fig)

    # ---- ③ 실패 사례 갤러리 (앙상블 기준 정답 순위 나쁜 순) ----
    worst = res.assign(t1=top1_wrong).sort_values("앙상블(0.3:0.7)", ascending=False).head(12)
    fig, axes = plt.subplots(len(worst), 3, figsize=(7.5, 2.4 * len(worst)))
    for r, (_, row) in enumerate(worst.iterrows()):
        pid, wrong_pid = row["product_id"], int(idx["ids"][row["t1"]])
        imgs = [Image.open(SKETCH_DIR / row["file"]),
                Image.open(DATA_ROOT / df.loc[df.product_id == pid, "image_path"].iloc[0]),
                Image.open(DATA_ROOT / df.loc[df.product_id == wrong_pid, "image_path"].iloc[0])]
        titles = [f"스케치 {pid} ({row['label']})", f"정답 (앙상블 {row['앙상블(0.3:0.7)']:.0f}등)", f"1등으로 나온 오답 {wrong_pid}"]
        for c in range(3):
            axes[r, c].imshow(imgs[c]); axes[r, c].axis("off"); axes[r, c].set_title(titles[c], fontsize=7)
    fig.suptitle("③ 실패 사례 (정답 순위가 낮은 순)")
    fig.tight_layout(rect=[0, 0, 1, 0.985])
    fig.savefig(OUT_DIR / "3_failure_gallery.png", dpi=130)
    plt.close(fig)
    print(f"\n저장 위치: {OUT_DIR}")


if __name__ == "__main__":
    main()
