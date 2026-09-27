"""실패 원인 분석: (A) 허브 상품, (B) 사진 종류(배경)와 순위, (C) 배경 제거 효과, (D) 가로세로필터가 손해인 이유.

선행: build_stand_index.py, build_rembg_index.py
실행: cd analysis/stand_sketch_to_product_search_analysis && python analyze_failures.py [--per-label N]
결과: out/4_hubs.png, 5_photo_type_rembg.png, 6_rembg_topk.png, 7_ratio_filter.png, failures_summary.txt, hubs.csv
스케치가 늘어도 그대로 다시 실행하면 된다(analyze_stand.py와 같은 스케치 탐색/캐시 사용).
"""
import argparse
import sys
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd
from PIL import Image

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from analyze_stand import INDEX_PATH, OUT_DIR, CSV_PATH, bootstrap_ci, embed_queries, find_queries  # noqa: E402
from clip_similarity_search import DATA_ROOT  # noqa: E402
from pipeline import DINOV3_WEIGHT, RAW_WEIGHT, _cosine_all, _filter_with_widening  # noqa: E402

REMBG_PATH = INDEX_PATH.parent / "stand_index_rembg.npz"
W = DINOV3_WEIGHT
BASE = "앙상블(원본)"
NAMES = ["DINOv3(원본)", "DINOv3(배경제거)", BASE, "앙상블(DINOv3 배경제거)", "앙상블(원본+배경제거 평균)",
         "앙상블+가로세로필터(PiDiNet 가로세로)", "앙상블+가로세로필터(알파마스크 가로세로)"]


def rank_of(s, t, mask=None):
    if mask is None:
        return 1 + int((s > s[t]).sum())
    return np.inf if not mask[t] else 1 + int((s[mask] > s[t]).sum())


