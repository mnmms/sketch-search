"""관리자 대시보드 "재학습" -> 평점 4점 이상 (스케치, 상품) 쌍으로 CLIP 쿼리 어댑터 이어서 학습 -> 검증 -> 배포.

analysis/train_adapter_stand.py(오프라인, 손그림 233개 + 합성데이터로 처음부터 학습)와 달리
현재 배포된 어댑터에서 시작해 사용자 평점 쌍으로만 짧게 미세조정한다(작은 lr) -- 서버에는 합성데이터
생성에 필요한 원본 CSV/이미지가 없고, 기존 학습 결과를 버리지 않기 위함.

검증: 평점 쌍을 job(스케치) 단위로 80/20 분리, val에서 기존 vs 신규 어댑터로 실제 검색과 같은
CLIP 0.3 + DINOv3 0.7 점수를 매겨 정답 상품 순위 비교(비율/카테고리 필터는 생략 -> 서비스 수치보다 어려운 조건).
Top-5(우선 지표) -> Top-1 순으로 기존보다 나빠지지 않을 때만 배포.
"""

import asyncio
import copy
import hashlib
import io
import json
import logging

import asyncpg
import numpy as np
import torch
import torch.nn.functional as F

from shared import pgmq
from worker.model_loader import ProjectionHead, QueryAdapter
from worker.pipeline import CLIP_WEIGHT, DINO_WEIGHT, process_sketch_search
from worker.storage import download_image, get_client

log = logging.getLogger("worker")
MIN_TRAIN_PAIRS = 10
EPOCHS, LR, TEMPERATURE = 30, 1e-4, 0.07


def _is_val(job_id) -> bool:
    """job id 해시로 고정 분리(재실행해도 같은 스케치는 항상 같은 쪽) -- 같은 스케치가 양쪽에 섞이면 누수."""
    return hashlib.md5(str(job_id).encode()).digest()[0] < 256 * 0.2


def _vec(text: str) -> np.ndarray:
    return np.array(json.loads(text), dtype=np.float32)


def _evaluate(head, Q_clip, Q_dino, target, cat_clip_n, cat_dino_n) -> dict:
    """정답 상품의 앙상블 점수 순위 -> Top-1/Top-5 적중률."""
    with torch.no_grad():
        q = Q_clip if head is None else head(Q_clip)
        score = CLIP_WEIGHT * (F.normalize(q, dim=1) @ cat_clip_n.T) + DINO_WEIGHT * (F.normalize(Q_dino, dim=1) @ cat_dino_n.T)
        rank = (score > score.gather(1, target[:, None])).sum(dim=1)  # 정답보다 점수 높은 상품 수 = 0부터 순위
    return {"top1": round((rank < 1).float().mean().item(), 4), "top5": round((rank < 5).float().mean().item(), 4)}


def train_adapter(head, Q, target, cat_clip_n):
    """현재 어댑터(없으면 새 헤드)에서 시작해 InfoNCE로 미세조정. finetune_projection.train과 같은 손실."""
    head = copy.deepcopy(head) if head is not None else ProjectionHead(dim=cat_clip_n.shape[1])
    head.train()
    opt = torch.optim.Adam(head.parameters(), lr=LR)
    for _ in range(EPOCHS):
        opt.zero_grad()
        logits = F.normalize(head(Q), dim=1) @ cat_clip_n.T / TEMPERATURE
        loss = F.cross_entropy(logits, target)
        loss.backward()
        opt.step()
    head.eval()
    return head, loss.item()


async def sync_adapter(conn: asyncpg.Connection, adapter: QueryAdapter, bucket: str) -> None:
    """가장 최근 배포된 재학습 어댑터로 교체(다른 워커가 배포한 것도 여기서 따라감). 검색 job마다 호출."""
    try:
        row = await conn.fetchrow("select id, checkpoint_path from retrain_runs where promoted order by id desc limit 1")
    except asyncpg.UndefinedTableError:  # 0005 마이그레이션 적용 전
        return
    if row is None or row["id"] == adapter.version:
        return
    head = ProjectionHead()
    data = download_image(get_client(), row["checkpoint_path"], bucket=bucket)
    head.load_state_dict(torch.load(io.BytesIO(data), map_location="cpu"))
    head.eval()
    adapter.head, adapter.version = head, row["id"]
    log.info("CLIP 어댑터 교체: 재학습 #%s", row["id"])


