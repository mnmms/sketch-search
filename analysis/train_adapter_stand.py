"""장/단스탠드 손그림 233개(장112+단121)로 CLIP 프로젝션 헤드(어댑터) 학습, 체크포인트 저장.

finetune_with_real.py(real 17개, leave-one-out)의 후속. 손그림이 268장까지 늘어난 뒤
(스탠드만 233장) 다시 시도한 결과, 정직한 train/val(80/20) 분리 기준 평균순위 687->395,
Top-5/10 6.5%->8.7%로 개선 확인(EXPERIMENTS.md 참고) -- 이 스크립트는 그 검증 후 실제
서비스에 태울 최종 체크포인트를 "가진 데이터 전부"로 다시 학습해서 저장한다(val 분리 없음,
분리된 학습은 finetune_stand_268 실험 스크립트가 이미 검증 끝냄).

카탈로그는 사람 라벨 기준 장820+단820(다운샘플, seed=42) 1640개. CLIP 임베딩에만 적용되는
잔차 어댑터라 DINOv3 쪽은 그대로 둔다(search()의 CLIP 몫에만 씀).
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline import DATA_ROOT, clip_embed, _normalize_query_sketch
from finetune_projection import build_training_data, train, ProjectionHead
from eval_real_sketches import find_sketches

EDA_OUT = Path(__file__).resolve().parent / "eda_out"
CKPT_PATH = Path(__file__).resolve().parent / "checkpoints" / "projection_head_stand.pt"


def load_stand_catalog():
    """사람 라벨 장820 + 단820(1555에서 다운샘플, seed=42 -- eda_out/*820_labeled_*.npy 캐시와 행 순서 일치).

    반환: (카탈로그 df -- 장 다음 단 순서, [(정답 product_id, 손그림 경로, 카탈로그 행 index)])
    """
    df_all = pd.read_csv(DATA_ROOT / "data" / "ohou_lighting_products_stand_labeled.csv", encoding="utf-8-sig")
    jang_df = df_all[df_all["label"] == "장스탠드"].reset_index(drop=True)
    dan_df_full = df_all[df_all["label"] == "단스탠드"].reset_index(drop=True)

    sketches = find_sketches()
    jang_ids = set(jang_df["product_id"])
    dan_ids_full = set(dan_df_full["product_id"])
    jang_sketches = [(pid, p) for pid, p in sketches if pid in jang_ids]
    dan_sketches_full = [(pid, p) for pid, p in sketches if pid in dan_ids_full]

    # dan을 jang 크기로 다운샘플 (이전 세션과 동일한 seed=42 절차 -- 캐시와 정렬 맞춤)
    target_size = len(jang_df)
    forced_ids = {pid for pid, _ in dan_sketches_full}
    forced_idx = dan_df_full.index[dan_df_full["product_id"].isin(forced_ids)].to_numpy()
    rest_idx = dan_df_full.index[~dan_df_full["product_id"].isin(forced_ids)].to_numpy()
    need_more = target_size - len(forced_idx)
    rng = np.random.default_rng(42)
    extra_idx = rng.choice(rest_idx, size=need_more, replace=False)
    keep_idx = np.sort(np.concatenate([forced_idx, extra_idx]))
    dan_df = dan_df_full.loc[keep_idx].reset_index(drop=True)

    # 정답 상품의 카탈로그 행 index -- (2026-10-01 수정) 예전엔 장스탠드를 손그림 목록 순번(enumerate)으로 넣어서
    # 장 112개 정답이 전부 엉뚱한 상품(카탈로그 0~111행)을 가리켰음. 그 시점 체크포인트는 그 상태로 학습된 것.
    catalog = pd.concat([jang_df, dan_df], ignore_index=True)
    row_of = {pid: i for i, pid in enumerate(catalog["product_id"])}
    all_sketches = [(pid, p, row_of[pid]) for pid, p in jang_sketches + dan_sketches_full if pid in row_of]
    return catalog, all_sketches


def main():
    combined_catalog_df, all_sketches = load_stand_catalog()
    X_cat = np.vstack([np.load(EDA_OUT / "jang820_labeled_clip.npy"), np.load(EDA_OUT / "dan820_labeled_clip.npy")])
    print(f"통합 카탈로그: {len(X_cat)}개 (장{(combined_catalog_df['label'] == '장스탠드').sum()} + 단{(combined_catalog_df['label'] == '단스탠드').sum()})")
    print(f"손그림-카탈로그 매칭 쌍: {len(all_sketches)}개 (전부 학습에 사용, val 분리 없음)")

    real_feats = []
    for pid, path, cat_idx in all_sketches:
        img = Image.open(path)
        cleaned = _normalize_query_sketch(img)
        real_feats.append(clip_embed(cleaned))
    real_feats = np.vstack(real_feats)
    real_idx = np.array([c for _, _, c in all_sketches])

    print("합성 학습 데이터 생성 중 (상품당 4개 왜곡 변형, 카탈로그 1640개)...")
    Q_syn, idx_syn, catalog = build_training_data(combined_catalog_df, X_cat, variants_per_item=4)
    print(f"합성 학습 샘플 {len(Q_syn)}개")

    REPEAT = 3
    Q_real = torch.tensor(np.repeat(real_feats, REPEAT, axis=0), dtype=torch.float32)
    idx_real = torch.tensor(np.repeat(real_idx, REPEAT), dtype=torch.long)
    Q_train = torch.cat([Q_syn, Q_real], dim=0)
    idx_train = torch.cat([idx_syn, idx_real], dim=0)
    print(f"최종 학습 샘플 {len(Q_train)}개 (합성 {len(Q_syn)} + real {len(Q_real)})\n")

    head = train(Q_train, idx_train, catalog, epochs=30)

    CKPT_PATH.parent.mkdir(exist_ok=True)
    torch.save(head.state_dict(), CKPT_PATH)
    print(f"\n체크포인트 저장: {CKPT_PATH}")


if __name__ == "__main__":
    main()
