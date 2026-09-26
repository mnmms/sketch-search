"""실패 사례 갤러리: 정답을 못 맞힌 쿼리 중 '유사품형'과 '엉뚱형'을 나눠 대표 사례를 그림으로 저장. (앙상블 배경제거 기준)
실행: python off_target_gallery.py --per-label 112 --seed 0   (결과는 out/n<per-label>/ 에 저장)
"""
import argparse, sys, numpy as np, pandas as pd
from pathlib import Path
from PIL import Image
import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
from analyze_stand import CSV_PATH, INDEX_PATH, SKETCH_DIR, find_queries, embed_queries, score_all
from pipeline import _cosine_all, DINOV3_WEIGHT, RAW_WEIGHT
from clip_similarity_search import DATA_ROOT
plt.rcParams["font.family"] = "Malgun Gothic"
ap = argparse.ArgumentParser(); ap.add_argument("--per-label", type=int, default=112); ap.add_argument("--seed", type=int, default=0)
args = ap.parse_args()
out = HERE / "out" / f"n{args.per_label}"; out.mkdir(parents=True, exist_ok=True); K = 10
df = pd.read_csv(CSV_PATH); z = np.load(INDEX_PATH); idx = {k: z[k] for k in z.files}; rz = np.load(INDEX_PATH.parent / "stand_index_rembg.npz")
ids = idx["ids"]; pos = {int(p): i for i, p in enumerate(ids)}; info = df.set_index("product_id")
q = find_queries(df, args.per_label, args.seed); q = q[q.product_id.isin(pos)].reset_index(drop=True); emb = embed_queries(q); n = len(ids)
nz = lambda x: x / np.linalg.norm(x, axis=1, keepdims=True)
D, C = nz(idx["dino_raw"]), nz(idx["clip_raw"]); PP = .5 * D @ D.T + .5 * C @ C.T; np.fill_diagonal(PP, -np.inf)
pct = np.argsort(np.argsort(PP, axis=1), axis=1) / (n - 2) * 100
rec = []
for (qc, qd, qr), (_, r) in zip(emb, q.iterrows()):
    t = pos[r.product_id]; sc = score_all(qc, qd, qr, idx)
    cb = (1 - RAW_WEIGHT) * _cosine_all(qc, idx["clip_pid"]) + RAW_WEIGHT * _cosine_all(qc, idx["clip_raw"])
    s = (1 - DINOV3_WEIGHT) * cb + DINOV3_WEIGHT * _cosine_all(qd, rz["dino_rembg"])
    rank = 1 + int((s > s[t]).sum()); s2 = s.copy(); s2[t] = -np.inf; top = np.argsort(-s2)[:K]
    rec.append(dict(file=r.file.name, pid=r.product_id, label=r.label, rank=rank, top=top, off=(pct[t, top] < 50).mean(),
                    top1_pct=pct[t, top[0]], top3_pct=pct[t, top[:3]].mean(), s1=s[top[0]]))
R = pd.DataFrame(rec); fail = R[R["rank"] > K].copy()
fail["type"] = np.where(fail.off >= 0.3, "B", "A")
sh = fail.type.value_counts(); lines = [f"정답 실패 쿼리 {len(fail)}개 / {len(R)}개 (앙상블 배경제거, Top-{K})",
    f"유형 A(유사품형: Top-10 중 엉뚱 30% 미만) {sh.get('A',0)}개 = {sh.get('A',0)/len(fail):.0%}",
    f"유형 B(엉뚱형: Top-10 중 엉뚱 30% 이상) {sh.get('B',0)}개 = {sh.get('B',0)/len(fail):.0%}",
    f"전체 {len(R)}개 대비: 정답 Top-10 성공 {(R['rank']<=K).mean():.1%} / 실패-유사품형 {sh.get('A',0)/len(R):.1%} / 실패-엉뚱형 {sh.get('B',0)/len(R):.1%}",
    f"유형 A 중 Top-1 유사도 백분위 중앙값 {fail[fail.type=='A'].top1_pct.median():.0f} / 유형 B {fail[fail.type=='B'].top1_pct.median():.0f}",
    "장/단 분포: " + str(fail.groupby(['type','label']).size().to_dict())]
(out / "off_target_failure_types.txt").write_text("\n".join(lines), encoding="utf-8"); print("\n".join(lines))
def img(p):
    return Image.open(DATA_ROOT / info.loc[int(p), "image_path"]).convert("RGB")
def sk(f):
    return Image.open(SKETCH_DIR / f).convert("RGB")
def gallery(sub, title, fname, n_rows=3):
    fig, ax = plt.subplots(n_rows, 5, figsize=(11, 2.3 * n_rows))
    for i, (_, r) in enumerate(sub.iterrows()):
        cols = [(sk(r.file), "스케치 (" + r.label + ")"), (img(r.pid), f"정답 ({r['rank']}등)")] + [(img(ids[j]), f"Top-{k+1}") for k, j in enumerate(r.top[:3])]
        for c, (im, t) in enumerate(cols):
            ax[i, c].imshow(im); ax[i, c].set_title(t, fontsize=9); ax[i, c].axis("off")
    fig.suptitle(title, fontsize=12); fig.tight_layout(); fig.savefig(out / fname, dpi=130); plt.close(fig)
    return sub
A = fail[fail.type == "A"].sort_values(["top3_pct"], ascending=False)
A = pd.concat([A[A.label == "단스탠드"].head(2), A[A.label == "장스탠드"].head(1)])
B = fail[fail.type == "B"].sort_values("off", ascending=False)
B = pd.concat([B[B.label == "단스탠드"].head(1), B[B.label == "장스탠드"].head(2)])
gallery(A, "유형 A: 정답은 아니지만 정답과 거의 비슷한 상품이 상위에 옴", "13_failure_typeA.png")
gallery(B, "유형 B: 정답과 관련 없는 상품이 상위에 섞임", "14_failure_typeB.png")
R.drop(columns="top").to_csv(out / "off_target_types.csv", index=False, encoding="utf-8-sig")
print(A[["file","label","rank","off","top3_pct"]]); print(B[["file","label","rank","off","top3_pct"]])
