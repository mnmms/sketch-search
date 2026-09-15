"""이미지(또는 엣지추출 스케치) 입력 -> HOG 특징 -> 코사인 유사도로 Top-K 상품 검색.

eda.py에서 쓴 HOG 특징 추출을 그대로 재사용한다. 실제 손그림 스케치 데이터가
없으므로, 데모에서는 상품 사진에 Canny 엣지 추출을 걸어 "스케치처럼 보이는
입력"을 흉내 내고 원본 상품이 얼마나 상위에 검색되는지 확인한다.
"""

from pathlib import Path

import cv2
import numpy as np
import pandas as pd
from skimage.feature import hog

DATA_ROOT = Path(__file__).resolve().parents[1]
# 원본 200개 중 65개는 크롤링 오류로 배지/버튼 이미지가 잘못 들어감(중복 파일) -> 제외한 클린 버전 사용
CSV_PATH = DATA_ROOT / "data" / "ohou_lighting_products_clean.csv"
FEATURE_CACHE = Path(__file__).resolve().parent / "eda_out" / "hog_features.npy"
IMG_SIZE = 128


def extract_feature(gray_img: np.ndarray) -> np.ndarray:
    gray_img = cv2.resize(gray_img, (IMG_SIZE, IMG_SIZE))
    return hog(gray_img, pixels_per_cell=(16, 16), cells_per_block=(2, 2), feature_vector=True)


def to_sketch_like(gray_img: np.ndarray) -> np.ndarray:
    """상품 사진 -> Canny 엣지 추출로 손그림 스케치처럼 단순화."""
    gray_img = cv2.resize(gray_img, (IMG_SIZE, IMG_SIZE))
    edges = cv2.Canny(gray_img, 80, 160)
    return edges


def build_index(df: pd.DataFrame) -> np.ndarray:
    if FEATURE_CACHE.exists():
        return np.load(FEATURE_CACHE)
    feats = []
    for _, row in df.iterrows():
        img = cv2.imread(str(DATA_ROOT / row["image_path"]), cv2.IMREAD_GRAYSCALE)
        feats.append(extract_feature(img))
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


def search(df: pd.DataFrame, X: np.ndarray, gray_img: np.ndarray, k: int = 5, as_sketch: bool = True):
    img = to_sketch_like(gray_img) if as_sketch else cv2.resize(gray_img, (IMG_SIZE, IMG_SIZE))
    q = hog(img, pixels_per_cell=(16, 16), cells_per_block=(2, 2), feature_vector=True)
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
    print(f"인덱스 구축 완료: {X.shape[0]}개 상품, 특징 차원 {X.shape[1]}")

    query_idx = 0
    query_row = df.iloc[query_idx]
    query_img = cv2.imread(str(DATA_ROOT / query_row["image_path"]), cv2.IMREAD_GRAYSCALE)

    print(f"\n쿼리 상품(정답): #{query_row['product_id']} {query_row['name']}")
    print("-> 이 사진을 Canny 엣지추출로 스케치처럼 단순화한 뒤 검색\n")

    results = search(df, X, query_img, k=5, as_sketch=True)
    print("[검색 결과 Top-5]")
    for rank, r in enumerate(results, 1):
        mark = " <- 정답" if r["product_id"] == query_row["product_id"] else ""
        print(f"{rank}. #{r['product_id']} {r['name'][:30]} (유사도 {r['similarity']}, {r['price']}원){mark}")
