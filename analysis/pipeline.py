"""스케치 매칭 최종 파이프라인: 손그림 전처리(정제+크롭) + PiDiNet(사진->스케치) + CLIP 임베딩.

지금까지 실험한 것 중 제일 좋았던 조합을 하나로 합침 (노브 케이스 기준 0.70 -> 0.805):

    1. 사용자 손그림: 이진화로 줄무늬/스캔 노이즈 제거 -> 여백 잘라내고 크롭
    2. 상품 사진: PiDiNet(table5_pidinet)으로 스케치화 -> 같은 "스케치 도메인"으로 맞춤
    3. 둘 다 CLIP(ViT-B/32) 이미지 임베딩 -> 코사인 유사도

similarity_search.py(HOG), clip_similarity_search.py(CLIP raw)와 같은 build_index/search
구조를 따른다. 실제 서비스에서는 상품 인덱스(2번 단계)는 상품 등록 시 미리 한 번만
계산해두고 캐싱하면 되고, 사용자 쿼리(1번 단계)만 요청마다 계산하면 된다.

기본값(속성 필터 O, CLIP+HOG 앙상블 X, CLIP+DINOv2 앙상블 O)은 실제 손그림 17개
(eval_real_sketches.py) 평가로 확정했다:
- HOG 앙상블은 합성 쿼리에서는 도움됐지만 진짜 손그림에서는 Top-1을 오히려
  깎아먹어서(11.8% -> 17.6%, 앙상블 제거 후) 기본값에서 뺐다.
- CLIP(대조학습)과 DINOv2(자기지도학습)는 서로 다른 케이스에서 틀리는 상호보완적
  실패 패턴을 보여서, 둘을 앙상블(CLIP 0.7 : DINOv2 0.3)하니 각각 단독보다
  Top-5 47.1%->58.8%, Top-10 47.1%->64.7%로 개선됨 -- 기본값으로 채택
  (`analysis/eval_clip_dinov2_ensemble.py`).
"""

from pathlib import Path

import cv2
import numpy as np
import pandas as pd
import torch
from PIL import Image
from transformers import AutoImageProcessor, AutoModel

from clip_similarity_search import CSV_PATH, DATA_ROOT, extract_feature as clip_embed, cosine_topk
from pidinet_sketch import load_pidinet, to_sketch
from similarity_search import extract_feature as hog_embed
from sketch_normalize import clean_and_crop_sketch_v2

FEATURE_CACHE = Path(__file__).resolve().parent / "eda_out" / "pipeline_features.npy"
HOG_CACHE = Path(__file__).resolve().parent / "eda_out" / "pipeline_hog_features.npy"
RATIO_CACHE = Path(__file__).resolve().parent / "eda_out" / "pipeline_ratios.npy"
DINO_CACHE = Path(__file__).resolve().parent / "eda_out" / "dinov2_features.npy"
RAW_CLIP_CACHE = Path(__file__).resolve().parent / "eda_out" / "pipeline_raw_clip.npy"
RAW_DINO_CACHE = Path(__file__).resolve().parent / "eda_out" / "pipeline_raw_dino.npy"
DINOV3_RAW_CACHE = Path(__file__).resolve().parent / "eda_out" / "dinov3_raw_features.npy"

DEFAULT_RATIO_TOLERANCE = 0.2  # 0.15는 너무 빡빡해서 정답 자체가 필터에 걸리는 경우 있었음(10개 중 2개) -> 완화
MIN_CANDIDATES = 15  # 카탈로그가 작을 때의 최소 후보수 하한
MIN_CANDIDATES_PCT = 0.15  # 카탈로그 크기에 비례한 최소 후보수(전체의 15%). 135개 기준으로 고정값(15)을
                            # 튜닝했더니 카탈로그가 수천 개로 커지자 너무 좁은 tolerance에서 조기종료해
                            # 필터탈락이 급증(1/18->10/18)하는 문제 확인 -> 비율 기반으로 전환(eval_filter_scale.py)
SMALL_CATALOG_THRESHOLD = 200  # 이 이하 규모는 고정값(15)이 최적, 초과하면 퍼센트 기반으로 전환
WIDEN_STEPS = (0.2, 0.35, 0.6, 1.0)  # 순서대로 시도, 그래도 부족하면 마지막엔 필터 없이 진행