async def run_retrain(pool: asyncpg.Pool, settings, msg, worker_name: str, clip_embed, dinov3_embed,
                      adapter: QueryAdapter) -> None:
    run_id = msg.body["run_id"]
    async with pool.acquire() as conn:
        # catalog_sync와 같은 이유로 시작하자마자 ack(visibility timeout보다 오래 걸림)
        await pgmq.delete(conn, settings.catalog_queue_name, msg.msg_id)
        await conn.execute(
            "update retrain_runs set status = 'running', started_at = now(), worker = $2 where id = $1", run_id, worker_name,
        )
    try:
        async with pool.acquire() as conn:
            await sync_adapter(conn, adapter, settings.models_bucket)  # 최신 배포본 기준으로 비교/학습
            pairs = await conn.fetch(
                """select r.job_id, j.sketch_path, r.product_id, r.is_dummy
                   from search_ratings r join jobs j on j.id = r.job_id join products p on p.id = r.product_id
                   where r.rating >= 4 and p.status = 'active' and p.embedding_clip is not null
                     and j.sketch_path is not null"""
            )
            catalog = await conn.fetch(
                """select id, embedding_clip::text as c, embedding_dino::text as d from products
                   where status = 'active' and embedding_clip is not null and embedding_dino is not null"""
            )
        cat_index = {r["id"]: i for i, r in enumerate(catalog)}
        cat_clip_n = F.normalize(torch.tensor(np.stack([_vec(r["c"]) for r in catalog])), dim=1)
        cat_dino_n = F.normalize(torch.tensor(np.stack([_vec(r["d"]) for r in catalog])), dim=1)

        # 스케치별 원본 CLIP(어댑터 적용 전)/DINOv3 쿼리 임베딩 -- 검색과 같은 정규화(process_sketch_search)
        storage = get_client()
        emb = {}
        for job_id, path in {(p["job_id"], p["sketch_path"]) for p in pairs}:
            image_bytes = download_image(storage, path, bucket=settings.sketch_bucket)
            q_clip, q_dino, _ = process_sketch_search(image_bytes, clip_embed, dinov3_embed)
            emb[job_id] = (_vec(q_clip), _vec(q_dino))

        def tensors(rows):
            return (torch.tensor(np.stack([emb[r["job_id"]][0] for r in rows])),
                    torch.tensor(np.stack([emb[r["job_id"]][1] for r in rows])),
                    torch.tensor([cat_index[r["product_id"]] for r in rows]))

        train_rows = [p for p in pairs if not _is_val(p["job_id"])]
        val_rows = [p for p in pairs if _is_val(p["job_id"])]
        async with pool.acquire() as conn:
            await conn.execute(
                "update retrain_runs set n_pairs = $2, n_dummy = $3, n_train = $4, n_val = $5 where id = $1",
                run_id, len(pairs), sum(p["is_dummy"] for p in pairs), len(train_rows), len(val_rows),
            )
        if len(train_rows) < MIN_TRAIN_PAIRS or not val_rows:
            raise ValueError(f"학습 쌍 부족(train {len(train_rows)} / val {len(val_rows)}, 최소 train {MIN_TRAIN_PAIRS} + val 1)")

        Q_tr, _, t_tr = tensors(train_rows)
        Q_va_c, Q_va_d, t_va = tensors(val_rows)
        new_head, loss = await asyncio.to_thread(train_adapter, adapter.head, Q_tr, t_tr, cat_clip_n)
        old = _evaluate(adapter.head, Q_va_c, Q_va_d, t_va, cat_clip_n, cat_dino_n)
        new = _evaluate(new_head, Q_va_c, Q_va_d, t_va, cat_clip_n, cat_dino_n)
        promoted = (new["top5"], new["top1"]) >= (old["top5"], old["top1"])
        log.info("retrain %s: val old %s -> new %s, 배포=%s", run_id, old, new, promoted)

        checkpoint_path = None
        if promoted:
            buf = io.BytesIO()
            torch.save(new_head.state_dict(), buf)
            checkpoint_path = f"adapters/retrain_{run_id}.pt"
            storage.storage.from_(settings.models_bucket).upload(
                checkpoint_path, buf.getvalue(), {"content-type": "application/octet-stream", "upsert": "true"},
            )
            adapter.head, adapter.version = new_head, run_id

        async with pool.acquire() as conn:
            await conn.execute(
                """update retrain_runs set status = 'done', finished_at = now(), metrics = $2, promoted = $3,
                          checkpoint_path = $4 where id = $1""",
                run_id, json.dumps({"old": old, "new": new, "loss": round(loss, 4)}), promoted, checkpoint_path,
            )
    except Exception as e:  # noqa: BLE001
        log.exception("retrain %s 실패", run_id)
        async with pool.acquire() as conn:
            await conn.execute(
                "update retrain_runs set status = 'failed', finished_at = now(), error_message = $2 where id = $1",
                run_id, str(e)[:500],
            )
