"""정답이 있는 쿼리로 파이프라인 3단계(필터無 / 필터有 / 필터+앙상블) 성능 비교.

각 상품 사진을 Canny 엣지로 "가짜 스케치"화해서 쿼리로 쓰고, 그 상품 자기 자신이
전체 135개 카탈로그 중 몇 위로 검색되는지 측정한다. 속성 필터가 정답 자체를
걸러버리는 경우도 별도로 체크한다(필터의 가장 큰 리스크).
"""

import cv2
import numpy as np
import pandas as pd
from PIL import Image

from clip_similarity_search import CSV_PATH, DATA_ROOT
from pipeline import (
    CLIP_WEIGHT, aspect_ratio, build_index,
    clean_and_crop_sketch, clip_embed, hog_embed, load_pidinet, _cosine_all, _filter_with_widening,
)


def fake_sketch_query(image_path) -> Image.Image:
    gray = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
    gray = cv2.resize(gray, (128, 128))
    edges = 255 - cv2.Canny(gray, 80, 160)
    return Image.fromarray(edges)


def rank_of(target_idx: int, order: np.ndarray) -> int | None:
    pos = np.where(order == target_idx)[0]
    return int(pos[0]) + 1 if len(pos) else None


def evaluate(query_indices):
    df = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
    model = load_pidinet()
    X, H, R = build_index(df, model)

    rows = []
    for idx in query_indices:
        row = df.iloc[idx]
        sketch_img = fake_sketch_query(DATA_ROOT / row["image_path"])
        cleaned = clean_and_crop_sketch(sketch_img)
        cleaned_arr = np.array(cleaned)
        q_clip = clip_embed(cleaned)
        q_hog = hog_embed(cleaned_arr)
        q_ratio = aspect_ratio(cleaned_arr)

        # A. 필터 없음, CLIP만 -- 전체 135개 대상
        clip_sims_all = _cosine_all(q_clip, X)
        order_a = np.argsort(-clip_sims_all)
        rank_a = rank_of(idx, order_a)

        # B/C 공통: 속성 필터(자동완화)로 후보 좁히기
        keep, used_tol = _filter_with_widening(R, q_ratio)
        filtered_out = idx not in keep

        if filtered_out:
            rank_b = rank_c = "필터탈락"
        else:
            local_idx = int(np.where(keep == idx)[0][0])
            clip_sims_sub = _cosine_all(q_clip, X[keep])
            order_b = np.argsort(-clip_sims_sub)
            rank_b = rank_of(local_idx, order_b)

            hog_sims_sub = _cosine_all(q_hog, H[keep])
            scores = CLIP_WEIGHT * clip_sims_sub + (1 - CLIP_WEIGHT) * hog_sims_sub
            order_c = np.argsort(-scores)
            rank_c = rank_of(local_idx, order_c)

        rows.append({
            "product_id": row["product_id"],
            "name": row["name"][:24],
            "필터無_CLIP": rank_a,
            "필터有_CLIP": rank_b,
            "필터有_앙상블": rank_c,
            "후보수": len(keep),
            "tolerance": used_tol,
        })

    return pd.DataFrame(rows)


def summarize(col, result, n_total):
    numeric = [r for r in result[col] if isinstance(r, int)]
    n_fail = sum(1 for r in result[col] if r == "필터탈락")
    top1 = sum(1 for r in numeric if r == 1)
    top5 = sum(1 for r in numeric if r <= 5)
    mean_rank = np.mean(numeric) if numeric else float("nan")
    print(f"{col:12s}: 평균순위(유효 {len(numeric)}개) {mean_rank:6.1f}  "
          f"Top-1 {top1}/{n_total} ({top1/n_total:.1%})  "
          f"Top-5 {top5}/{n_total} ({top5/n_total:.1%})  필터탈락 {n_fail}")


if __name__ == "__main__":
    df_len = pd.read_csv(CSV_PATH, encoding="utf-8-sig").shape[0]
    query_indices = list(range(df_len))
    result = evaluate(query_indices)
    result.to_csv("eda_out/eval_pipeline_full.csv", index=False, encoding="utf-8-sig")
    print(result.to_string(index=False))

    print(f"\n=== 전체 {df_len}개 쿼리 요약 ===")
    for col in ["필터無_CLIP", "필터有_CLIP", "필터有_앙상블"]:
        summarize(col, result, df_len)
