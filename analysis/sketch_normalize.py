"""사용자 손그림 정규화 강화: 선 굵기 통일 + 기울기 보정 + 배경 이진화 강건화.

기존 clean_and_crop_sketch()는 고정 임계값(120) 이진화 + bbox 크롭만 한다.
실제 손그림은 사람마다 펜 굵기·스캔 밝기·기울어진 각도가 제각각이라, 이걸
통일해주면 CLIP/DINOv2가 "그림 스타일" 차이가 아니라 "형태" 차이에 더
집중할 수 있을 거라는 가설로 3가지를 추가.
"""
import cv2
import numpy as np
from PIL import Image


def _otsu_binary(gray: np.ndarray) -> np.ndarray:
    """고정 임계값(120) 대신 Otsu로 자동 임계값 -- 스캔 밝기 편차에 강건."""
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    # Otsu는 어느 쪽이 잉크인지 모름 -- 면적이 작은 쪽을 잉크(선)로 가정
    # (손그림은 대부분 여백이고 선이 차지하는 면적이 작다는 전제)
    if np.sum(binary == 0) > np.sum(binary == 255):
        binary = 255 - binary
    return binary


def _deskew(binary: np.ndarray) -> np.ndarray:
    """잉크 픽셀의 minAreaRect 각도로 기울기 보정."""
    ys, xs = np.where(binary < 128)
    if len(ys) < 10:
        return binary
    pts = np.column_stack([xs, ys]).astype(np.float32)
    rect = cv2.minAreaRect(pts)
    angle = rect[-1]
    if angle < -45:
        angle += 90
    if abs(angle) < 1 or abs(angle) > 44:  # 이미 거의 수평/의미없는 각도는 건드리지 않음
        return binary
    h, w = binary.shape
    M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(binary, M, (w, h), borderValue=255)


def _normalize_thickness(binary: np.ndarray, target_width: int = 3) -> np.ndarray:
    """선을 뼈대(1px)로 얇힌 뒤 target_width로 다시 두껍게 -- 펜 굵기 차이 제거.

    cv2.ximgproc(contrib) 없이 표준 모폴로지 스켈레톤 알고리즘으로 직접 구현.
    """
    ink = (binary < 128).astype(np.uint8) * 255
    skeleton = np.zeros_like(ink)
    element = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
    img = ink.copy()
    while True:
        eroded = cv2.erode(img, element)
        opened = cv2.dilate(eroded, element)
        temp = cv2.subtract(img, opened)
        skeleton = cv2.bitwise_or(skeleton, temp)
        img = eroded
        if cv2.countNonZero(img) == 0:
            break

    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (target_width, target_width))
    thickened = cv2.dilate(skeleton, kernel)
    return 255 - thickened  # 흰 배경/검은 선 컨벤션으로 복귀


def clean_and_crop_sketch_v2(image: Image.Image, pad_ratio: float = 0.12,
                              deskew: bool = True, normalize_thickness: bool = True) -> Image.Image:
    gray = np.array(image.convert("L"))
    binary = _otsu_binary(gray)

    if deskew:
        binary = _deskew(binary)
    if normalize_thickness:
        binary = _normalize_thickness(binary)

    ys, xs = np.where(binary < 200)
    if len(ys) == 0:
        return Image.fromarray(binary)
    y0, y1, x0, x1 = ys.min(), ys.max(), xs.min(), xs.max()
    pad_y, pad_x = int((y1 - y0) * pad_ratio), int((x1 - x0) * pad_ratio)
    y0, y1 = max(0, y0 - pad_y), min(binary.shape[0], y1 + pad_y)
    x0, x1 = max(0, x0 - pad_x), min(binary.shape[1], x1 + pad_x)
    return Image.fromarray(binary[y0:y1, x0:x1])
