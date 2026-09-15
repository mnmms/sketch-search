"""스케치 매칭 최종 파이프라인: 손그림 전처리(정제+크롭) + PiDiNet(사진->스케치) + CLIP 임베딩.

지금까지 실험한 것 중 제일 좋았던 조합을 하나로 합침 (노브 케이스 기준 0.70 -> 0.805):

    1. 사용자 손그림: 이진화로 줄무늬/스캔 노이즈 제거 -> 여백 잘라내고 크롭
    2. 상품 사진: PiDiNet(table5_pidinet)으로 스케치화 -> 같은 "스케치 도메인"으로 맞춤
    3. 둘 다 CLIP(ViT-B/32) 이미지 임베딩 -> 코사인 유사도

similarity_search.py(HOG), clip_similarity_search.py(CLIP raw)와 같은 build_index/search
구조를 따른다. 실제 서비스에서는 상품 인덱스(2번 단계)는 상품 등록 시 미리 한 번만
계산해두고 캐싱하면 되고, 사용자 쿼리(1번 단계)만 요청마다 계산하면 된다.
"""

from pathlib import Path

import cv2
import numpy as np
import pandas as pd
import torch
from PIL import Image

from clip_similarity_search import CSV_PATH, DATA_ROOT, extract_feature as clip_embed, cosine_topk
from pidinet_sketch import load_pidinet, to_sketch
from similarity_search import extract_feature as hog_embed

FEATURE_CACHE = Path(__file__).resolve().parent / "eda_out" / "pipeline_features.npy"
HOG_CACHE = Path(__file__).resolve().parent / "eda_out" / "pipeline_hog_features.npy"
RATIO_CACHE = Path(__file__).resolve().parent / "eda_out" / "pipeline_ratios.npy"

DEFAULT_RATIO_TOLERANCE = 0.2  # 0.15는 너무 빡빡해서 정답 자체가 필터에 걸리는 경우 있었음(10개 중 2개) -> 완화
MIN_CANDIDATES = 15  # 필터 통과 후보가 이보다 적으면 tolerance를 넓혀서 재검색
WIDEN_STEPS = (0.2, 0.35, 0.6, 1.0)  # 순서대로 시도, 그래도 부족하면 마지막엔 필터 없이 진행
CLIP_WEIGHT = 0.7  # 4번 앙상블: CLIP(의미)이 주력, HOG(디테일 윤곽)는 보조


def _content_bbox(binary: np.ndarray, ink_max: int = 200):
    """흰 배경(255)+검은 선(0) 그림에서 잉크 영역의 bbox. 없으면 None."""
    ys, xs = np.where(binary < ink_max)
    if len(ys) == 0:
        return None
    return ys.min(), ys.max(), xs.min(), xs.max()


def aspect_ratio(binary: np.ndarray) -> float:
    """가로/세로 비율 -- '키가 큰지 낮은지' 속성 필터에 쓰는 값."""
    bbox = _content_bbox(binary)
    if bbox is None:
        return 1.0
    y0, y1, x0, x1 = bbox
    h, w = max(y1 - y0, 1), max(x1 - x0, 1)
    return w / h


def clean_and_crop_sketch(image: Image.Image, ink_threshold: int = 120, pad_ratio: float = 0.12) -> Image.Image:
    """손그림 전처리: 줄무늬 등 옅은 배경 제거 + 잉크 영역만 남기고 크롭."""
    gray = np.array(image.convert("L"))
    _, binary = cv2.threshold(gray, ink_threshold, 255, cv2.THRESH_BINARY)

    bbox = _content_bbox(binary)
    if bbox is None:  # 빈 이미지 방어
        return Image.fromarray(binary)

    y0, y1, x0, x1 = bbox
    pad_y, pad_x = int((y1 - y0) * pad_ratio), int((x1 - x0) * pad_ratio)
    y0, y1 = max(0, y0 - pad_y), min(binary.shape[0], y1 + pad_y)
    x0, x1 = max(0, x0 - pad_x), min(binary.shape[1], x1 + pad_x)

    return Image.fromarray(binary[y0:y1, x0:x1])


def embed_user_sketch(image: Image.Image) -> np.ndarray:
    """사용자가 올린 손그림 -> 정제/크롭 -> CLIP 임베딩."""
    cleaned = clean_and_crop_sketch(image)
    return clip_embed(cleaned)


def embed_product_photo(model: torch.nn.Module, image_path: Path) -> tuple[np.ndarray, np.ndarray, float]:
    """상품 사진 -> PiDiNet 스케치화 -> (CLIP 임베딩, HOG 임베딩, 가로/세로 비율)."""
    sketch = to_sketch(model, image_path)
    return clip_embed(Image.fromarray(sketch)), hog_embed(sketch), aspect_ratio(sketch)