def paired_bootstrap_diff(hit_a, hit_b, n_boot=3000, seed=0):
    rng = np.random.default_rng(seed)
    d = np.asarray(hit_a, float) - np.asarray(hit_b, float)
    m = [rng.choice(d, len(d)).mean() for _ in range(n_boot)]
    return d.mean(), np.percentile(m, [2.5, 97.5])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-label", type=int, default=None)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    df = pd.read_csv(CSV_PATH)
    z = np.load(INDEX_PATH)
    idx = {k: z[k] for k in z.files}
    r = np.load(REMBG_PATH)
    rpos = {int(p): i for i, p in enumerate(r["ids"])}
    perm = [rpos[int(p)] for p in idx["ids"]]
    rz = {k: r[k][perm] for k in r.files}
    pos = {int(p): i for i, p in enumerate(idx["ids"])}
    n = len(idx["ids"])
    name_of, path_of = dict(zip(df.product_id, df.name)), dict(zip(df.product_id, df.image_path))

    q = find_queries(df, args.per_label, args.seed)
    q = q[q["product_id"].isin(pos)].reset_index(drop=True)
    emb = embed_queries(q)
    min_c = max(15, int(0.15 * n))

    rows, top1_cnt, top10_cnt = [], np.zeros(n, int), np.zeros(n, int)
    for (qc, qd, qr), (_, row) in zip(emb, q.iterrows()):
        t = pos[row["product_id"]]
        clip_blend = (1 - RAW_WEIGHT) * _cosine_all(qc, idx["clip_pid"]) + RAW_WEIGHT * _cosine_all(qc, idx["clip_raw"])
        s_d, s_dr = _cosine_all(qd, idx["dino_raw"]), _cosine_all(qd, rz["dino_rembg"])
        ens = (1 - W) * clip_blend + W * s_d
        ens_rm = (1 - W) * clip_blend + W * s_dr
        ens_both = (1 - W) * clip_blend + W * (s_d + s_dr) / 2
        keep_p, tol_p = _filter_with_widening(idx["ratio"], qr, min_candidates=min_c, policy="last_step_exception")
        keep_a, tol_a = _filter_with_widening(rz["ratio_alpha"], qr, min_candidates=min_c, policy="last_step_exception")
        mp, ma = np.zeros(n, bool), np.zeros(n, bool)
        mp[keep_p], ma[keep_a] = True, True
        rec = {"file": row["file"].name, "product_id": row["product_id"], "label": row["label"],
               "q_ratio": qr, "ratio_pid": idx["ratio"][t], "ratio_alpha": rz["ratio_alpha"][t],
               "bg_frac": rz["bg_frac"][t], "top1": int(np.argmax(ens)),
               "kept_pid": len(keep_p), "kept_alpha": len(keep_a), "in_kept_pid": bool(mp[t]), "in_kept_alpha": bool(ma[t]),
               NAMES[0]: rank_of(s_d, t), NAMES[1]: rank_of(s_dr, t), NAMES[2]: rank_of(ens, t),
               NAMES[3]: rank_of(ens_rm, t), NAMES[4]: rank_of(ens_both, t),
               NAMES[5]: rank_of(ens, t, mp), NAMES[6]: rank_of(ens, t, ma)}
        rows.append(rec)
        top1_cnt[np.argmax(ens)] += 1
        top10_cnt[np.argsort(-ens)[:10]] += 1
    res = pd.DataFrame(rows)
    res.to_csv(OUT_DIR / "failures_results.csv", index=False, encoding="utf-8-sig")
    out = [f"쿼리 {len(res)}개 (장 {(res.label == '장스탠드').sum()} / 단 {(res.label == '단스탠드').sum()}), 카탈로그 {n}개"]

    # ---------- (A) 허브 ----------
    order = np.argsort(-top1_cnt)[:10]
    hubs = pd.DataFrame({"product_id": idx["ids"][order], "top1_횟수": top1_cnt[order], "top10_횟수": top10_cnt[order],
                         "bg_frac": rz["bg_frac"][order], "name": [name_of[int(p)][:30] for p in idx["ids"][order]]})
    hubs.to_csv(OUT_DIR / "hubs.csv", index=False, encoding="utf-8-sig")
    top5_share = top1_cnt[order[:5]].sum() / len(res)
    out += ["\n[A] 허브 상품 (앙상블 1등으로 가장 많이 뽑힌 상품)",
            f"  기대값: 상품당 평균 1등 횟수 {len(res) / n:.2f}회. 상위 5개 상품이 전체 1등의 {top5_share:.1%}를 차지",
            hubs.to_string(index=False),
            f"  (참고) 1등으로 한 번이라도 뽑힌 상품 {int((top1_cnt > 0).sum())}개 / 10위 안에 한 번이라도 든 상품 {int((top10_cnt > 0).sum())}개"]
    fig, axes = plt.subplots(2, 6, figsize=(15, 6))
    for c, i in enumerate(order[:6]):
        axes[0, c].imshow(Image.open(DATA_ROOT / path_of[int(idx["ids"][i])])); axes[0, c].axis("off")
        axes[0, c].set_title(f"{int(idx['ids'][i])}\n1등 {top1_cnt[i]}회 / 10위내 {top10_cnt[i]}회", fontsize=8)
    for ax in axes[1]:
        ax.axis("off")
    ax = fig.add_subplot(2, 1, 2)
    ax.bar(range(30), np.sort(top1_cnt)[::-1][:30], color="#dc2626")
    ax.axhline(len(res) / n, color="k", ls="--", label=f"균등하게 나뉜다면 (상품당 {len(res) / n:.2f}회)")
    ax.set_xlabel("상품 (1등 횟수 순)"); ax.set_ylabel("1등으로 뽑힌 횟수"); ax.legend()
    fig.suptitle("A. 허브 상품: 특정 상품이 여러 스케치의 1등 오답을 독차지하나")
    fig.tight_layout(); fig.savefig(OUT_DIR / "4_hubs.png", dpi=130); plt.close(fig)

    # ---------- (B),(C) 사진 종류와 배경 제거 ----------
    res["bg_q"] = pd.qcut(res["bg_frac"], 4, labels=["배경 적음(Q1)", "Q2", "Q3", "배경 많음(Q4)"])
    rho = res[["bg_frac", BASE]].replace(np.inf, np.nan).corr(method="spearman").iloc[0, 1]
    out += ["\n[B] 정답 상품 사진의 배경 비율(bg_frac)과 순위",
            f"  스피어만 상관(배경 비율 vs 정답 순위) = {rho:.2f}  (양수면 배경이 많을수록 순위가 나빠짐)"]
    tb = res.groupby("bg_q", observed=True).apply(lambda g: pd.Series({
        "n": len(g), "bg_frac 범위": f"{g.bg_frac.min():.2f}~{g.bg_frac.max():.2f}",
        "Top-10(원본)": (g[BASE] <= 10).mean(), "Top-10(배경제거)": (g[NAMES[3]] <= 10).mean(),
        "중앙순위(원본)": g[BASE].median(), "중앙순위(배경제거)": g[NAMES[3]].median()}))
    out.append(tb.to_string(float_format=lambda v: f"{v:.2f}"))
    fig, ax = plt.subplots(figsize=(8, 4))
    xs = np.arange(4)
    ax.bar(xs - 0.2, [(g[BASE] <= 10).mean() for _, g in res.groupby("bg_q", observed=True)], 0.4, label="앙상블(원본)", color="#94a3b8")
    ax.bar(xs + 0.2, [(g[NAMES[3]] <= 10).mean() for _, g in res.groupby("bg_q", observed=True)], 0.4, label="앙상블(DINOv3 배경제거)", color="#16a34a")
    ax.set_xticks(xs); ax.set_xticklabels(list(res["bg_q"].cat.categories)); ax.set_ylabel("Top-10 정확도")
    ax.set_title("B/C. 정답 상품 사진의 배경 비율별 Top-10"); ax.legend()
    fig.tight_layout(); fig.savefig(OUT_DIR / "5_photo_type_rembg.png", dpi=150); plt.close(fig)

    out.append("\n[C] 배경 제거 + 가로세로필터 비교 (95% 부트스트랩 CI)")
    for scope, sub in [("전체", res), ("장스탠드", res[res.label == "장스탠드"]), ("단스탠드", res[res.label == "단스탠드"])]:
        out.append(f"  [{scope}] n={len(sub)}")
        for nm in NAMES:
            parts = []
            for k in (1, 5, 10):
                hit = (sub[nm] <= k).to_numpy(); lo, hi = bootstrap_ci(hit)
                parts.append(f"Top-{k} {hit.mean():5.1%} ({lo:4.0%}~{hi:4.0%})")
            out.append(f"    {nm:<26} " + " | ".join(parts) + f" | 중앙순위 {res.loc[sub.index, nm].replace(np.inf, np.nan).median():.0f}")
    out.append("  기준(앙상블(원본)) 대비 Top-10 차이 (짝지은 부트스트랩, 0을 포함하면 유의하지 않음)")
    for nm in NAMES:
        if nm != BASE:
            d, (lo, hi) = paired_bootstrap_diff((res[nm] <= 10), (res[BASE] <= 10))
            out.append(f"    {nm:<26} {d:+.1%}  (95% CI {lo:+.1%} ~ {hi:+.1%})")
    fig, ax = plt.subplots(figsize=(11, 4.2))
    for j, k in enumerate((1, 5, 10)):
        vals = [(res[nm] <= k).mean() for nm in NAMES]
        ci = np.array([bootstrap_ci((res[nm] <= k).to_numpy()) for nm in NAMES])
        ax.bar(np.arange(len(NAMES)) + (j - 1) * 0.27, vals, 0.27, label=f"Top-{k}",
               yerr=[np.array(vals) - ci[:, 0], ci[:, 1] - np.array(vals)], capsize=2)
    ax.set_xticks(np.arange(len(NAMES))); ax.set_xticklabels(NAMES, rotation=18, fontsize=7); ax.legend()
    ax.set_title("C. 배경 제거 / 가로세로필터 변형별 정확도 (오차막대=95% CI)")
    fig.tight_layout(); fig.savefig(OUT_DIR / "6_rembg_topk.png", dpi=150); plt.close(fig)

    # ---------- (D) 가로세로필터 ----------
    lg = lambda a, b: np.log2(a / b)
    d_pid, d_alpha = lg(res.ratio_pid, res.q_ratio), lg(res.ratio_alpha, res.q_ratio)
    out += ["\n[D] 가로세로필터가 정답을 얼마나 걸러내나 (필터 후 후보 수는 최소 " + f"{min_c}개 보장)",
            f"  PiDiNet 가로세로 필터: 정답 탈락 {(~res.in_kept_pid).mean():.1%} ({(~res.in_kept_pid).sum()}개), 평균 후보 {res.kept_pid.mean():.0f}개",
            f"  알파마스크 가로세로 필터: 정답 탈락 {(~res.in_kept_alpha).mean():.1%} ({(~res.in_kept_alpha).sum()}개), 평균 후보 {res.kept_alpha.mean():.0f}개",
            f"  스케치 비율 vs 정답상품 비율의 오차 |log2 비| 중앙값: PiDiNet {d_pid.abs().median():.2f} / 알파마스크 {d_alpha.abs().median():.2f}",
            f"  (참고) 오차 0.2 이내 비율: PiDiNet {(d_pid.abs() <= 0.2).mean():.1%} / 알파마스크 {(d_alpha.abs() <= 0.2).mean():.1%}",
            f"  스케치 비율과 정답상품 비율의 상관(log2): PiDiNet {np.corrcoef(np.log2(res.q_ratio), np.log2(res.ratio_pid))[0, 1]:.2f} / 알파마스크 {np.corrcoef(np.log2(res.q_ratio), np.log2(res.ratio_alpha))[0, 1]:.2f}"]
    fig, axes = plt.subplots(1, 4, figsize=(19, 4.2))
    for ax, col, title in [(axes[0], "ratio_pid", "PiDiNet 스케치 비율"), (axes[1], "ratio_alpha", "알파마스크 가로세로")]:
        for lab, c in [("장스탠드", "#4338ca"), ("단스탠드", "#d97706")]:
            s = res[res.label == lab]
            ax.scatter(np.log2(s.q_ratio), np.log2(s[col]), s=14, alpha=0.6, color=c, label=lab)
        lim = [-3.5, 2.5]; ax.plot(lim, lim, "k--", lw=0.8); ax.set_xlim(lim); ax.set_ylim(lim)
        ax.set_xlabel("스케치 log2(가로/세로)"); ax.set_ylabel(f"정답 상품 {title} log2"); ax.set_title(f"정답 상품 비율 vs 스케치 비율 ({title})", fontsize=9); ax.legend(fontsize=8)
    axes[2].hist([d_pid.abs(), d_alpha.abs()], bins=30, label=["PiDiNet", "알파마스크"], color=["#94a3b8", "#16a34a"])
    for tol in (0.2, 0.35, 0.6):
        axes[2].axvline(tol, color="r", ls=":", lw=1)
    axes[2].set_xlabel("|log2(상품 비율 / 스케치 비율)|  (점선=필터 허용폭 0.2/0.35/0.6)"); axes[2].set_title("정답 상품의 비율 오차", fontsize=9); axes[2].legend()
    cat_lab = df.set_index("product_id").loc[idx["ids"], "label"].to_numpy()
    for lab, c in [("장스탠드", "#4338ca"), ("단스탠드", "#d97706")]:
        axes[3].hist(np.log2(rz["ratio_alpha"][cat_lab == lab]), bins=40, alpha=0.6, color=c, label=lab, density=True)
    axes[3].set_xlabel("카탈로그 상품 log2(가로/세로) (알파마스크)"); axes[3].set_title("장/단스탠드 비율 분포", fontsize=9); axes[3].legend()
    fig.suptitle("D. 가로세로필터 진단")
    fig.tight_layout(); fig.savefig(OUT_DIR / "7_ratio_filter.png", dpi=140); plt.close(fig)

    text = "\n".join(out)
    print(text)
    (OUT_DIR / "failures_summary.txt").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
