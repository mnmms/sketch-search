"""6074개 전체 카탈로그로 CLIP+DINOv2+비율 인덱스 재구축 (체크포인트 지원).

CPU 추정 소요 ~6시간(20개 샘플 3.56s/개 기준)이라 중간에 세션이 끊겨도
이어할 수 있도록 N개마다 저장한다. 이미 처리된 product_id는 재실행 시 건너뜀.
"""
import time
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image

from clip_similarity_search import DATA_ROOT
from pidinet_sketch import load_pidinet, to_sketch
from pipeline import clip_embed, dinov2_embed, aspect_ratio

CSV_PATH = DATA_ROOT / "data" / "ohou_lighting_products_final.csv"
OUT_DIR = Path(__file__).resolve().parent / "eda_out"
OUT_DIR.mkdir(exist_ok=True)

IDS_PATH = OUT_DIR / "idx6074_ids.npy"
CLIP_PATH = OUT_DIR / "idx6074_clip.npy"
DINO_PATH = OUT_DIR / "idx6074_dino.npy"
RATIO_PATH = OUT_DIR / "idx6074_ratio.npy"

CHECKPOINT_EVERY = 100


def load_checkpoint():
    if IDS_PATH.exists():
        return (list(np.load(IDS_PATH)), list(np.load(CLIP_PATH)),
                list(np.load(DINO_PATH)), list(np.load(RATIO_PATH)))
    return [], [], [], []


def save_checkpoint(ids, clip_feats, dino_feats, ratios):
    np.save(IDS_PATH, np.array(ids))
    np.save(CLIP_PATH, np.array(clip_feats))
    np.save(DINO_PATH, np.array(dino_feats))
    np.save(RATIO_PATH, np.array(ratios))


def main():
    df = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
    ids, clip_feats, dino_feats, ratios = load_checkpoint()
    done = set(ids)
    print(f"이어서 시작: 기존 {len(done)}개 처리됨 / 전체 {len(df)}개")

    model = load_pidinet()
    t0 = time.time()
    processed_this_run = 0
    for i, (_, row) in enumerate(df.iterrows()):
        pid = int(row["product_id"])
        if pid in done:
            continue
        try:
            sketch = to_sketch(model, DATA_ROOT / row["image_path"])
            ids.append(pid)
            clip_feats.append(clip_embed(Image.fromarray(sketch)))
            dino_feats.append(dinov2_embed(sketch))
            ratios.append(aspect_ratio(sketch))
        except Exception as e:
            print(f"  #{pid} 실패: {e}")
            continue

        processed_this_run += 1
        if processed_this_run % CHECKPOINT_EVERY == 0:
            save_checkpoint(ids, clip_feats, dino_feats, ratios)
            elapsed = time.time() - t0
            rate = processed_this_run / elapsed
            remaining = len(df) - len(ids)
            print(f"진행 {len(ids)}/{len(df)}  ({rate:.2f}개/s, 남은 예상 {remaining/rate/60:.0f}분)")

    save_checkpoint(ids, clip_feats, dino_feats, ratios)
    print(f"\n완료: 총 {len(ids)}/{len(df)}개 인덱싱")


if __name__ == "__main__":
    main()