# 단스탠드는 손그림이 실물보다 세로로 좁게(비율<1) 그려지는 경향이 강해서(실측: 상품은 비율>1인데
# 쿼리는 0.67~0.92) 기본 WIDEN_STEPS(최대 2배)로는 필터탈락이 잦았다(820개 카탈로그 112개 표본
# 기준 14/112). tol 상한을 4배(2.0)까지 늘리고 policy="widest"(조건을 만족하는 가장 넓은 tol
# 선택)로 이 카테고리만 바꾸면 필터탈락 0건, Top-5 34.8%->42.0%로 오히려 개선됨(다른 카테고리는
# 안 건드리므로 회귀 없음). last_step_exception은 스텝이 늘어나면 반대로 나빠짐 -- "마지막 스텝은
# 멈추는 조건으로 안 침" 특성상 스텝 추가가 무필터 폴백 대신 진짜 필터링을 발동시켜버림.
WIDE_TOL_STEPS = (0.2, 0.35, 0.6, 1.0, 1.5, 2.0)
WIDE_TOL_CATEGORIES = {"단스탠드"}
# 비율 속성 필터 기본 꺼짐(2026-10-03). 장/단스탠드 손그림 224개 x 카탈로그 2,375개 분석에서 필터를 켜면
# Top-10 36.2%->31.7%(-4.5%p, 95% CI -7.6~-1.3)로 오히려 손해였고 정답 탈락도 7.6%(17개)였다. 손그림 비율과
# 정답 상품 비율의 상관이 0.17뿐이라(오차 중앙값 약 2배) 필터 근거 자체가 약하고, 필터 후 후보도 평균 2,190개라
# 좁히는 효과도 거의 없음(stand_sketch_to_product_search_analysis/out/n112/failures_summary.txt [C][D]).
# 135개/손그림 17개(DINOv2 시절)에선 필터를 무력화하면 손해였던 기록이 있어(widest: Top-5 58.8%->47.1%)
# 코드는 남겨둠 -- use_attribute_filter=True로 넘기면 기존 동작(widen 정책, 단스탠드 분기 포함) 그대로.
DEFAULT_USE_ATTRIBUTE_FILTER = False
CLIP_WEIGHT = 1.0  # HOG 앙상블용 가중치(실제 손그림엔 역효과라 DEFAULT_USE_ENSEMBLE=False로 꺼둠)
DEFAULT_USE_ENSEMBLE = False  # CLIP+HOG 앙상블 (기본 꺼짐)

DINO_WEIGHT = 0.3  # CLIP+DINOv2 앙상블 가중치(dino_backbone="dinov2"일 때만): score = 0.7*CLIP + 0.3*DINOv2
DINOV3_WEIGHT = 0.7  # CLIP+DINOv3 앙상블 가중치(기본값): score = 0.3*CLIP + 0.7*DINOv3.
                      # DINOv3는 DINOv2와 반대로 원본사진(스케치화 안 함)을 쓸 때 더 잘 맞아서
                      # (135개 카탈로그 20개 표본, search() 기본 설정 기준 CLIP+DINOv2 대비
                      # Top-1 25.0%->55.0%, Top-5 60.0%->80.0%, Top-10 65.0%->80.0%;
                      # 6074개 전체 카탈로그 54개 표본에서도 Top-5 11.1%->22.2%로 재현됨,
                      # eval_dinov3.py/build_index_6074_dinov3.py 관련 실험) 가중치도 그만큼 높게 채택.
DEFAULT_USE_DINO_ENSEMBLE = True  # CLIP+DINO 앙상블 (기본 켜짐 -- 실측 최고 성능)
DEFAULT_DINO_BACKBONE = "dinov3"  # DINOv2보다 실측상 확실히 우위(위 DINOV3_WEIGHT 주석 참고).
                                   # DINOv2는 하위호환용으로 dino_backbone="dinov2"로 남겨둠

RATIO_PENALTY_WEIGHT = 0.15  # use_soft_ratio=True일 때 score에서 빼는 비율 불일치 페널티 가중치

DEFAULT_WIDEN_POLICY = "last_step_exception"  # narrowest 대비 트레이드오프 없이 Top-10 64.7%->70.6% 개선(eval_widen_policy.py)

RAW_WEIGHT = 0.2  # 상품 원본사진 임베딩을 스케치 임베딩과 섞는 비율. Top-5 기준 트레이드오프 없이
                  # 개선되는 구간(0.2~0.3)의 보수적인 쪽 채택 -- 0.4 이상은 Top-1은 더 오르지만 Top-5가 하락함
