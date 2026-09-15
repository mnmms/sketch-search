"""DINOv2(자기지도학습 비전 모델)로 교체했을 때 실제 손그림 17개 정확도 비교.

CLIP(이미지-텍스트 대조학습)과 다른 사전학습 방식이 손그림 검색에
얼마나 다른 결과를 내는지 비교하기 위함.
"""

import numpy as np
import pandas as pd
import torch
from PIL import Image
from transformers import AutoImageProcessor, AutoModel

from clip_similarity_search import CSV_PATH, DATA_ROOT
from pidinet_sketch import load_pidinet, to_sketch
from pipeline import clean_and_crop_sketch, _filter_with_widening, aspect_ratio
from eval_real_sketches import find_sketches

print("DINOv2(vitb14) 로드 중 (첫 실행이면 다운로드, HuggingFace Hub 경유)...")
processor = AutoImageProcessor.from_pretrained("facebook/dinov2-base")
dinov2 = AutoModel.from_pretrained("facebook/dinov2-base")
dinov2.eval()


@torch.no_grad()
def embed(image) -> np.ndarray:
    if isinstance(image, np.ndarray):
        image = Image.fromarray(image)
    inputs = processor(images=image.convert("RGB"), return_tensors="pt")
    out = dinov2(**inputs)
    return out.pooler_output[0].numpy()


def main():
    df = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
    pidinet = load_pidinet()

    print("135개 카탈로그 DINOv2 임베딩 생성 중 (PiDiNet 스케치화 포함)...")
    feats, ratios = [], []
    for _, row in df.iterrows():
        sketch = to_sketch(pidinet, DATA_ROOT / row["image_path"])
        feats.append(embed(sketch))
        ratios.append(aspect_ratio(sketch))
    X = np.vstack(feats)
    R = np.array(ratios)
    np.save("eda_out/dinov2_features.npy", X)
    np.save("eda_out/dinov2_ratios.npy", R)
    print(f"카탈로그 인덱스 완료: {X.shape}\n")

    sketches = find_sketches()
    ranks = []
    for pid, path in sketches:
        match = df.index[df["product_id"] == pid]
        if len(match) == 0:
            continue
        target_idx = match[0]
        cleaned = clean_and_crop_sketch(Image.open(path))
        q = embed(cleaned)
        q_ratio = aspect_ratio(np.array(cleaned))
        keep, tol = _filter_with_widening(R, q_ratio)
        if target_idx not in keep:
            print(f"#{pid}: 필터탈락")
            continue
        qn = q / (np.linalg.norm(q) + 1e-8)
        Xk = X[keep]
        Xkn = Xk / (np.linalg.norm(Xk, axis=1, keepdims=True) + 1e-8)
        sims = Xkn @ qn
        local_idx = int(np.where(keep == target_idx)[0][0])
        rank = int(np.argsort(-sims).tolist().index(local_idx)) + 1
        ranks.append(rank)
        print(f"#{pid}: {rank}위 / {len(keep)}개 후보")

    n = len(sketches)
    top1 = sum(1 for r in ranks if r == 1)
    top5 = sum(1 for r in ranks if r <= 5)
    top10 = sum(1 for r in ranks if r <= 10)
    print(f"\nDINOv2 결과: 평균순위(유효 {len(ranks)}) {np.mean(ranks):.1f}  "
          f"Top-1 {top1}/{n}({top1/n:.1%})  Top-5 {top5}/{n}({top5/n:.1%})  Top-10 {top10}/{n}({top10/n:.1%})")


if __name__ == "__main__":
    main()
