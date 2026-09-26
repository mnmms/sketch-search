"""'엉뚱한 결과' 비율 분석: 정답을 못 맞혀도 검색 결과가 유사한 상품인가?

정의(모두 카탈로그 2,375개 안에서 계산, 정답 상품 = 스케치 원본 상품)
 - 카테고리 오류: 결과 상품의 라벨(장/단스탠드)이 스케치와 다름
 - 형태 무관(엉뚱): 결과 상품이 정답 상품과 유사도 하위 50%(카탈로그 전체 중)
     * 정답-결과 유사도는 상품 사진끼리의 코사인(DINOv3 원본 + CLIP 원본 평균)
     * 검색 모델과 같은 계열 임베딩이라 완전히 독립적인 척도는 아님(발표 시 명시)
 - 정답 자신은 제외하고 센다(정답이면 당연히 유사)
선행: build_stand_index.py, build_rembg_index.py (캐시 사용, 새 임베딩 계산 없음)
실행: python analyze_off_target.py --per-label 112 --seed 0
"""
import argparse, os, sys
from pathlib import Path
import numpy as np, pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from analyze_stand import (CSV_PATH, INDEX_PATH, find_queries, embed_queries, score_all, bootstrap_ci)  # noqa
from pipeline import _cosine_all, DINOV3_WEIGHT, RAW_WEIGHT  # noqa

