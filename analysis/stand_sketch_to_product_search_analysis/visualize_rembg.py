"""배경 제거 전처리 과정 + 효과 시각화.

(1) 과정: 손그림 | 원본사진 | rembg 마스크 | 배경제거+bbox 크롭(=DINOv3 입력)  -- 배경 비율이 다른 예시를 자동 선택
(2) 효과: 스케치별 정답 순위 (원본 vs 배경제거) 산점도, 좋아진/나빠진 개수

예시는 하드코딩 없이 정답 상품의 배경 비율(bg_frac) 분위수로 자동 선택한다.
선행: analyze_failures.py 가 만든 failures_results.csv (같은 STAND_ANALYSIS_OUT 폴더)
"""
import argparse
import sys
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd
from PIL import Image
from rembg import new_session, remove

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from analyze_stand import CSV_PATH, OUT_DIR, SKETCH_DIR  # noqa: E402
from build_rembg_index import ALPHA_THR, PAD  # noqa: E402
from clip_similarity_search import DATA_ROOT  # noqa: E402

BASE, AFTER = "앙상블(원본)", "앙상블(DINOv3 배경제거)"
QUANTILES = (0.1, 0.4, 0.7, 0.95)


def rembg_steps(session, path):
    rgb = Image.open(path).convert("RGB")
    rgba = remove(rgb, session=session)
    alpha = np.array(rgba.split()[3])
    ys, xs = np.where(alpha > ALPHA_THR)
    h, w = alpha.shape
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    px, py = int((x1 - x0) * PAD), int((y1 - y0) * PAD)
    box = (max(0, x0 - px), max(0, y0 - py), min(w, x1 + px + 1), min(h, y1 + py + 1))
    cropped = rgba.crop(box)
    on_white = Image.new("RGB", cropped.size, (255, 255, 255))
    on_white.paste(cropped, mask=cropped.split()[3])
    return rgb, Image.fromarray(alpha), on_white, box


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-label", type=int, default=None)
    ap.add_argument("--seed", type=int, default=0)
    ap.parse_args()  # 쿼리 선택은 failures_results.csv에 이미 반영돼 있음
    res = pd.read_csv(OUT_DIR / "failures_results.csv")
    df = pd.read_csv(CSV_PATH)
    path_of = dict(zip(df.product_id, df.image_path))
    session = new_session("u2net")

    picks = []
    for lab in ("장스탠드", "단스탠드"):
        sub = res[res.label == lab].sort_values("bg_frac").reset_index(drop=True)
        for qt in QUANTILES:
            picks.append(sub.iloc[int(qt * (len(sub) - 1))])

    fig, axes = plt.subplots(len(picks), 4, figsize=(11, 2.6 * len(picks)))
    for r, row in enumerate(picks):
        rgb, mask, on_white, box = rembg_steps(session, DATA_ROOT / path_of[int(row.product_id)])
        imgs = [Image.open(SKETCH_DIR / row.file), rgb, mask, on_white]
        titles = [f"① 손그림 ({row.label})",
                  f"② 원본사진 (배경 {row.bg_frac:.0%})",
                  "③ rembg 마스크(알파)",
                  f"④ 배경제거+크롭 (정답순위 {int(row[BASE])}→{int(row[AFTER])}등)"]
        for c in range(4):
            axes[r, c].imshow(imgs[c], cmap="gray" if c == 2 else None); axes[r, c].axis("off")
            axes[r, c].set_title(titles[c], fontsize=7)
    fig.suptitle("배경 제거 전처리 과정 (예시는 배경 비율 분위수로 자동 선택)\n"
                 "④가 DINOv3 카탈로그 입력, 순위는 앙상블 기준(원본→배경제거)", fontsize=10)
    fig.tight_layout(rect=[0, 0, 1, 0.965]); fig.savefig(OUT_DIR / "9_rembg_process.png", dpi=130); plt.close(fig)

    a, b = res[BASE].to_numpy(float), res[AFTER].to_numpy(float)
    better, worse, same = int((b < a).sum()), int((b > a).sum()), int((b == a).sum())
    fig, ax = plt.subplots(figsize=(5.8, 5.4))
    for lab, c in [("장스탠드", "#4338ca"), ("단스탠드", "#d97706")]:
        s = res[res.label == lab]
        ax.scatter(s[BASE], s[AFTER], s=16, alpha=0.65, color=c, label=lab)
    lim = [0.8, max(a.max(), b.max()) * 1.2]
    ax.plot(lim, lim, "k--", lw=0.8); ax.set_xscale("log"); ax.set_yscale("log"); ax.set_xlim(lim); ax.set_ylim(lim)
    ax.set_xlabel("정답 순위: 앙상블(원본)"); ax.set_ylabel("정답 순위: 앙상블(배경제거)")
    ax.set_title(f"대각선 아래 = 배경제거가 더 좋음\n좋아짐 {better} / 나빠짐 {worse} / 동일 {same}  (스케치 {len(res)}개)", fontsize=9)
    ax.legend(fontsize=8)
    fig.tight_layout(); fig.savefig(OUT_DIR / "10_rembg_rank_scatter.png", dpi=150); plt.close(fig)
    msg = f"배경제거로 정답 순위: 좋아짐 {better} / 나빠짐 {worse} / 동일 {same} (총 {len(res)}개)"
    print(msg)
    (OUT_DIR / "rembg_effect_counts.txt").write_text(msg, encoding="utf-8")


if __name__ == "__main__":
    main()