DEFAULT_USE_RAW_BLEND = True  # 상품 원본사진(스케치화 전) 임베딩도 같이 비교 -- 스케치만 쓸 때보다
                              # Top-1 23.5%->29.4%, Top-5 58.8%->64.7% 개선(raw_weight=0.2~0.3에서 확인)

_dino_model = None
_dino_processor = None
_dino3_model = None
_dino3_processor = None
DINOV3_MODEL_NAME = "facebook/dinov3-vitl16-pretrain-lvd1689m"


DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")


def _load_dinov2():
    global _dino_model, _dino_processor
    if _dino_model is None:
        _dino_processor = AutoImageProcessor.from_pretrained("facebook/dinov2-base")
        _dino_model = AutoModel.from_pretrained("facebook/dinov2-base")
        _dino_model.eval()
        _dino_model.to(DEVICE)
    return _dino_model, _dino_processor


@torch.no_grad()
def dinov2_embed(image) -> np.ndarray:
    """이미지(PIL 또는 numpy) -> DINOv2(ViT-B/14) 임베딩."""
    if isinstance(image, np.ndarray):
        image = Image.fromarray(image)
    model, processor = _load_dinov2()
    inputs = processor(images=image.convert("RGB"), return_tensors="pt").to(DEVICE)
    return model(**inputs).pooler_output[0].cpu().numpy()


def load_dino_index() -> np.ndarray:
    """135개 카탈로그의 DINOv2 임베딩 캐시 로드 (analysis/eval_dinov2.py로 미리 생성해둠)."""
    if not DINO_CACHE.exists():
        raise FileNotFoundError(f"{DINO_CACHE} 없음 -- 먼저 eval_dinov2.py를 한 번 실행해 캐시를 만들어야 함")
    return np.load(DINO_CACHE)


def _load_dinov3():
    global _dino3_model, _dino3_processor
    if _dino3_model is None:
        _dino3_processor = AutoImageProcessor.from_pretrained(DINOV3_MODEL_NAME)
        _dino3_model = AutoModel.from_pretrained(DINOV3_MODEL_NAME)
        _dino3_model.eval()
        _dino3_model.to(DEVICE)
    return _dino3_model, _dino3_processor


@torch.no_grad()
def dinov3_embed(image) -> np.ndarray:
    """이미지(PIL 또는 numpy) -> DINOv3(ViT-L/16) 임베딩."""
    if isinstance(image, np.ndarray):
        image = Image.fromarray(image)
    model, processor = _load_dinov3()
    inputs = processor(images=image.convert("RGB"), return_tensors="pt").to(DEVICE)
    return model(**inputs).pooler_output[0].cpu().numpy()


def build_dinov3_raw_index(df: pd.DataFrame) -> np.ndarray:
    """카탈로그 원본사진(스케치화 안 함)의 DINOv3 임베딩 인덱스.

    DINOv2/CLIP과 반대로 DINOv3는 PiDiNet 스케치화된 이미지보다 원본사진을 그대로
    넣을 때 훨씬 잘 맞았다(135개 카탈로그 기준 Top-5 45%->70%, eval_dinov3.py 관련
    실험). 그래서 DINOv2 자리처럼 스케치화 버전을 쓰지 않고 원본사진 전용 인덱스를
    따로 둔다 -- CLIP은 여전히 스케치화된 카탈로그(X)를 쓰고, DINOv3만 원본사진(이
    인덱스)을 써서 서로 다른 표현을 앙상블한다(dino_backbone="dinov3").
    """
    if DINOV3_RAW_CACHE.exists():
        return np.load(DINOV3_RAW_CACHE)
    feats = []
    for _, row in df.iterrows():
        img = Image.open(DATA_ROOT / row["image_path"]).convert("RGB")
        feats.append(dinov3_embed(img))
    D3 = np.vstack(feats)
    DINOV3_RAW_CACHE.parent.mkdir(exist_ok=True)
    np.save(DINOV3_RAW_CACHE, D3)
    return D3


def load_dinov3_raw_index() -> np.ndarray:
    if not DINOV3_RAW_CACHE.exists():
        raise FileNotFoundError(f"{DINOV3_RAW_CACHE} 없음 -- 먼저 build_dinov3_raw_index(df)를 한 번 실행해 캐시를 만들어야 함")
    return np.load(DINOV3_RAW_CACHE)


