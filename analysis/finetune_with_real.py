"""실제 손그림 17개를 학습에 섞어서 CLIP 프로젝션 헤드 재파인튜닝.

지난번(finetune_projection.py)엔 학습 데이터가 100% 합성(Canny+왜곡)이라
실제 손그림에 오히려 역효과였다. 이번엔 진짜 손그림을 학습에 섞되,
**leave-one-out**으로 검증한다: 17개 중 1개를 빼고 나머지로 학습 -> 그
1개로 테스트 -> 17번 반복. 이러면 "학습에 쓴 데이터로 시험 본" 게 아니라
정직하게 일반화 성능을 잰다.
"""

import numpy as np
import pandas as pd
import torch
import torch.nn.functional as F
from PIL import Image

from clip_similarity_search import CSV_PATH
from pipeline import build_index, load_pidinet, clean_and_crop_sketch, clip_embed, aspect_ratio, _filter_with_widening
from finetune_projection import ProjectionHead, build_training_data, train
from eval_real_sketches import find_sketches


def embed_real_sketch(path):
    img = Image.open(path)
    cleaned = clean_and_crop_sketch(img)
    return clip_embed(cleaned), aspect_ratio(np.array(cleaned))


def main():
    df = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
    model = load_pidinet()
    X, H, R = build_index(df, model)
    catalog = torch.tensor(X, dtype=torch.float32)

    print("합성 학습 데이터 생성 중 (상품당 4개 왜곡 변형)...")
    Q_syn, idx_syn, _ = build_training_data(df, X, variants_per_item=4)

    real_sketches = find_sketches()
    real_feats, real_idx, real_ratio = [], [], []
    for pid, path in real_sketches:
        match = df.index[df["product_id"] == pid]
        if len(match) == 0:
            continue
        feat, ratio = embed_real_sketch(path)
        real_feats.append(feat)
        real_idx.append(match[0])
        real_ratio.append(ratio)
    real_feats = np.vstack(real_feats)
    print(f"실제 손그림 {len(real_feats)}개 확보\n")

    REPEAT = 8  # 17개뿐이라 반복 오버샘플링해서 학습에 실질적 영향력을 줌

    results_before, results_after = [], []
    n_fail = 0
    for held_out in range(len(real_feats)):
        train_mask = [i for i in range(len(real_feats)) if i != held_out]
        Q_real_train = torch.tensor(np.repeat(real_feats[train_mask], REPEAT, axis=0), dtype=torch.float32)
        idx_real_train = torch.tensor(np.repeat(np.array(real_idx)[train_mask], REPEAT), dtype=torch.long)

        Q_train = torch.cat([Q_syn, Q_real_train], dim=0)
        idx_train = torch.cat([idx_syn, idx_real_train], dim=0)

        head = train(Q_train, idx_train, catalog, epochs=20)

        target_idx = real_idx[held_out]
        keep, tol = _filter_with_widening(R, real_ratio[held_out])  # CLIP/DINOv2와 동일하게 속성 필터 적용
        pid = real_sketches[held_out][0]
        if target_idx not in keep:
            n_fail += 1
            print(f"held-out #{pid}: 필터탈락")
            continue

        q_test = torch.tensor(real_feats[held_out], dtype=torch.float32).unsqueeze(0)
        catalog_sub = catalog[keep]
        catalog_sub_n = F.normalize(catalog_sub, dim=1)
        local_idx = int(np.where(keep == target_idx)[0][0])

        with torch.no_grad():
            sim_before = (catalog_sub_n @ F.normalize(q_test, dim=1)[0]).numpy()
            sim_after = (catalog_sub_n @ F.normalize(head(q_test), dim=1)[0]).numpy()

        rank_before = int(np.argsort(-sim_before).tolist().index(local_idx)) + 1
        rank_after = int(np.argsort(-sim_after).tolist().index(local_idx)) + 1
        results_before.append(rank_before)
        results_after.append(rank_after)

        print(f"held-out #{pid}: 파인튜닝전 {rank_before}위 -> 파인튜닝후(real 포함 재학습) {rank_after}위 "
              f"(후보 {len(keep)}개)")

    def summarize(ranks, label, n_total):
        n = n_total
        top1 = sum(1 for r in ranks if r == 1)
        top5 = sum(1 for r in ranks if r <= 5)
        top10 = sum(1 for r in ranks if r <= 10)
        print(f"{label}: 평균순위(유효 {len(ranks)}) {np.mean(ranks):.1f}  "
              f"Top-1 {top1}/{n}({top1/n:.1%})  Top-5 {top5}/{n}({top5/n:.1%})  Top-10 {top10}/{n}({top10/n:.1%})")

    print(f"\n필터탈락: {n_fail}/{len(real_feats)}")
    summarize(results_before, "파인튜닝 전 (원래 CLIP, 필터 적용)", len(real_feats))
    summarize(results_after, "파인튜닝 후 (real 17개 leave-one-out, 필터 적용)", len(real_feats))


if __name__ == "__main__":
    main()
