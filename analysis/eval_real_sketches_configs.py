"""실제 손그림 17개로 필터 유무/앙상블 유무 조합별 정확도 비교."""

import numpy as np
import pandas as pd
from PIL import Image

from clip_similarity_search import CSV_PATH
from pipeline import build_index, load_pidinet, search
from eval_real_sketches import find_sketches


def evaluate(df, X, H, R, sketches, use_filter, use_ensemble):
    ranks = []
    n_filtered_out = 0
    for product_id, path in sketches:
        match = df.index[df["product_id"] == product_id]
        if len(match) == 0:
            continue
        img = Image.open(path)
        results, n_candidates, q_ratio, used_tol = search(
            df, X, H, R, img, k=len(df),
            use_attribute_filter=use_filter, use_ensemble=use_ensemble,
        )
        ranked_ids = [r["product_id"] for r in results]
        if product_id in ranked_ids:
            ranks.append(ranked_ids.index(product_id) + 1)
        else:
            ranks.append(None)
            n_filtered_out += 1
    return ranks, n_filtered_out


def summarize(ranks, n_filtered_out, n_total, label):
    numeric = [r for r in ranks if r is not None]
    top1 = sum(1 for r in numeric if r == 1)
    top5 = sum(1 for r in numeric if r <= 5)
    top10 = sum(1 for r in numeric if r <= 10)
    mean_rank = np.mean(numeric) if numeric else float("nan")
    print(f"{label:28s} 평균순위 {mean_rank:6.1f}  Top-1 {top1}/{n_total} ({top1/n_total:.1%})  "
          f"Top-5 {top5}/{n_total} ({top5/n_total:.1%})  Top-10 {top10}/{n_total} ({top10/n_total:.1%})  "
          f"필터탈락 {n_filtered_out}/{n_total}")


if __name__ == "__main__":
    df = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
    model = load_pidinet()
    X, H, R = build_index(df, model)
    sketches = find_sketches()
    n_total = len(sketches)
    print(f"손그림 {n_total}개\n")

    configs = [
        ("필터有 + 앙상블 (현재 기본값)", True, True),
        ("필터無 + 앙상블", False, True),
        ("필터無 + CLIP만", False, False),
        ("필터有 + CLIP만", True, False),
    ]
    for label, use_filter, use_ensemble in configs:
        ranks, n_fail = evaluate(df, X, H, R, sketches, use_filter, use_ensemble)
        summarize(ranks, n_fail, n_total, label)