def build_raw_index(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """상품 원본사진(스케치화 전) CLIP+DINOv2 임베딩 인덱스. use_raw_blend용.

    스케치화(PiDiNet)는 손그림과 도메인은 맞춰주지만 원본 사진의 디테일(질감, 색감,
    실제 형태)을 일부 버린다. 원본사진 임베딩을 스케치 임베딩과 섞으면(raw_weight)
    그 디테일을 일부 되살려서 Top-1/5가 개선됨(eval_dual_representation 실험).
    """
    if RAW_CLIP_CACHE.exists() and RAW_DINO_CACHE.exists():
        return np.load(RAW_CLIP_CACHE), np.load(RAW_DINO_CACHE)
    clip_feats, dino_feats = [], []
    for _, row in df.iterrows():
        img = Image.open(DATA_ROOT / row["image_path"]).convert("RGB")
        clip_feats.append(clip_embed(img))
        dino_feats.append(dinov2_embed(img))
    RC, RD = np.vstack(clip_feats), np.vstack(dino_feats)
    RAW_CLIP_CACHE.parent.mkdir(exist_ok=True)
    np.save(RAW_CLIP_CACHE, RC)
    np.save(RAW_DINO_CACHE, RD)
    return RC, RD


def load_raw_index() -> tuple[np.ndarray, np.ndarray]:
    if not (RAW_CLIP_CACHE.exists() and RAW_DINO_CACHE.exists()):
        raise FileNotFoundError(f"{RAW_CLIP_CACHE} 없음 -- 먼저 build_raw_index(df)를 한 번 실행해 캐시를 만들어야 함")
    return np.load(RAW_CLIP_CACHE), np.load(RAW_DINO_CACHE)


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


def _normalize_query_sketch(image: Image.Image) -> Image.Image:
    """오츠 이진화(고정 임계값보다 스캔 밝기 편차에 강건) + 선굵기 정규화.

    기울기 보정(deskew)은 별도로 실험했으나 조명처럼 비정형 형태에서
    minAreaRect 각도 추정이 노이즈만 만들어 오히려 성능이 떨어져서 뺐다
    (sketch_normalize.py 참고, ablation: otsu+thickness가 otsu+deskew보다 우수).
    """
    return clean_and_crop_sketch_v2(image, deskew=False, normalize_thickness=True)


CATEGORY_KEYWORDS = {
    "스탠드": ["장스탠드", "단스탠드", "스탠드"],
    "벽등": ["벽등", "벽부등", "벽조명", "직부등"],
    "천장등": ["천장등", "방등"],
    "펜던트": ["펜던트", "식탁등"],
    "무드등": ["무드등", "수유등", "취침등"],
    "야외등": ["정원등", "가로등", "투광기"],
    "샹들리에": ["샹들리에"],
}  # 카탈로그 CSV에 카테고리 컬럼이 없어서 상품명 키워드로 대분류 추정(커버리지 87.8%, 6074개 기준)


def infer_category(name) -> str | None:
    """상품명에서 CATEGORY_KEYWORDS 기반 대분류 추정. 못 찾으면 None."""
    if not isinstance(name, str):
        return None
    for category, keywords in CATEGORY_KEYWORDS.items():
        if any(kw in name for kw in keywords):
            return category
    return None


def narrow_by_category(df: pd.DataFrame, category: str, X: np.ndarray, R: np.ndarray,
                        D: np.ndarray | None = None, D3: np.ndarray | None = None):
    """카테고리로 후보군을 미리 좁힌다(비율 필터보다 앞단, search() 호출 전에 쓰는 헬퍼).

    사용자가 스케치와 함께 카테고리(스탠드/벽등/천장등/펜던트/무드등/야외등/샹들리에)를
    직접 골랐다는 전제 -- 스케치 형태만으로 카테고리를 자동판별하는 기능은 아직 없음(UI에서
    선택 단계 추가 필요). 정답 카테고리를 정확히 안다고 가정한 오라클 조건에서 6074개
    카탈로그 54개 표본 기준 Top-1 9.3%->24.1%, Top-5 22.2%->33.3%, Top-10 24.1%->40.7%로
    개선됨(카테고리 자동판별기가 없어서 실사용 시엔 사용자가 잘못 고르면 정답이 아예
    후보에서 빠질 위험 있음 -- 아직 UI 미구현, 실측은 오라클 조건 기준).
    """
    if "category" not in df.columns:
        df = df.assign(category=df["name"].apply(infer_category))
    keep = df.index[df["category"] == category].to_numpy()
    sub_df = df.loc[keep].reset_index(drop=True)
    sub_X = X[keep]
    sub_R = R[keep]
    sub_D = D[keep] if D is not None else None
    sub_D3 = D3[keep] if D3 is not None else None
    return sub_df, sub_X, sub_R, sub_D, sub_D3


def embed_user_sketch(image: Image.Image) -> np.ndarray:
    """사용자가 올린 손그림 -> 정제/크롭 -> CLIP 임베딩."""
    cleaned = _normalize_query_sketch(image)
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
                           steps=WIDEN_STEPS, policy: str = "narrowest") -> tuple[np.ndarray, float]:
    """tolerance를 좁게 시작해서, 후보가 min_candidates보다 적으면 단계적으로 완화.

    정답이 필터에 통째로 걸러지는 사고(3번 실험에서 10개 중 2개 발생)를 막기 위한 안전장치.

    policy:
    - "narrowest"(기본, 기존 동작): 조건을 만족하는 첫 tol에서 바로 멈춤.
      steps 중 마지막 값(가장 넓은 tol)에서 우연히 조건을 만족하면 진짜 무필터 폴백으로
      못 넘어가는 버그가 있음(진단: diagnose_filter2.py, 상품 153988 사례).
    - "last_step_exception": 마지막 steps 값은 멈추는 조건으로 인정하지 않고, 그마저
      부족하면 무필터로 폴백. 153988류(가장 넓은 tol에서도 정답이 창 밖에 있는 경우) 구제.
    - "widest": 조건을 만족하는 tol 중 가장 넓은 것을 선택. 1964051류(좁은 tol에서
      우연히 무관한 후보 15개가 먼저 채워져 조기종료하는 경우) 구제 목적이나, 필터 자체가
      거의 무력화될 위험이 있어 반드시 실측 비교 후 채택 여부 판단할 것(eval_widen_policy.py).
    """
    if policy == "widest":
        best = None
        for tol in steps:
            keep = np.where(np.abs(np.log2(R / q_ratio)) <= tol)[0]
            if len(keep) >= min_candidates:
                best = (keep, tol)
        if best is not None:
            return best
        return np.arange(len(R)), float("inf")

    stoppable_steps = steps[:-1] if policy == "last_step_exception" else steps
    for tol in stoppable_steps:
        keep = np.where(np.abs(np.log2(R / q_ratio)) <= tol)[0]
        if len(keep) >= min_candidates:
            return keep, tol
    return np.arange(len(R)), float("inf")  # 그래도 부족하면 필터 없이 진행


