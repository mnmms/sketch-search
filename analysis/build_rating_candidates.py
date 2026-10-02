"""정성평가 라벨링(rating_app.py) 후보 생성: 손그림마다 현재 모델 Top-5 + 정답 상품(Top-5 밖이면 추가).

카탈로그/손그림은 어댑터 학습(train_adapter_stand.py)과 같은 장820+단820, 손그림 233개.
점수는 서비스와 같은 CLIP 0.3 + DINOv3 0.7, CLIP은 어댑터 없는 원본(학습 시작점 기준으로 평가받아야 함).
후보 순서는 손그림별 고정 셔플 -- 평가자가 순위/정답 여부를 모르게(blind). 정답은 평가자 신뢰도 점검에도 씀.

실행: python build_rating_candidates.py  ->  data/ratings/candidates.json
"""
import json
import random
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline import DATA_ROOT, DINOV3_WEIGHT, _normalize_query_sketch, clip_embed, dinov3_embed
from train_adapter_stand import EDA_OUT, load_stand_catalog

OUT_PATH = DATA_ROOT / "data" / "ratings" / "candidates.json"
TOP_K = 5


def l2n(a):
    return a / np.linalg.norm(a, axis=-1, keepdims=True)


def main():
    catalog, sketches = load_stand_catalog()
    X = l2n(np.vstack([np.load(EDA_OUT / f"{p}_clip.npy") for p in ("jang820_labeled", "dan820_labeled")]))
    D = l2n(np.vstack([np.load(EDA_OUT / f"{p}_dinov3.npy") for p in ("jang820_labeled", "dan820_labeled")]))
    assert len(X) == len(D) == len(catalog)

    items = []
    for pid, path, gt_row in sketches:
        q = _normalize_query_sketch(Image.open(path))
        score = (1 - DINOV3_WEIGHT) * (X @ l2n(clip_embed(q).ravel())) + DINOV3_WEIGHT * (D @ l2n(dinov3_embed(q).ravel()))
        order = np.argsort(-score)
        gt_rank = int(np.where(order == gt_row)[0][0]) + 1
        rows = list(order[:TOP_K]) + ([gt_row] if gt_rank > TOP_K else [])
        cands = [{"product_id": int(catalog.loc[r, "product_id"]), "rank": int(np.where(order == r)[0][0]) + 1,
                  "is_gt": bool(r == gt_row), "score": round(float(score[r]), 4)} for r in rows]
        random.Random(pid).shuffle(cands)
        items.append({"sketch_id": pid, "sketch": path.relative_to(DATA_ROOT).as_posix(),
                      "label": catalog.loc[gt_row, "label"], "gt_rank": gt_rank, "candidates": cands})
        print(f"{pid} {catalog.loc[gt_row, 'label']} 정답 {gt_rank}위")

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    top5 = np.mean([it["gt_rank"] <= TOP_K for it in items])
    print(f"\n손그림 {len(items)}개, 후보 {sum(len(it['candidates']) for it in items)}쌍, 현재 Top-5 {top5:.1%} -> {OUT_PATH}")


if __name__ == "__main__":
    main()