def build_index(df: pd.DataFrame, model: torch.nn.Module) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    if FEATURE_CACHE.exists() and HOG_CACHE.exists() and RATIO_CACHE.exists():
        return np.load(FEATURE_CACHE), np.load(HOG_CACHE), np.load(RATIO_CACHE)
    clip_feats, hog_feats, ratios = [], [], []
    for _, row in df.iterrows():
        c, h, r = embed_product_photo(model, DATA_ROOT / row["image_path"])
        clip_feats.append(c)
        hog_feats.append(h)
        ratios.append(r)
    X, H, R = np.vstack(clip_feats), np.vstack(hog_feats), np.array(ratios)
    FEATURE_CACHE.parent.mkdir(exist_ok=True)
    np.save(FEATURE_CACHE, X)
    np.save(HOG_CACHE, H)
    np.save(RATIO_CACHE, R)
    return X, H, R


def _cosine_all(q: np.ndarray, M: np.ndarray) -> np.ndarray:
    qn = q / (np.linalg.norm(q) + 1e-8)
    Mn = M / (np.linalg.norm(M, axis=1, keepdims=True) + 1e-8)
    return Mn @ qn


def _filter_with_widening(R: np.ndarray, q_ratio: float, min_candidates: int = MIN_CANDIDATES,
                           steps=WIDEN_STEPS) -> tuple[np.ndarray, float]:
    """tolerance를 좁게 시작해서, 후보가 min_candidates보다 적으면 단계적으로 완화.

    정답이 필터에 통째로 걸러지는 사고(3번 실험에서 10개 중 2개 발생)를 막기 위한 안전장치.
    """
    for tol in steps:
        keep = np.where(np.abs(np.log2(R / q_ratio)) <= tol)[0]
        if len(keep) >= min_candidates:
            return keep, tol
    return np.arange(len(R)), float("inf")  # 그래도 부족하면 필터 없이 진행


def search(df: pd.DataFrame, X: np.ndarray, H: np.ndarray, R: np.ndarray, sketch_image: Image.Image, k: int = 5,
           use_attribute_filter: bool = True, use_ensemble: bool = True, clip_weight: float = CLIP_WEIGHT):
    """속성 필터(비율, 부족하면 자동 완화) -> 후보군 좁힘 -> CLIP(+HOG 앙상블)로 재랭킹."""
    cleaned = clean_and_crop_sketch(sketch_image)
    cleaned_arr = np.array(cleaned)
    q_clip = clip_embed(cleaned)
    q_hog = hog_embed(cleaned_arr)
    q_ratio = aspect_ratio(cleaned_arr)

    if use_attribute_filter:
        keep, used_tolerance = _filter_with_widening(R, q_ratio)
    else:
        keep, used_tolerance = np.arange(len(df)), None

    clip_sims = _cosine_all(q_clip, X[keep])
    if use_ensemble:
        hog_sims = _cosine_all(q_hog, H[keep])
        scores = clip_weight * clip_sims + (1 - clip_weight) * hog_sims
    else:
        hog_sims = np.zeros_like(clip_sims)
        scores = clip_sims

    order = np.argsort(-scores)[:k]
    results = [
        {
            "product_id": int(df.iloc[keep[i]]["product_id"]),
            "name": df.iloc[keep[i]]["name"],
            "price": df.iloc[keep[i]]["price"],
            "score": round(float(scores[i]), 4),
            "clip": round(float(clip_sims[i]), 4),
            "hog": round(float(hog_sims[i]), 4),
        }
        for i in order
    ]
    return results, len(keep), q_ratio, used_tolerance


def compare_pair(sketch_path: str, photo_path: str, model: torch.nn.Module | None = None) -> float:
    """1:1 비교용 헬퍼. 지금까지 대화에서 손으로 하던 실험을 함수 하나로."""
    model = model or load_pidinet()
    f_sketch = embed_user_sketch(Image.open(sketch_path))
    f_photo, _hog, _ratio = embed_product_photo(model, Path(photo_path))
    return float(f_sketch @ f_photo / (np.linalg.norm(f_sketch) * np.linalg.norm(f_photo) + 1e-8))


if __name__ == "__main__":
    p_sketch = r"c:\Users\user\Downloads\스크린샷, 2026-09-15 오전 8.52.26.png"
    p_photo = r"c:\Users\user\Pictures\Screenshots\스크린샷 2026-09-14 161926.png"

    sim = compare_pair(p_sketch, p_photo)
    print(f"파이프라인 유사도 (크롭/정제 스케치 vs PiDiNet+CLIP 사진): {sim:.4f}")

    print("\n상품 카탈로그 전체 검색 데모 (속성필터 + 앙상블 단계별 비교):")
    df = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
    model = load_pidinet()
    X, H, R = build_index(df, model)

    configs = [
        ("필터X / CLIP만", False, False),
        ("필터O(자동완화) / CLIP만", True, False),
        ("필터O / CLIP+HOG 앙상블", True, True),
    ]
    for label, use_filter, use_ens in configs:
        results, n_candidates, q_ratio, used_tol = search(
            df, X, H, R, Image.open(p_sketch), k=5, use_attribute_filter=use_filter, use_ensemble=use_ens
        )
        print(f"\n--- {label} (쿼리 비율 {q_ratio:.2f}, tolerance {used_tol}, 후보 {n_candidates}개) ---")
        for rank, r in enumerate(results, 1):
            print(f"{rank}. #{r['product_id']} {r['name'][:30]} "
                  f"(score {r['score']} = clip {r['clip']} / hog {r['hog']}, {r['price']}원)")
