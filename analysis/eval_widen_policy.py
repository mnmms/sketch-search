"""_filter_with_widening policy 비교: narrowest(기존) vs last_step_exception vs widest.

필터탈락 2건(153988: 가장 넓은 tol에서도 정답이 창 밖 / 1964051: 좁은 tol에서 조기종료)의
근본 원인이 서로 달라서 정책도 따로 검증한다. (진단: diagnose_filter2.py)
"""
import pandas as pd
from PIL import Image

from clip_similarity_search import CSV_PATH
from eval_real_sketches import find_sketches
from pipeline import build_index, load_pidinet, search


def run(df, X, H, R, sketches, **kwargs):
    ranks = []
    for product_id, path in sketches:
        match = df.index[df["product_id"] == product_id]
        if len(match) == 0:
            continue
        img = Image.open(path)
        results, n_candidates, q_ratio, used_tol = search(df, X, H, R, img, k=len(df), **kwargs)
        ranked_ids = [r["product_id"] for r in results]
        rank = ranked_ids.index(product_id) + 1 if product_id in ranked_ids else None
        ranks.append((product_id, rank))
    return ranks


def summarize(label, ranks):
    n = len(ranks)
    vals = [r for _, r in ranks if r is not None]
    top1 = sum(1 for r in vals if r == 1)
    top5 = sum(1 for r in vals if r <= 5)
    top10 = sum(1 for r in vals if r <= 10)
    print(f"{label:32s} Top-1 {top1}/{n}({top1/n:.1%})  Top-5 {top5}/{n}({top5/n:.1%})  "
          f"Top-10 {top10}/{n}({top10/n:.1%})  탈락 {n - len(vals)}")
    return {pid: r for pid, r in ranks}


def main():
    df = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
    model = load_pidinet()
    X, H, R = build_index(df, model)
    sketches = find_sketches()
    print(f"손그림 {len(sketches)}개\n")

    watch = (153988, 1964051)
    base = summarize("narrowest (기존 기본값)", run(df, X, H, R, sketches))

    for policy in ("last_step_exception", "widest"):
        ranks = summarize(f"{policy}", run(df, X, H, R, sketches, widen_policy=policy))
        for pid in watch:
            if pid in base:
                print(f"    #{pid}: 기존 {base[pid]} -> {policy} {ranks.get(pid)}")


if __name__ == "__main__":
    main()