def search(df: pd.DataFrame, X: np.ndarray, H: np.ndarray, R: np.ndarray, sketch_image: Image.Image, k: int = 5,
           use_attribute_filter: bool = DEFAULT_USE_ATTRIBUTE_FILTER, use_ensemble: bool = DEFAULT_USE_ENSEMBLE, clip_weight: float = CLIP_WEIGHT,
           use_dino_ensemble: bool = DEFAULT_USE_DINO_ENSEMBLE, dino_weight: float | None = None, D: np.ndarray | None = None,
           use_soft_ratio: bool = False, ratio_penalty_weight: float = RATIO_PENALTY_WEIGHT,
           widen_policy: str = DEFAULT_WIDEN_POLICY,
           use_raw_blend: bool = DEFAULT_USE_RAW_BLEND, raw_weight: float = RAW_WEIGHT,
           RC: np.ndarray | None = None, RD: np.ndarray | None = None,
           sort_by_price: bool = False, query_type: str = "sketch", pidinet_model: torch.nn.Module | None = None,
           dino_backbone: str = DEFAULT_DINO_BACKBONE, D3: np.ndarray | None = None,
           category: str | None = None):
    """CLIP(+DINOv3/DINOv2/HOG 앙상블)로 카탈로그 전체를 랭킹.

    use_attribute_filter=True면 그 전에 속성 필터(비율, 부족하면 자동 완화)로 후보군을 좁힌다
    (기본 꺼짐 -- 위 DEFAULT_USE_ATTRIBUTE_FILTER 주석 참고).

    use_dino_ensemble=True(기본값)면 CLIP+DINOv2 앙상블(실제 손그림 17개 기준 최고 성능,
    Top-5 47.1%->58.8%)을 쓴다. D를 안 넘기면 캐시(eda_out/dinov2_features.npy)에서 자동 로드.
    use_ensemble(HOG)와 동시에 켜져 있으면 DINOv2 쪽이 우선하고 HOG는 무시한다
    (실측상 CLIP+DINOv2가 제일 좋았던 조합이라 셋을 한꺼번에 섞는 조합은 검증하지 않았음).

    use_soft_ratio=True면 비율을 하드 필터(탈락시 후보에서 아예 제외) 대신 점수 감점으로 바꾼다.
    `_filter_with_widening`이 후보수 조건만 보고 조기종료해 정답을 통째로 걸러내는 경우
    (합성 비교샷처럼 비율이 크게 튀는 상품)를 구제하기 위한 대안 -- 진단: diagnose_filter2.py.

    use_raw_blend=True(기본값)면 상품 스케치 임베딩과 원본사진 임베딩을 raw_weight 비율로
    섞는다(RC/RD 안 넘기면 캐시에서 자동 로드, 없으면 build_raw_index(df)로 먼저 생성해야 함).

    sort_by_price=True면 유사도로 뽑은 top-k는 그대로 두고 결과 표시 순서만 가격 오름차순으로
    바꾼다(정확도 지표에는 영향 없음, UX용).

    query_type="sketch"(기본값)면 Otsu 이진화로 쿼리를 정규화한다 -- 종이에 펜으로 그린
    진짜 손그림에 맞게 튜닝된 방식(eval_real_sketches.py 기준). query_type="photo"면 대신
    PiDiNet(상품 사진 스케치화에 쓰는 모델)으로 엣지를 뽑는다 -- 스크린샷/아이콘/사진처럼
    손그림이 아닌 입력에서 도메인 갭이 줄어들어 더 잘 맞는다(실측 확인됨). 반대로 진짜
    손그림에 photo 모드를 쓰면 오히려 나빠진다(54개 표본 기준 Top-5 11.1%->5.6%) --
    두 모드를 섞어 쓰지 말 것.

    dino_backbone="dinov3"(기본값)면 DINOv3(ViT-L/16)를 쓰고, 카탈로그 쪽은 스케치화하지
    않은 원본사진 인덱스(D3, 안 넘기면 build_dinov3_raw_index(df)로 만든 캐시에서 자동
    로드)를 쓴다 -- DINOv3는 CLIP/DINOv2와 반대로 스케치화된 카탈로그보다 원본사진에서
    훨씬 잘 맞았다(135개 카탈로그 20개 표본, 이 함수 기본 설정 기준 CLIP+DINOv2 대비
    Top-1 25.0%->55.0%, Top-5 60.0%->80.0%, Top-10 65.0%->80.0%; 6074개 전체
    카탈로그 54개 표본에서도 Top-5 11.1%->22.2%로 재현됨, eval_dinov3.py/
    build_index_6074_dinov3.py 참고). dino_backbone="dinov2"로 넘기면 이전 기본값
    그대로 쓸 수 있다(하위호환용, D는 dinov2_features 캐시).

    dino_weight를 안 넘기면(None, 기본값) backbone에 맞는 튜닝된 가중치를 자동으로 쓴다
    (dinov2->0.3, dinov3->0.7). 직접 값을 넘기면 그 값을 그대로 쓴다.

    category를 넘기면(예: narrow_by_category로 카탈로그를 좁힐 때 쓴 카테고리명) WIDE_TOL_CATEGORIES에
    속하는 경우 속성 필터(use_attribute_filter=True일 때만 해당)의 widen_policy/steps를 그 카테고리에 맞게 자동으로 바꾼다(현재는 "단스탠드"만
    해당, widen_policy 인자로 넘긴 값을 덮어씀 -- 위 WIDE_TOL_STEPS 주석 참고).
    """
    if dino_weight is None:
        dino_weight = DINOV3_WEIGHT if dino_backbone == "dinov3" else DINO_WEIGHT
    if query_type == "photo":
        model = pidinet_model or load_pidinet()
        cleaned_arr = to_sketch(model, sketch_image)
        cleaned = Image.fromarray(cleaned_arr)
    else:
        cleaned = _normalize_query_sketch(sketch_image)
        cleaned_arr = np.array(cleaned)
    q_clip = clip_embed(cleaned)
    q_ratio = aspect_ratio(cleaned_arr)

    # 135개 규모(원래 튜닝 기준)에서는 고정값(15)이 최적이고, 퍼센트로 올리면 오히려
    # 후보군이 넓어져서 회귀함(Top-5 64.7%->52.9%, eval_filter_scale.py 재검증). 카탈로그가
    # 커질 때만(> SMALL_CATALOG_THRESHOLD) 퍼센트 기반으로 전환.
    if len(R) <= SMALL_CATALOG_THRESHOLD:
        min_candidates = MIN_CANDIDATES
    else:
        min_candidates = max(MIN_CANDIDATES, int(MIN_CANDIDATES_PCT * len(R)))

    if category in WIDE_TOL_CATEGORIES:
        widen_policy = "widest"
        widen_steps = WIDE_TOL_STEPS
    else:
        widen_steps = WIDEN_STEPS

    if use_soft_ratio:
        keep, used_tolerance = np.arange(len(df)), None
    elif use_attribute_filter:
        keep, used_tolerance = _filter_with_widening(R, q_ratio, min_candidates=min_candidates,
                                                       steps=widen_steps, policy=widen_policy)
    else:
        keep, used_tolerance = np.arange(len(df)), None

    clip_sims = _cosine_all(q_clip, X[keep])
    dino_sims = np.zeros_like(clip_sims)
    hog_sims = np.zeros_like(clip_sims)

    if use_raw_blend:
        if RC is None or RD is None:
            RC, RD = load_raw_index()
        clip_sims = (1 - raw_weight) * clip_sims + raw_weight * _cosine_all(q_clip, RC[keep])

    if use_dino_ensemble:
        if dino_backbone == "dinov3":
            if D3 is None:
                D3 = load_dinov3_raw_index()
            q_dino = dinov3_embed(cleaned)
            dino_sims = _cosine_all(q_dino, D3[keep])
        else:
            if D is None:
                D = load_dino_index()
            q_dino = dinov2_embed(cleaned)
            dino_sims = _cosine_all(q_dino, D[keep])
            if use_raw_blend:
                dino_sims = (1 - raw_weight) * dino_sims + raw_weight * _cosine_all(q_dino, RD[keep])
        scores = (1 - dino_weight) * clip_sims + dino_weight * dino_sims
    elif use_ensemble:
        q_hog = hog_embed(cleaned_arr)
        hog_sims = _cosine_all(q_hog, H[keep])
        scores = clip_weight * clip_sims + (1 - clip_weight) * hog_sims
    else:
        scores = clip_sims

    if use_soft_ratio:
        ratio_penalty = np.abs(np.log2(R[keep] / q_ratio))
        scores = scores - ratio_penalty_weight * ratio_penalty

    order = np.argsort(-scores)[:k]
    results = [
        {
            "product_id": int(df.iloc[keep[i]]["product_id"]),
            "name": df.iloc[keep[i]]["name"],
            "price": df.iloc[keep[i]]["price"],
            "score": round(float(scores[i]), 4),
            "clip": round(float(clip_sims[i]), 4),
            "hog": round(float(hog_sims[i]), 4),
            "dino": round(float(dino_sims[i]), 4),
        }
        for i in order
    ]
    if sort_by_price:
        results.sort(key=lambda r: r["price"])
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
        ("필터X / CLIP만", False, False, False),
        ("필터O(자동완화) / CLIP만", True, False, False),
        ("필터O / CLIP+HOG 앙상블", True, True, False),
        ("필터O / CLIP+DINOv2 앙상블 (기본값)", True, False, True),
    ]
    for label, use_filter, use_ens, use_dino in configs:
        results, n_candidates, q_ratio, used_tol = search(
            df, X, H, R, Image.open(p_sketch), k=5,
            use_attribute_filter=use_filter, use_ensemble=use_ens, use_dino_ensemble=use_dino,
        )
        print(f"\n--- {label} (쿼리 비율 {q_ratio:.2f}, tolerance {used_tol}, 후보 {n_candidates}개) ---")
        for rank, r in enumerate(results, 1):
            print(f"{rank}. #{r['product_id']} {r['name'][:30]} "
                  f"(score {r['score']} = clip {r['clip']} / hog {r['hog']} / dino {r['dino']}, {r['price']}원)")
