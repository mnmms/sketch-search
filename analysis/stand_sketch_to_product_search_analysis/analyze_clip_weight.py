"""CLIP이 정말 필요한가: DINOv3 가중치(w)를 0~1로 바꿔가며 정확도 곡선을 그린다.

score = (1-w) * CLIP(PiDiNet+원본 혼합) + w * DINOv3   (w=0: CLIP만, w=1: DINOv3만, 현재 기본값 w=0.7)
DINOv3 입력은 원본사진 / 배경제거 사진 두 가지를 비교한다.

선행: build_stand_index.py, build_rembg_index.py
실행: STAND_ANALYSIS_OUT=... python analyze_clip_weight.py --per-label 88   (보통은 run_all.py가 호출)
"""
import argparse
import sys
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from analyze_stand import INDEX_PATH, OUT_DIR, CSV_PATH, bootstrap_ci, embed_queries, find_queries  # noqa: E402
from pipeline import DINOV3_WEIGHT, RAW_WEIGHT, _cosine_all  # noqa: E402

REMBG_PATH = INDEX_PATH.parent / "stand_index_rembg.npz"
WS = np.round(np.linspace(0, 1, 11), 2)
SOURCES = {"DINOv3 원본사진": "dino_raw", "DINOv3 배경제거": "dino_rembg"}
COLORS = {"DINOv3 원본사진": "#64748b", "DINOv3 배경제거": "#16a34a"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-label", type=int, default=None)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    df = pd.read_csv(CSV_PATH)
    z = np.load(INDEX_PATH); idx = {k: z[k] for k in z.files}
    r = np.load(REMBG_PATH)
    rpos = {int(p): i for i, p in enumerate(r["ids"])}
    dino = {"dino_raw": idx["dino_raw"], "dino_rembg": r["dino_rembg"][[rpos[int(p)] for p in idx["ids"]]]}
    pos = {int(p): i for i, p in enumerate(idx["ids"])}

    q = find_queries(df, args.per_label, args.seed)
    q = q[q["product_id"].isin(pos)].reset_index(drop=True)
    emb = embed_queries(q)

    ranks = {s: np.zeros((len(WS), len(q))) for s in SOURCES}
    for j, ((qc, qd, _), (_, row)) in enumerate(zip(emb, q.iterrows())):
        t = pos[row["product_id"]]
        clip_blend = (1 - RAW_WEIGHT) * _cosine_all(qc, idx["clip_pid"]) + RAW_WEIGHT * _cosine_all(qc, idx["clip_raw"])
        for s, key in SOURCES.items():
            s_d = _cosine_all(qd, dino[key])
            for i, w in enumerate(WS):
                sc = (1 - w) * clip_blend + w * s_d
                ranks[s][i, j] = 1 + int((sc > sc[t]).sum())

    labels = q["label"].to_numpy()
    out = [f"쿼리 {len(q)}개 (장 {(labels == '장스탠드').sum()} / 단 {(labels == '단스탠드').sum()}), 카탈로그 {len(idx['ids'])}개",
           f"현재 기본값: DINOv3 가중치 {DINOV3_WEIGHT}"]
    for scope, sel in [("전체", np.ones(len(q), bool)), ("장스탠드", labels == "장스탠드"), ("단스탠드", labels == "단스탠드")]:
        out.append(f"\n[{scope}] n={sel.sum()}  Top-10 정확도 (DINOv3 가중치별)")
        out.append("  w      " + "  ".join(f"{w:5.1f}" for w in WS))
        for s in SOURCES:
            out.append(f"  {s:<14}" + "  ".join(f"{(ranks[s][i, sel] <= 10).mean():5.1%}" for i in range(len(WS))))
    out.append("\n[CLIP을 섞는 게 도움이 되나] 각 w를 w=1.0(DINOv3만)과 짝지어 비교한 Top-10 차이 (95% CI, 0을 포함하면 차이 없음)")
    rng = np.random.default_rng(0)
    for s in SOURCES:
        base = ranks[s][-1] <= 10
        for w in (0.3, 0.5, 0.7, 0.9):
            d = (ranks[s][list(WS).index(w)] <= 10).astype(float) - base
            bs = [rng.choice(d, len(d)).mean() for _ in range(3000)]
            lo, hi = np.percentile(bs, [2.5, 97.5])
            out.append(f"  {s:<14} w={w}: {d.mean():+.1%}  (95% CI {lo:+.1%} ~ {hi:+.1%})")
        best = int(np.argmax([(ranks[s][i] <= 10).mean() for i in range(len(WS))]))
        out.append(f"  {s:<14} 이 표본에서 Top-10이 가장 높은 w = {WS[best]} (표본 우연일 수 있어 참고만)")
    text = "\n".join(out)
    print(text)
    (OUT_DIR / "clip_weight_summary.txt").write_text(text, encoding="utf-8")

    fig, axes = plt.subplots(1, 3, figsize=(15, 4.3), sharex=True)
    for ax, k in zip(axes, (1, 5, 10)):
        for s in SOURCES:
            m = np.array([(ranks[s][i] <= k).mean() for i in range(len(WS))])
            ci = np.array([bootstrap_ci((ranks[s][i] <= k).astype(float), n_boot=1000) for i in range(len(WS))])
            ax.plot(WS, m, "-o", ms=4, color=COLORS[s], label=s)
            ax.fill_between(WS, ci[:, 0], ci[:, 1], color=COLORS[s], alpha=0.15)
        ax.axvline(DINOV3_WEIGHT, color="r", ls=":", lw=1)
        ax.text(DINOV3_WEIGHT, ax.get_ylim()[1], " 현재 0.7", color="r", fontsize=8, va="top")
        ax.set_xticks(WS[::2]); ax.set_xticklabels(["0\n(CLIP만)"] + [f"{w:g}" for w in WS[2:-1:2]] + ["1\n(DINOv3만)"])
        ax.set_title(f"Top-{k}"); ax.set_xlabel("DINOv3를 얼마나 믿나 (w)")
    axes[0].set_ylabel("정답이 k등 안에 든 비율"); axes[0].legend(fontsize=8)
    fig.suptitle(f"CLIP 가중치 스윕 (스케치 {len(q)}개, 음영=95% CI)")
    fig.tight_layout(); fig.savefig(OUT_DIR / "8_clip_weight_sweep.png", dpi=150); plt.close(fig)

    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), sharey=True)
    for ax, lab in zip(axes, ("장스탠드", "단스탠드")):
        sel = labels == lab
        for s in SOURCES:
            ax.plot(WS, [(ranks[s][i, sel] <= 10).mean() for i in range(len(WS))], "-o", ms=4, color=COLORS[s], label=s)
        ax.axvline(DINOV3_WEIGHT, color="r", ls=":", lw=1)
        ax.set_title(f"{lab} (n={sel.sum()})"); ax.set_xlabel("DINOv3 가중치 w")
    axes[0].set_ylabel("Top-10 정확도"); axes[0].legend(fontsize=8)
    fig.tight_layout(); fig.savefig(OUT_DIR / "8b_clip_weight_by_label.png", dpi=150); plt.close(fig)
    print(f"저장: {OUT_DIR}")


if __name__ == "__main__":
    main()
