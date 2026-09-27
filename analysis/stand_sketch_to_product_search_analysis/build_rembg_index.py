"""장/단스탠드 카탈로그를 rembg(배경 제거)로 처리한 인덱스 (증분/재개 가능).

상품마다 저장:
  dino_rembg : 배경 제거 + 피사체 bbox 크롭(흰 배경) -> DINOv3
  ratio_alpha: 알파 마스크 bbox의 가로/세로 비율 (배경 영향 없는 비율)
  bg_frac    : 이미지에서 배경이 차지하는 비율 (0=꽉 찬 피사체, 1=거의 배경) -- 사진 종류 지표
  bbox_fill  : 피사체 면적 / bbox 면적

모두 rembg 알파 마스크에서 자동 계산(하드코딩 좌표 없음).
실행: cd analysis/stand_sketch_to_product_search_analysis && python build_rembg_index.py
"""
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image
from rembg import new_session, remove

ANALYSIS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ANALYSIS))

from clip_similarity_search import DATA_ROOT  # noqa: E402
from pipeline import dinov3_embed  # noqa: E402

CSV_PATH = DATA_ROOT / "data" / "ohou_lighting_products_stand_labeled.csv"
INDEX_PATH = ANALYSIS / "eda_out" / "stand_index_rembg.npz"
ALPHA_THR, PAD = 10, 0.08
CHECKPOINT_EVERY = 200
KEYS = ("ids", "dino_rembg", "ratio_alpha", "bg_frac", "bbox_fill")


def load_index():
    if INDEX_PATH.exists():
        z = np.load(INDEX_PATH)
        return {k: z[k] for k in KEYS}
    return {"ids": np.array([], dtype=np.int64), "dino_rembg": np.zeros((0, 1024)),
            "ratio_alpha": np.zeros(0), "bg_frac": np.zeros(0), "bbox_fill": np.zeros(0)}


def process(session, path):
    rgba = remove(Image.open(path).convert("RGB"), session=session)
    alpha = np.array(rgba.split()[3])
    ys, xs = np.where(alpha > ALPHA_THR)
    h, w = alpha.shape
    if len(xs) == 0:
        raise ValueError("empty mask")
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    bw, bh = max(x1 - x0, 1), max(y1 - y0, 1)
    area = float((alpha > ALPHA_THR).sum())
    px, py = int(bw * PAD), int(bh * PAD)
    box = (max(0, x0 - px), max(0, y0 - py), min(w, x1 + px + 1), min(h, y1 + py + 1))
    cropped = rgba.crop(box)
    on_white = Image.new("RGB", cropped.size, (255, 255, 255))
    on_white.paste(cropped, mask=cropped.split()[3])
    return dinov3_embed(on_white), bw / bh, 1 - area / (h * w), area / (bw * bh)


def main():
    df = pd.read_csv(CSV_PATH)
    idx = load_index()
    todo = df[~df["product_id"].isin(set(idx["ids"].tolist()))]
    print(f"카탈로그 {len(df)}개 / 기존 {len(idx['ids'])}개 / 이번에 계산 {len(todo)}개", flush=True)
    if todo.empty:
        return
    session = new_session("u2net")
    new = {k: [] for k in KEYS}

    def flush():
        for k in KEYS:
            add = np.vstack(new[k]) if k == "dino_rembg" else np.array(new[k])
            idx[k] = np.concatenate([idx[k], add]) if len(idx[k]) else add
        INDEX_PATH.parent.mkdir(exist_ok=True)
        np.savez(INDEX_PATH, **idx)
        for k in KEYS:
            new[k] = []

    t0 = time.time()
    for n, (_, row) in enumerate(todo.iterrows(), 1):
        emb, ratio, bg, fill = process(session, DATA_ROOT / row["image_path"])
        for k, v in zip(KEYS, (int(row["product_id"]), emb, ratio, bg, fill)):
            new[k].append(v)
        if n % CHECKPOINT_EVERY == 0:
            flush()
            print(f"  {n}/{len(todo)} 저장, 남은시간 약 {(len(todo) - n) * (time.time() - t0) / n / 60:.1f}분", flush=True)
    if new["ids"]:
        flush()
    print(f"완료: 총 {len(idx['ids'])}개, {(time.time() - t0) / 60:.1f}분 -> {INDEX_PATH}", flush=True)


if __name__ == "__main__":
    main()
