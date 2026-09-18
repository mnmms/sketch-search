"""table5_pidinet로 상품 사진 -> 스케치(엣지맵) 생성 후, 원본 이미지 검색에서
그 스케치가 원본을 얼마나 잘 찾아내는지(유사도/순위) 측정한다.

PiDiNet: https://github.com/hellozhuo/pidinet (ICCV 2021)
체크포인트/모델 코드는 analysis/pidinet/ 에 그대로 받아둠 (table5_pidinet 설정:
model=pidinet, config=carv4, sa=True, dil=True).
"""

import sys
from argparse import Namespace
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
import torch
import torchvision.transforms as T
from PIL import Image

ANALYSIS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(ANALYSIS_DIR / "pidinet"))
from models.pidinet import pidinet  # noqa: E402

from similarity_search import DATA_ROOT, CSV_PATH, build_index, extract_feature, cosine_topk  # noqa: E402

CKPT_PATH = ANALYSIS_DIR / "pidinet" / "trained_models" / "table5_pidinet.pth"
OUT_DIR = ANALYSIS_DIR / "eda_out" / "pidinet_samples"
OUT_DIR.mkdir(parents=True, exist_ok=True)

TRANSFORM = T.Compose([
    T.ToTensor(),
    T.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
])


DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")


def load_pidinet() -> torch.nn.Module:
    args = Namespace(config="carv4", sa=True, dil=True)
    model = pidinet(args)
    ckpt = torch.load(CKPT_PATH, map_location="cpu", weights_only=False)
    state_dict = {k.replace("module.", "", 1): v for k, v in ckpt["state_dict"].items()}
    model.load_state_dict(state_dict)
    model.eval()
    model.to(DEVICE)
    return model


@torch.no_grad()
def to_sketch(model: torch.nn.Module, image_path: Path | Image.Image) -> np.ndarray:
    img = image_path if isinstance(image_path, Image.Image) else Image.open(image_path)
    img = img.convert("RGB")
    x = TRANSFORM(img).unsqueeze(0).to(DEVICE)
    outputs = model(x)
    edge = outputs[-1][0, 0].cpu().numpy()  # 0~1, 1=edge
    sketch = ((1 - edge) * 255).astype(np.uint8)  # 흰 배경에 검은 선
    return sketch


def main():
    df = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
    model = load_pidinet()
    print("PiDiNet(table5) 로드 완료")

    X = build_index(df)  # 원본 사진들의 HOG 인덱스 (기존 것 재사용)

    sample_idx = [0, 5, 20, 50]
    print(f"\n{'상품':40s} {'Canny 순위':>10s} {'PiDiNet 순위':>12s} {'PiDiNet 유사도':>14s}")
    for idx in sample_idx:
        row = df.iloc[idx]
        img_path = DATA_ROOT / row["image_path"]

        sketch = to_sketch(model, img_path)
        cv2.imwrite(str(OUT_DIR / f"{row['product_id']}_pidinet.png"), sketch)

        feat = extract_feature(sketch)
        results = cosine_topk(feat, X, k=len(df))
        rank = next(r for r, (i, _) in enumerate(results, 1) if i == idx)
        sim = next(s for i, s in results if i == idx)

        print(f"{row['name'][:38]:40s} {'-':>10s} {rank:>12d} {sim:>14.4f}")

    print(f"\n생성된 스케치 이미지: {OUT_DIR}")


if __name__ == "__main__":
    main()
