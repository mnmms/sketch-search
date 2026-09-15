"""data/hand_sketch_targets/sketch_{product_id}.* 실제 손그림들로 카탈로그 검색 순위 검증.

파일명에서 product_id를 뽑아 정답으로 삼고, 파이프라인(속성필터+CLIP·HOG 앙상블)으로
전체 135개 카탈로그 중 몇 위로 검색되는지 측정한다.
"""

import re
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image

from clip_similarity_search import CSV_PATH
from pipeline import build_index, load_pidinet, search

TARGET_DIR = Path(__file__).resolve().parents[1] / "data" / "hand_sketch_targets"


def find_sketches():
    pattern = re.compile(r"sketch_(\d+)")
    items = []
    for p in sorted(TARGET_DIR.glob("sketch_*")):
        if p.suffix.lower() not in (".jpg", ".jpeg", ".png"):
            continue
        m = pattern.search(p.stem)
        if m:
            items.append((int(m.group(1)), p))
    return items


def main():
    df = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
    model = load_pidinet()
    X, H, R = build_index(df, model)

    sketches = find_sketches()
    print(f"손그림 {len(sketches)}개 발견\n")

    rows = []
    for product_id, path in sketches:
        match = df.index[df["product_id"] == product_id]
        if len(match) == 0:
            print(f"#{product_id} ({path.name}): 카탈로그에 없음 -- 건너뜀")
            continue

        img = Image.open(path)
        results, n_candidates, q_ratio, used_tol = search(df, X, H, R, img, k=len(df))
        ranked_ids = [r["product_id"] for r in results]
        rank = ranked_ids.index(product_id) + 1 if product_id in ranked_ids else None

        name = df.loc[match[0], "name"][:26]
        rows.append({"product_id": product_id, "name": name, "rank": rank, "후보수": n_candidates})
        mark = "OK" if rank and rank <= 5 else ("Top10" if rank and rank <= 10 else "")
        print(f"#{product_id} {name:26s} 순위 {rank!s:>4s} / {n_candidates}개 후보  {mark}")

    result_df = pd.DataFrame(rows)
    result_df.to_csv("eda_out/eval_real_sketches.csv", index=False, encoding="utf-8-sig")

    ranks = [r for r in result_df["rank"] if r is not None]
    n = len(result_df)
    top1 = sum(1 for r in ranks if r == 1)
    top5 = sum(1 for r in ranks if r <= 5)
    top10 = sum(1 for r in ranks if r <= 10)
    print(f"\n=== 실제 손그림 {n}개 요약 ===")
    print(f"평균 순위: {np.mean(ranks):.1f}")
    print(f"Top-1: {top1}/{n} ({top1/n:.1%})")
    print(f"Top-5: {top5}/{n} ({top5/n:.1%})")
    print(f"Top-10: {top10}/{n} ({top10/n:.1%})")


if __name__ == "__main__":
    main()
