"""6074개 전체 카탈로그의 DINOv3(원본사진, 스케치화 안 함) 인덱스 구축 (체크포인트 지원).

기존 idx6074_ids.npy(순서 고정)를 그대로 따라가서 idx6074_clip.npy/idx6074_ratio.npy와
같은 행 순서로 쓸 수 있게 만든다. DINOv3는 PiDiNet 스케치화 없이 원본사진 그대로
넣는 게 더 잘 맞는 걸 135개 카탈로그에서 확인했음(eval_dinov3.py 관련 실험, pipeline.py
build_dinov3_raw_index 참고) -- 그래서 PiDiNet 단계 자체가 필요없어 CLIP+DINOv2
인덱싱(build_index_6074.py)보다 빠르다.
"""
import time
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image

from clip_similarity_search import DATA_ROOT
from pipeline import dinov3_embed

CSV_PATH = DATA_ROOT / "data" / "ohou_lighting_products_final.csv"
OUT_DIR = Path(__file__).resolve().parent / "eda_out"
OUT_DIR.mkdir(exist_ok=True)

IDS_PATH = OUT_DIR / "idx6074_ids.npy"  # 기존 CLIP/DINOv2 인덱스와 순서 맞추려고 그대로 재사용
DINOV3_PATH = OUT_DIR / "idx6074_dinov3_raw.npy"
PROGRESS_IDS_PATH = OUT_DIR / "idx6074_dinov3_raw_ids.npy"  # 체크포인트 진행 추적용

CHECKPOINT_EVERY = 200


def load_checkpoint():
    if PROGRESS_IDS_PATH.exists():
        return list(np.load(PROGRESS_IDS_PATH)), list(np.load(DINOV3_PATH))
    return [], []


def save_checkpoint(ids, feats):
    np.save(PROGRESS_IDS_PATH, np.array(ids))
    np.save(DINOV3_PATH, np.array(feats))


def main():
    if not IDS_PATH.exists():
        raise FileNotFoundError(f"{IDS_PATH} 없음 -- 먼저 build_index_6074.py로 기존 인덱스부터 만들어야 함")
    target_ids = np.load(IDS_PATH)
    full_df = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
    id_to_path = {int(row["product_id"]): row["image_path"] for _, row in full_df.iterrows()}

    ids, feats = load_checkpoint()
    done = set(ids)
    print(f"이어서 시작: 기존 {len(done)}개 처리됨 / 전체 {len(target_ids)}개")

    t0 = time.time()
    processed_this_run = 0
    for pid in target_ids:
        pid = int(pid)
        if pid in done:
            continue
        img = Image.open(DATA_ROOT / id_to_path[pid]).convert("RGB")
        feats.append(dinov3_embed(img))
        ids.append(pid)
        processed_this_run += 1

        if processed_this_run % CHECKPOINT_EVERY == 0:
            save_checkpoint(ids, feats)
            elapsed = time.time() - t0
            rate = elapsed / processed_this_run
            remaining = (len(target_ids) - len(ids)) * rate
            print(f"  {len(ids)}/{len(target_ids)} 저장 -- 이번 실행 {processed_this_run}개, "
                  f"{rate:.2f}s/개, 남은시간 추정 {remaining/60:.1f}분")

    save_checkpoint(ids, feats)
    print(f"\n완료: {len(ids)}/{len(target_ids)}, 총 {(time.time()-t0)/60:.1f}분")

    # idx6074_ids.npy 순서와 정확히 일치하는지 확인(pipeline에서 X/D3 같은 인덱스로 매칭하려면 필수)
    order = {pid: i for i, pid in enumerate(ids)}
    reordered = np.vstack([feats[order[int(pid)]] for pid in target_ids])
    np.save(DINOV3_PATH, reordered)
    print(f"idx6074_ids.npy 순서로 재정렬해서 저장 완료: {reordered.shape}")


if __name__ == "__main__":
    main()
