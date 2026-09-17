"""CLIP(ViT-B/32) 이미지 임베딩 기반 유사도 검색.

similarity_search.py(HOG)의 build_index/search 구조를 그대로 따르되,
특징 추출기만 CLIP 이미지 인코더로 교체했다. 실험 결과 HOG/ResNet18보다
스케치-사진 도메인 갭과 왜곡(회전·기울임)에 더 강건했다:

    케이스                                    HOG      CLIP
    노브 손그림 vs 원본사진                    0.6125   0.8417
    실링팬 손그림 vs 원본사진                   0.7193   0.6597   (유일한 예외)
    노브 손그림(종이사진, 노이즈) vs 원본사진     0.2928   0.7008

    왜곡 강건성 (vs PiDiNet 스케치, 회전+기울임 왜곡 정도별)
    없음/약간/중간/심함/아주심함
    HOG : 0.907 / 0.729 / 0.625 / 0.446 / 0.378
    CLIP: 0.983 / 0.964 / 0.960 / 0.947 / 0.851
"""

from pathlib import Path

import numpy as np
import open_clip
import pandas as pd
import torch
from PIL import Image

DATA_ROOT = Path(__file__).resolve().parents[1]
# 원본 200개 중 65개는 크롤링 오류로 배지/버튼 이미지가 잘못 들어감(중복 파일) -> 제외한 클린 버전 사용
CSV_PATH = DATA_ROOT / "data" / "ohou_lighting_products_clean.csv"
FEATURE_CACHE = Path(__file__).resolve().parent / "eda_out" / "clip_features.npy"

DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")

_model, _, _preprocess = open_clip.create_model_and_transforms("ViT-B-32-quickgelu", pretrained="openai")
_model.eval()
_model.to(DEVICE)


@torch.no_grad()
def extract_feature(image: Image.Image | np.ndarray) -> np.ndarray:
    if isinstance(image, np.ndarray):
        image = Image.fromarray(image)
    x = _preprocess(image.convert("RGB")).unsqueeze(0).to(DEVICE)
    return _model.encode_image(x)[0].cpu().numpy()


def build_index(df: pd.DataFrame) -> np.ndarray:
    if FEATURE_CACHE.exists():
        return np.load(FEATURE_CACHE)
    feats = [extract_feature(Image.open(DATA_ROOT / row["image_path"])) for _, row in df.iterrows()]
    X = np.vstack(feats)
    FEATURE_CACHE.parent.mkdir(exist_ok=True)
    np.save(FEATURE_CACHE, X)
    return X


def cosine_topk(query_vec: np.ndarray, X: np.ndarray, k: int) -> list[tuple[int, float]]:
    q = query_vec / (np.linalg.norm(query_vec) + 1e-8)
    Xn = X / (np.linalg.norm(X, axis=1, keepdims=True) + 1e-8)
    sims = Xn @ q
    top_idx = np.argsort(-sims)[:k]
    return [(int(i), float(sims[i])) for i in top_idx]


def search(df: pd.DataFrame, X: np.ndarray, image: Image.Image | np.ndarray, k: int = 5):
    q = extract_feature(image)
    results = cosine_topk(q, X, k)
    return [
        {
            "product_id": int(df.iloc[i]["product_id"]),
            "name": df.iloc[i]["name"],
            "price": df.iloc[i]["price"],
            "similarity": round(sim, 4),
        }
        for i, sim in results
    ]


if __name__ == "__main__":
    df = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
    X = build_index(df)
    print(f"CLIP 인덱스 구축 완료: {X.shape[0]}개 상품, 차원 {X.shape[1]}")

    query_idx = 0
    query_row = df.iloc[query_idx]
    query_img = Image.open(DATA_ROOT / query_row["image_path"])

    print(f"\n쿼리(정답): #{query_row['product_id']} {query_row['name']}\n")
    for rank, r in enumerate(search(df, X, query_img, k=5), 1):
        mark = " <- 정답" if r["product_id"] == query_row["product_id"] else ""
        print(f"{rank}. #{r['product_id']} {r['name'][:30]} (유사도 {r['similarity']}, {r['price']}원){mark}")
