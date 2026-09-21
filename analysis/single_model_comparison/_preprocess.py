"""3모델 비교 공통 전처리: rembg(배경 제거) [+ 자동 크롭] + Canny 외곽선 추출.

상품 사진(gallery)을 손그림과 같은 도메인(검은 선 / 흰 배경)에 가깝게 변환해서
도메인 갭을 줄이는 효과가 있는지 확인하기 위한 전처리.

크롭은 사람이 이미지마다 눈으로 좌표를 찍는 방식(analysis/crop_rembg_outline_pipeline_demo.ipynb의
CROP_BOX)은 이미지 1장 전용이라 gallery 전체에 못 씀 -- 대신 rembg가 이미 픽셀 단위로
피사체/배경을 분리해주니, 그 알파 마스크의 bounding box를 이미지마다 자동으로 계산해서 크롭한다
(rembg_crop_outline). 하드코딩된 좌표가 전혀 없어 gallery 크기에 상관없이 그대로 스케일된다.

쿼리(손그림)는 이미 같은 도메인이라 전처리 대상이 아니고, gallery(상품 사진)에만 적용한다.
"""

import cv2
import numpy as np
from PIL import Image
from rembg import remove


def _outline(bgr: np.ndarray, k: int = 5) -> np.ndarray:
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    blurred = cv2.GaussianBlur(gray, (5, 5), 1.4)
    edges = cv2.Canny(blurred, 50, 150)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    dilated = cv2.dilate(edges, kernel, iterations=1)
    closed = cv2.morphologyEx(dilated, cv2.MORPH_CLOSE, kernel)
    return 255 - closed  # 반전: 검은 선 / 흰 배경 (스케치와 같은 극성)


def _to_outline_rgb(rgba: Image.Image) -> Image.Image:
    on_white = Image.new("RGB", rgba.size, (255, 255, 255))
    on_white.paste(rgba, mask=rgba.split()[3])
    bgr = cv2.cvtColor(np.array(on_white), cv2.COLOR_RGB2BGR)
    return Image.fromarray(cv2.cvtColor(_outline(bgr), cv2.COLOR_GRAY2RGB))


def _auto_bbox(rgba: Image.Image, alpha_threshold: int = 10, padding_frac: float = 0.08):
    """알파 채널에서 불투명(피사체) 영역의 bounding box를 자동 계산. 실패 시 None."""
    alpha = np.array(rgba.split()[3])
    ys, xs = np.where(alpha > alpha_threshold)
    if len(xs) == 0 or len(ys) == 0:
        return None
    h, w = alpha.shape
    x0, x1 = int(xs.min()), int(xs.max())
    y0, y1 = int(ys.min()), int(ys.max())
    pad_x = int((x1 - x0) * padding_frac)
    pad_y = int((y1 - y0) * padding_frac)
    return (max(0, x0 - pad_x), max(0, y0 - pad_y), min(w, x1 + pad_x + 1), min(h, y1 + pad_y + 1))


def rembg_outline(image: Image.Image) -> Image.Image:
    """상품 사진(RGB) -> 배경 제거 + 외곽선 추출 (RGB, 검은 선/흰 배경)."""
    rembg_result = remove(image.convert("RGB"))  # RGBA, 배경 투명
    return _to_outline_rgb(rembg_result)


def rembg_crop_outline(image: Image.Image) -> Image.Image:
    """상품 사진(RGB) -> 배경 제거 -> 알파 마스크 bbox로 자동 크롭 -> 외곽선 추출.

    bbox는 이미지마다 rembg 결과에서 직접 계산하므로 수동 좌표가 없고, 어떤 gallery
    크기에도 그대로 적용 가능하다.
    """
    rembg_result = remove(image.convert("RGB"))  # RGBA
    bbox = _auto_bbox(rembg_result)
    cropped = rembg_result.crop(bbox) if bbox else rembg_result
    return _to_outline_rgb(cropped)


PREPROCESSORS = {
    "rembg_outline": rembg_outline,
    "rembg_crop_outline": rembg_crop_outline,
}