plt.rcParams["font.family"] = "Malgun Gothic"; plt.rcParams["axes.unicode_minus"] = False
REMBG = INDEX_PATH.parent / "stand_index_rembg.npz"
K = 10


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--per-label", type=int, default=112); ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    out = HERE / "out" / f"n{a.per_label}"; out.mkdir(parents=True, exist_ok=True)
    df = pd.read_csv(CSV_PATH)
    z = np.load(INDEX_PATH); idx = {k: z[k] for k in z.files}
    rz = np.load(REMBG); ids = idx["ids"]; assert (rz["ids"] == ids).all() if "ids" in rz.files else True
    lab = dict(zip(df["product_id"], df["label"])); cat_lab = np.array([lab[int(i)] for i in ids])
    pos = {int(p): i for i, p in enumerate(ids)}
    q = find_queries(df, a.per_label, a.seed); q = q[q["product_id"].isin(pos)].reset_index(drop=True)
    emb = embed_queries(q)
    n = len(ids)
    # 상품-상품 유사도(정답 기준 '유사한 정도')
    def norm(x): return x / np.linalg.norm(x, axis=1, keepdims=True)
    D, C = norm(idx["dino_raw"]), norm(idx["clip_raw"])
    PP = 0.5 * (D @ D.T) + 0.5 * (C @ C.T)
    np.fill_diagonal(PP, -np.inf)
    # 정답별: 각 상품이 정답과 얼마나 가까운지의 백분위(0=가장 무관, 100=가장 유사)
    pct = np.argsort(np.argsort(PP, axis=1), axis=1) / (n - 2) * 100  # 대각(-inf)은 최하위로 밀림

    rng = np.random.default_rng(0)
    rows = []
    for (qc, qd, qr), (_, r) in zip(emb, q.iterrows()):
        t = pos[r["product_id"]]; sc = score_all(qc, qd, qr, idx)
        s_pid, s_raw = _cosine_all(qc, idx["clip_pid"]), _cosine_all(qc, idx["clip_raw"])
        s_dino, s_dr = sc["dino_raw"][0], _cosine_all(qd, rz["dino_rembg"])
        clip_blend = (1 - RAW_WEIGHT) * s_pid + RAW_WEIGHT * s_raw
        cfgs = {
            "CLIP(PiDiNet)만": s_pid,
            "DINOv3(원본)만": s_dino,
            "앙상블(원본)": (1 - DINOV3_WEIGHT) * clip_blend + DINOV3_WEIGHT * s_dino,
            "앙상블(배경제거)": (1 - DINOV3_WEIGHT) * clip_blend + DINOV3_WEIGHT * s_dr,
        }
        rand = rng.permutation(n)
        cfgs["무작위(기준선)"] = np.random.default_rng(int(t)).random(n)
        for name, s in cfgs.items():
            s = s.copy(); s[t] = -np.inf  # 정답 자신 제외
            top = np.argsort(-s)[:K]
            full = 1 + int((cfgs[name] > cfgs[name][t]).sum())
            rows.append({"file": r["file"].name, "product_id": r["product_id"], "label": r["label"], "config": name,
                         "answer_rank": full,
                         "cat_wrong": (cat_lab[top] != r["label"]).mean(),
                         "off50": (pct[t, top] < 50).mean(),
                         "off75": (pct[t, top] < 25).mean(),   # 하위 25% = 더 엄격한 '엉뚱'
                         "top1_off50": float(pct[t, top[0]] < 50),
                         "top1_cat_wrong": float(cat_lab[top[0]] != r["label"]),
                         "med_pct": float(np.median(pct[t, top]))})
    R = pd.DataFrame(rows); R.to_csv(out / "off_target_results.csv", index=False, encoding="utf-8-sig")
    order = list(R["config"].unique())
    L = [f"쿼리 {q.shape[0]}개 (장 {(q.label=='장스탠드').sum()} / 단 {(q.label=='단스탠드').sum()}), 카탈로그 {n}개, Top-{K} 결과(정답 자신 제외) 기준", ""]
    def ci(x): lo, hi = bootstrap_ci(x); return f"{np.mean(x):5.1%} ({lo:4.0%}~{hi:4.0%})"
    for scope, sub in [("전체", R), ("장스탠드", R[R.label=="장스탠드"]), ("단스탠드", R[R.label=="단스탠드"])]:
        L.append(f"[{scope}]")
        for c in order:
            g = sub[sub.config == c]
            L.append(f"  {c:14s} 카테고리오류 {ci(g.cat_wrong)} | 엉뚱(하위50%) {ci(g.off50)} | 엉뚱(하위25%) {ci(g.off75)} | 1등 엉뚱 {g.top1_off50.mean():5.1%} | 결과 유사도 중앙백분위 {g.med_pct.mean():.0f}")
        L.append("")
    # 정답 Top-10 밖(정답 실패) 쿼리에서 결과가 유사한가
    L.append("[정답 실패(정답이 Top-10 밖) 쿼리만 — 그래도 유사 상품을 가져왔나]")
    for c in order:
        g = R[(R.config == c) & (R.answer_rank > K)]
        L.append(f"  {c:14s} 실패 쿼리 {len(g)}개 ({len(g)/q.shape[0]:.0%}) | 카테고리오류 {g.cat_wrong.mean():5.1%} | 엉뚱(하위50%) {g.off50.mean():5.1%} | 결과 중앙백분위 {g.med_pct.mean():.0f}")
    L.append("")
    L.append("[쿼리 단위: Top-10 중 엉뚱(하위50%)이 0개 / 3개 이상 / 5개 이상인 쿼리 비율]")
    for c in order:
        g = R[R.config == c]
        L.append(f"  {c:14s} 0개 {(g.off50==0).mean():5.1%} | 3개 이상 {(g.off50>=0.3).mean():5.1%} | 5개 이상 {(g.off50>=0.5).mean():5.1%} | Top-10 전부 엉뚱 {(g.off50==1).mean():5.1%}")
    (out / "off_target_summary.txt").write_text("\n".join(L), encoding="utf-8"); print("\n".join(L))
    # 그림: 구성별 엉뚱 비율
    cs = [c for c in order]
    fig, ax = plt.subplots(1, 2, figsize=(11, 4))
    for k, (col, title) in enumerate([("cat_wrong", "카테고리 오류 (장↔단)"), ("off50", "엉뚱한 결과 (정답과 하위 50% 유사도)")]):
        v = [R[R.config == c][col].mean() * 100 for c in cs]
        ax[k].bar(cs, v, color=["#bbb", "#9db4d3", "#5b8bd6", "#2f5fb3", "#ddd"]); ax[k].set_title(f"Top-{K} 중 {title} 비율(%)")
        ax[k].tick_params(axis="x", rotation=25)
        for i, x in enumerate(v): ax[k].text(i, x + 0.5, f"{x:.1f}", ha="center")
    fig.tight_layout(); fig.savefig(out / "12_off_target.png", dpi=150)

if __name__ == "__main__":
    main()
