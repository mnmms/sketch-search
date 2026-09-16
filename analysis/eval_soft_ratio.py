"""하드 필터(자동완화) vs 소프트 비율 페널티 비교 -- 필터탈락 2건(153988, 1964051) 구제 시도.

_filter_with_widening이 후보수 조건만 보고 조기종료해 정답을 통째로 걸러내는 버그의
대안으로, 비율을 하드 필터 대신 점수 감점으로 바꾼 use_soft_ratio=True를 여러 가중치로
스윕해 실제 손그림 17개 기준 성능을 비교한다.
"""
import numpy as np
import pandas as pd
from PIL import Image

from clip_similarity_search import CSV_PATH
from eval_real_sketches import find_sketches
from pipeline import build_index, load_pidinet, search


def run(df, X, H, R, sketches, **search_kwargs):
    ranks = []
    for product_id, path in sketches:
        match = df.index[df["product_id"] == product_id]
        if len(match) == 0:
            continue
        img = Image.open(path)
        results, n_candidates, q_ratio, used_tol = search(df, X, H, R, img, k=len(df), **search_kwargs)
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

    baseline = run(df, X, H, R, sketches)
    base_ranks = summarize("현재 기본값 (하드필터+자동완화)", baseline)

    for w in (0.05, 0.1, 0.15, 0.2, 0.3):
        soft = run(df, X, H, R, sketches, use_soft_ratio=True, ratio_penalty_weight=w)
        soft_ranks = summarize(f"소프트 페널티 weight={w}", soft)
        for pid in (153988, 1964051):
            if pid in base_ranks:
                print(f"    #{pid}: 기존 {base_ranks[pid]} -> soft {soft_ranks.get(pid)}")


if __name__ == "__main__":
    main()
