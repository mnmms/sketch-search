"""CLIP + DINOv2 앙상블 — 서로 다른 실패 패턴을 보인 두 모델을 섞으면 나아지는지 확인."""

import numpy as np
import pandas as pd
import torch
from PIL import Image
from transformers import AutoImageProcessor, AutoModel

from clip_similarity_search import CSV_PATH
from pipeline import build_index, load_pidinet, clean_and_crop_sketch, clip_embed, aspect_ratio, _filter_with_widening
from eval_real_sketches import find_sketches

print("DINOv2 로드 중...")
processor = AutoImageProcessor.from_pretrained("facebook/dinov2-base")
dinov2 = AutoModel.from_pretrained("facebook/dinov2-base")
dinov2.eval()


@torch.no_grad()
def dinov2_embed(image) -> np.ndarray:
    if isinstance(image, np.ndarray):
        image = Image.fromarray(image)
    inputs = processor(images=image.convert("RGB"), return_tensors="pt")
    return dinov2(**inputs).pooler_output[0].numpy()


def cosine(q, M):
    qn = q / (np.linalg.norm(q) + 1e-8)
    Mn = M / (np.linalg.norm(M, axis=1, keepdims=True) + 1e-8)
    return Mn @ qn


def main():
    df = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
    model = load_pidinet()
    X_clip, H, R = build_index(df, model)
    X_dino = np.load("eda_out/dinov2_features.npy")

    sketches = find_sketches()

    # 쿼리 임베딩 미리 다 뽑아두기
    queries = []
    for pid, path in sketches:
        match = df.index[df["product_id"] == pid]
        if len(match) == 0:
            continue
        cleaned = clean_and_crop_sketch(Image.open(path))
        cleaned_arr = np.array(cleaned)
        q_clip = clip_embed(cleaned)
        q_dino = dinov2_embed(cleaned)
        q_ratio = aspect_ratio(cleaned_arr)
        queries.append((pid, match[0], q_clip, q_dino, q_ratio))

    n = len(sketches)
    for clip_w in [1.0, 0.7, 0.5, 0.3, 0.0]:
        ranks = []
        n_fail = 0
        for pid, target_idx, q_clip, q_dino, q_ratio in queries:
            keep, tol = _filter_with_widening(R, q_ratio)
            if target_idx not in keep:
                n_fail += 1
                continue
            sim_clip = cosine(q_clip, X_clip[keep])
            sim_dino = cosine(q_dino, X_dino[keep])
            score = clip_w * sim_clip + (1 - clip_w) * sim_dino
            local_idx = int(np.where(keep == target_idx)[0][0])
            rank = int(np.argsort(-score).tolist().index(local_idx)) + 1
            ranks.append(rank)

        top1 = sum(1 for r in ranks if r == 1)
        top5 = sum(1 for r in ranks if r <= 5)
        top10 = sum(1 for r in ranks if r <= 10)
        label = f"CLIP {clip_w:.1f} : DINOv2 {1-clip_w:.1f}"
        print(f"{label:22s} 평균순위 {np.mean(ranks):5.1f}  Top-1 {top1}/{n}({top1/n:.1%})  "
              f"Top-5 {top5}/{n}({top5/n:.1%})  Top-10 {top10}/{n}({top10/n:.1%})  필터탈락 {n_fail}")


if __name__ == "__main__":
    main()
