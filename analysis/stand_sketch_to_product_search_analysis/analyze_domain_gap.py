"""스케치와 상품 사진의 도메인 갭 시각화(PCA) + 수치.

정답 상품이 있는 손스케치마다 (손그림, 정답 상품의 원본 사진, 전처리한 사진)의 임베딩을 2차원(PCA)에 찍어서,
"손그림과 사진이 컴퓨터 눈에 서로 다른 동네에 있는지", "전처리(PiDiNet 스케치화 / 배경 제거)로 손그림 쪽에 가까워지는지"를 본다.
PCA는 2차원으로 눌러 찍은 그림이라 거리가 왜곡될 수 있어서, 원래 차원에서 잰 유사도 숫자를 같이 낸다.

선행: build_stand_index.py, build_rembg_index.py
실행: STAND_ANALYSIS_OUT=... python analyze_domain_gap.py --per-label 88   (보통은 run_all.py가 호출)
"""
import argparse
import sys
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd
from sklearn.decomposition import PCA

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from analyze_stand import CSV_PATH, INDEX_PATH, OUT_DIR, embed_queries, find_queries  # noqa: E402

REMBG_PATH = INDEX_PATH.parent / "stand_index_rembg.npz"
STYLE = {"손그림": ("#dc2626", "o"), "원본사진": ("#2563eb", "s"), "PiDiNet스케치": ("#16a34a", "^"), "배경제거사진": ("#16a34a", "^")}


def unit(M):
    return M / (np.linalg.norm(M, axis=1, keepdims=True) + 1e-8)


def boot_ci(v, n=2000, seed=0):
    rng = np.random.default_rng(seed)
    m = [rng.choice(v, len(v)).mean() for _ in range(n)]
    return np.percentile(m, [2.5, 97.5])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-label", type=int, default=None)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    df = pd.read_csv(CSV_PATH)
    z = np.load(INDEX_PATH); idx = {k: z[k] for k in z.files}
    r = np.load(REMBG_PATH); rpos = {int(p): i for i, p in enumerate(r["ids"])}
    rembg = r["dino_rembg"][[rpos[int(p)] for p in idx["ids"]]]
    pos = {int(p): i for i, p in enumerate(idx["ids"])}

    q = find_queries(df, args.per_label, args.seed)
    q = q[q.product_id.isin(pos)].reset_index(drop=True)
    emb = embed_queries(q)
    t = np.array([pos[p] for p in q.product_id])
    sk_clip, sk_dino = unit(np.vstack([e[0] for e in emb])), unit(np.vstack([e[1] for e in emb]))

    spaces = {
        "CLIP": (sk_clip, [("원본사진", unit(idx["clip_raw"][t])), ("PiDiNet스케치", unit(idx["clip_pid"][t]))]),
        "DINOv3": (sk_dino, [("원본사진", unit(idx["dino_raw"][t])), ("배경제거사진", unit(rembg[t]))]),
    }

    lines = [f"스케치 {len(q)}개 (장 {(q.label == '장스탠드').sum()} / 단 {(q.label == '단스탠드').sum()})"]
    fig, axes = plt.subplots(1, 2, figsize=(14, 6))
    plt.rcParams["font.family"] = "Malgun Gothic"; plt.rcParams["axes.unicode_minus"] = False
    for ax, (name, (sk, photos)) in zip(axes, spaces.items()):
        groups = [("손그림", sk)] + photos
        allv = np.vstack([g[1] for g in groups])
        pca = PCA(n_components=2, random_state=0); xy = pca.fit_transform(allv)
        off = 0
        lines.append(f"\n[{name} 임베딩 공간] PCA 2축이 담은 정보: {pca.explained_variance_ratio_.sum():.1%} (나머지는 그림에 안 보임)")
        for gname, vec in groups:
            pts = xy[off: off + len(vec)]; off += len(vec)
            col, mk = STYLE[gname]
            ax.scatter(pts[:, 0], pts[:, 1], s=22, alpha=0.55, c=col, marker=mk, label=f"{gname} (n={len(vec)})", edgecolors="none")
        off = 0
        for gname, vec in groups:
            c = xy[off: off + len(vec)].mean(0); off += len(vec)
            ax.scatter(*c, s=260, c=STYLE[gname][0], marker="X", edgecolors="black", linewidths=1.2, zorder=5)
        ax.set_title(f"{name} 임베딩 공간 (X = 각 무리의 중심)", fontsize=12)
        ax.set_xlabel(f"PC1 ({pca.explained_variance_ratio_[0]:.0%})"); ax.set_ylabel(f"PC2 ({pca.explained_variance_ratio_[1]:.0%})")
        ax.legend(fontsize=9, loc="best")
        # 원래 차원에서 잰 유사도 (정답 상품 사진과의 유사도)
        cen_sk = sk.mean(0)
        for gname, vec in photos:
            pair = (sk * vec).sum(1)
            lo, hi = boot_ci(pair)
            cen = float(np.dot(cen_sk, vec.mean(0)) / (np.linalg.norm(cen_sk) * np.linalg.norm(vec.mean(0))))
            lines.append(f"  손그림 vs {gname}: 정답 상품과의 유사도 평균 {pair.mean():.3f} (95% CI {lo:.3f}~{hi:.3f}) / 무리 중심끼리의 유사도 {cen:.3f}")
    fig.suptitle(f"손그림과 상품 사진은 컴퓨터 눈에 얼마나 다를까 (스케치 {len(q)}개, 정답 상품 기준)", fontsize=13)
    fig.tight_layout(rect=[0, 0, 1, 0.97])
    fig.savefig(OUT_DIR / "11_domain_gap_pca.png", dpi=150)
    plt.close(fig)
    text = "\n".join(lines)
    print(text)
    (OUT_DIR / "domain_gap_summary.txt").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
