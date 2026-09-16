import re
from pathlib import Path

import cv2
import matplotlib
import numpy as np
import pandas as pd
from skimage.feature import hog
from sklearn.decomposition import PCA

matplotlib.use("Agg")
import matplotlib.pyplot as plt

DATA_ROOT = Path(__file__).resolve().parents[1]
# 원본 200개 중 65개는 크롤링 오류로 배지/버튼 이미지가 잘못 들어감(중복 파일) -> 제외한 클린 버전 사용
CSV_PATH = DATA_ROOT / "data" / "ohou_lighting_products_clean.csv"
OUT_DIR = Path(__file__).resolve().parent / "eda_out"
OUT_DIR.mkdir(exist_ok=True)

plt.rcParams["font.family"] = "Malgun Gothic"
plt.rcParams["axes.unicode_minus"] = False

df = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
print(f"총 상품 수: {len(df)}")

# ---------- 1. 하위 유형 키워드 분류 ----------
CATEGORY_KEYWORDS = [
    ("펜던트", ["펜던트"]),
    ("무드등", ["무드", "취침등", "수면등"]),
    ("벽등", ["벽등", "벽붙이", "월램프", "브라켓"]),
    ("스탠드", ["스탠드", "장스탠드"]),
    ("천장/시스템", ["천장", "직부", "시스템", "다운라이트", "매입등"]),
]


def classify(name: str) -> str:
    for label, keywords in CATEGORY_KEYWORDS:
        if any(k in name for k in keywords):
            return label
    return "기타"


df["category"] = df["name"].astype(str).apply(classify)
counts = df["category"].value_counts()
print("\n[하위 유형 분포]")
print(counts.to_string())

fig, ax = plt.subplots(figsize=(6, 4))
counts.sort_values(ascending=True).plot.barh(ax=ax, color="#4338ca")
ax.set_xlabel("상품 수")
ax.set_title("오늘의집 조명 200개 — 상품명 키워드 기반 하위 유형 분포")
fig.tight_layout()
fig.savefig(OUT_DIR / "01_category_distribution.png", dpi=150)
plt.close(fig)

# ---------- 2. 결측치 점검 ----------
print("\n[결측치 점검]")
print(df.isna().sum().to_string())
missing_price = df["price"].isna().sum()
print(f"가격 결측 비율: {missing_price}/{len(df)} ({missing_price/len(df):.1%})")

# ---------- 3. 이미지 특징 추출 (HOG) + PCA 2D 시각화 ----------
IMG_SIZE = 128
feats = []
labels = []
missing_images = 0

for _, row in df.iterrows():
    img_path = DATA_ROOT / row["image_path"]
    if not img_path.exists():
        missing_images += 1
        continue
    img = cv2.imread(str(img_path), cv2.IMREAD_GRAYSCALE)
    if img is None:
        missing_images += 1
        continue
    img = cv2.resize(img, (IMG_SIZE, IMG_SIZE))
    feat = hog(img, pixels_per_cell=(16, 16), cells_per_block=(2, 2), feature_vector=True)
    feats.append(feat)
    labels.append(row["category"])

print(f"\n이미지 로드 실패/누락: {missing_images}/{len(df)}")
print(f"특징 추출 성공: {len(feats)}장")

X = np.vstack(feats)
pca = PCA(n_components=2, random_state=0)
X2 = pca.fit_transform(X)
print(f"PCA 설명 분산 비율: {pca.explained_variance_ratio_.round(3).tolist()}")

fig, ax = plt.subplots(figsize=(7, 6))
palette = {
    "펜던트": "#4338ca",
    "무드등": "#0ea5e9",
    "벽등": "#16a34a",
    "스탠드": "#d97706",
    "천장/시스템": "#dc2626",
    "기타": "#94a3b8",
}
for label in df["category"].unique():
    if label not in palette:
        continue
    idx = [i for i, l in enumerate(labels) if l == label]
    if not idx:
        continue
    ax.scatter(X2[idx, 0], X2[idx, 1], s=28, alpha=0.75, label=f"{label} (n={len(idx)})", color=palette.get(label, "#333"))
ax.set_title("조명 상품 이미지 HOG 특징 → PCA 2D 투영")
ax.set_xlabel("PC1")
ax.set_ylabel("PC2")
ax.legend(fontsize=8, loc="best")
fig.tight_layout()
fig.savefig(OUT_DIR / "02_hog_pca_scatter.png", dpi=150)
plt.close(fig)

# ---------- 4. 엣지 밀도 분석 (스케치화 난이도 proxy) ----------
edge_densities = []
edge_by_cat = {}
for _, row in df.iterrows():
    img_path = DATA_ROOT / row["image_path"]
    if not img_path.exists():
        continue
    img = cv2.imread(str(img_path), cv2.IMREAD_GRAYSCALE)
    if img is None:
        continue
    img = cv2.resize(img, (IMG_SIZE, IMG_SIZE))
    edges = cv2.Canny(img, 80, 160)
    density = float((edges > 0).mean())
    edge_densities.append(density)
    edge_by_cat.setdefault(row["category"], []).append(density)

edge_densities = np.array(edge_densities)
print("\n[엣지 밀도 (Canny, 전경 픽셀 비율)]")
print(f"평균 {edge_densities.mean():.4f} / 표준편차 {edge_densities.std():.4f} / "
      f"최소 {edge_densities.min():.4f} / 최대 {edge_densities.max():.4f}")
print("카테고리별 평균 엣지 밀도:")
for cat, vals in sorted(edge_by_cat.items(), key=lambda kv: -np.mean(kv[1])):
    print(f"  {cat}: {np.mean(vals):.4f} (n={len(vals)})")

fig, ax = plt.subplots(figsize=(6, 4))
ax.hist(edge_densities, bins=20, color="#7c3aed", edgecolor="white")
ax.set_xlabel("엣지 픽셀 비율 (Canny)")
ax.set_ylabel("상품 수")
ax.set_title("상품 이미지 엣지 밀도 분포 — 스케치 변환 난이도 편차")
fig.tight_layout()
fig.savefig(OUT_DIR / "03_edge_density_hist.png", dpi=150)
plt.close(fig)

print(f"\n차트 저장 위치: {OUT_DIR}")
