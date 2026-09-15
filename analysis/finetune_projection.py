"""CLIP 프로즌 + 가벼운 프로젝션 헤드만 대조학습(linear probe 방식).

CLIP(ViT-B/32) 전체를 파인튜닝하기엔 데이터가 135개뿐이라 바로 오버피팅한다.
대신 CLIP은 그대로 얼려두고, "쿼리(스케치) 쪽 임베딩"에만 작은 MLP 하나를
얹어서 InfoNCE 대조손실로 학습한다 — 카탈로그(상품) 쪽 임베딩은 그대로 두고
쿼리 쪽만 보정하는 비대칭(asymmetric) 방식이라, 학습 후에도 카탈로그 임베딩을
다시 뽑을 필요가 없다.

학습 데이터: 상품 사진 -> Canny 엣지로 "스케치 흉내" -> 여러 강도로 왜곡(회전/기울임)
-> 이 왜곡된 버전들을 쿼리, 원래 상품(PiDiNet 스케치) CLIP 임베딩을 정답으로 삼아
같은 상품끼리는 가깝게, 다른 상품은 멀게 학습한다.
"""

import cv2
import numpy as np
import pandas as pd
import torch
import torch.nn as nn
import torch.nn.functional as F
from PIL import Image

from clip_similarity_search import CSV_PATH, DATA_ROOT, extract_feature as clip_embed
from pipeline import build_index, load_pidinet

CKPT_PATH = "eda_out/projection_head.pt"


class ProjectionHead(nn.Module):
    """작은 MLP. 잔차 연결로 시작점을 원본 CLIP 임베딩 근처로 유지."""

    def __init__(self, dim: int = 512, hidden: int = 256):
        super().__init__()
        self.net = nn.Sequential(nn.Linear(dim, hidden), nn.ReLU(), nn.Linear(hidden, dim))

    def forward(self, x):
        return x + self.net(x)  # 잔차: 학습 초기에는 거의 원본 임베딩과 동일


def distort(img: np.ndarray, angle: float, shear: float, squish: float, jitter: float, seed: int) -> np.ndarray:
    rng = np.random.RandomState(seed)
    H, W = img.shape
    cx, cy = W / 2, H / 2
    theta = np.radians(angle)
    c_, s_ = np.cos(theta), np.sin(theta)
    M_rot = np.array([[c_, -s_, 0], [s_, c_, 0]], dtype=np.float32)
    M_shear = np.array([[1, shear, 0], [0, 1, 0]], dtype=np.float32)
    Sx, Sy = 1 + squish, 1 - squish
    M_squish = np.array([[Sx, 0, 0], [0, Sy, 0]], dtype=np.float32)

    def to3(M):
        return np.vstack([M, [0, 0, 1]])

    T1 = np.array([[1, 0, -cx], [0, 1, -cy], [0, 0, 1]])
    T2 = np.array([[1, 0, cx], [0, 1, cy], [0, 0, 1]])
    Mfull = T2 @ (to3(M_rot) @ to3(M_shear) @ to3(M_squish)) @ T1
    out = cv2.warpAffine(img, Mfull[:2, :], (W, H), borderValue=255)
    if jitter > 0:
        src = np.float32([[0, 0], [W, 0], [0, H], [W, H]])
        dst = src + rng.uniform(-jitter, jitter, size=src.shape).astype(np.float32)
        Mp = cv2.getPerspectiveTransform(src, dst)
        out = cv2.warpPerspective(out, Mp, (W, H), borderValue=255)
    return out


def fake_sketch(image_path, seed: int) -> np.ndarray:
    gray = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
    gray = cv2.resize(gray, (128, 128))
    edges = 255 - cv2.Canny(gray, 80, 160)
    rng = np.random.RandomState(seed)
    angle = rng.uniform(-20, 20)
    shear = rng.uniform(-0.15, 0.15)
    squish = rng.uniform(-0.1, 0.1)
    jitter = rng.uniform(0, 6)
    return distort(edges, angle, shear, squish, jitter, seed)


def build_training_data(df: pd.DataFrame, catalog_X: np.ndarray, variants_per_item: int = 4):
    """각 상품마다 왜곡된 가짜 스케치 여러 개 -> CLIP 임베딩 뽑아서 학습쌍 구성."""
    query_feats, target_idx = [], []
    for i, row in df.iterrows():
        for v in range(variants_per_item):
            sketch = fake_sketch(DATA_ROOT / row["image_path"], seed=i * 100 + v)
            feat = clip_embed(Image.fromarray(sketch))
            query_feats.append(feat)
            target_idx.append(i)
    Q = torch.tensor(np.vstack(query_feats), dtype=torch.float32)
    idx = torch.tensor(target_idx, dtype=torch.long)
    catalog = torch.tensor(catalog_X, dtype=torch.float32)
    return Q, idx, catalog


def train(Q: torch.Tensor, idx: torch.Tensor, catalog: torch.Tensor, epochs: int = 30, lr: float = 1e-3):
    head = ProjectionHead(dim=catalog.shape[1])
    opt = torch.optim.Adam(head.parameters(), lr=lr)
    catalog_n = F.normalize(catalog, dim=1)

    for epoch in range(epochs):
        opt.zero_grad()
        proj = head(Q)
        proj_n = F.normalize(proj, dim=1)
        logits = proj_n @ catalog_n.T / 0.07  # temperature
        loss = F.cross_entropy(logits, idx)
        loss.backward()
        opt.step()
        if epoch % 5 == 0 or epoch == epochs - 1:
            with torch.no_grad():
                acc = (logits.argmax(dim=1) == idx).float().mean().item()
            print(f"epoch {epoch:3d}  loss {loss.item():.4f}  train top1acc {acc:.3f}")
    return head


if __name__ == "__main__":
    df = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
    model = load_pidinet()
    X, H, R = build_index(df, model)

    print("학습 데이터 생성 중 (상품당 4개 왜곡 변형)...")
    Q, idx, catalog = build_training_data(df, X, variants_per_item=4)
    print(f"학습 샘플 {len(Q)}개, 카탈로그 {len(catalog)}개\n")

    head = train(Q, idx, catalog, epochs=30)
    torch.save(head.state_dict(), CKPT_PATH)
    print(f"\n프로젝션 헤드 저장: {CKPT_PATH}")
