"""장/단스탠드 카탈로그(stand_labeled.csv) 임베딩 인덱스 빌드 (증분/재개 가능).

상품마다 4가지를 저장한다:
  clip_pid  : PiDiNet 스케치화 -> CLIP
  clip_raw  : 원본사진 -> CLIP
  dino_raw  : 원본사진 -> DINOv3
  ratio     : PiDiNet 스케치의 가로/세로 비율(속성 필터용)

이미 계산된 product_id는 건너뛰므로, CSV에 상품이 늘어나도 새 것만 계산한다.
실행: cd analysis/stand_sketch_to_product_search_analysis && python build_stand_index.py
"""
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image

ANALYSIS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ANALYSIS))

from clip_similarity_search import DATA_ROOT, extract_feature as clip_embed  # noqa: E402
from pidinet_sketch import load_pidinet, to_sketch  # noqa: E402
from pipeline import aspect_ratio, dinov3_embed  # noqa: E402

CSV_PATH = DATA_ROOT / "data" / "ohou_lighting_products_stand_labeled.csv"
INDEX_PATH = ANALYSIS / "eda_out" / "stand_index.npz"
CHECKPOINT_EVERY = 224


def load_index():
    if INDEX_PATH.exists():
        z = np.load(INDEX_PATH)
        return {k: z[k] for k in z.files}
    return {"ids": np.array([], dtype=np.int64), "clip_pid": np.zeros((0, 512)),
            "clip_raw": np.zeros((0, 512)), "dino_raw": np.zeros((0, 1024)), "ratio": np.zeros(0)}


def save_index(idx):
    INDEX_PATH.parent.mkdir(exist_ok=True)
    np.savez(INDEX_PATH, **idx)


def main():
    df = pd.read_csv(CSV_PATH)
    idx = load_index()
    done = set(idx["ids"].tolist())
    todo = df[~df["product_id"].isin(done)]
    print(f"카탈로그 {len(df)}개 / 기존 {len(done)}개 / 이번에 계산 {len(todo)}개")
    if todo.empty:
        return

    model = load_pidinet()
    new = {"ids": [], "clip_pid": [], "clip_raw": [], "dino_raw": [], "ratio": []}

    def flush():
        for k in idx:
            add = np.array(new[k]) if k in ("ids", "ratio") else np.vstack(new[k])
            idx[k] = np.concatenate([idx[k], add]) if len(idx[k]) else add
        save_index(idx)
        for k in new:
            new[k] = []

    t0 = time.time()
    for n, (_, row) in enumerate(todo.iterrows(), 1):
        path = DATA_ROOT / row["image_path"]
        raw = Image.open(path).convert("RGB")
        sk = to_sketch(model, path)
        new["ids"].append(int(row["product_id"]))
        new["clip_pid"].append(clip_embed(Image.fromarray(sk)))
        new["clip_raw"].append(clip_embed(raw))
        new["dino_raw"].append(dinov3_embed(raw))
        new["ratio"].append(aspect_ratio(sk))
        if n % CHECKPOINT_EVERY == 0:
            flush()
            rate = (time.time() - t0) / n
            print(f"  {n}/{len(todo)} 저장, 남은시간 약 {(len(todo) - n) * rate / 60:.1f}분", flush=True)
    if new["ids"]:
        flush()
    print(f"완료: 총 {len(idx['ids'])}개, {(time.time() - t0) / 60:.1f}분 -> {INDEX_PATH}")


if __name__ == "__main__":
    main()
