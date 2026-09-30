"""추론 워커 진입점. docker-compose up --scale worker=N으로 동일 이미지를 다중 실행.

루프: pgmq에서 job dequeue -> job_type으로 분기 처리 -> 결과를 jobs/products 테이블에
기록 -> pgmq ack(delete). 예외는 각 단계 try/except로 감싸고 jobs.status=failed 기록
(스펙 §"에러 처리").
"""

import asyncio
import json
import logging
import socket
import sys
from pathlib import Path

import asyncpg

# pipeline.py 등 재사용 -- 로컬 개발(repo_root/analysis)과 Docker(/app/analysis, backend/의 형제
# 디렉터리로 COPY됨, Dockerfile.worker 참고) 둘 다에서 찾도록 후보 경로를 순서대로 시도
for _candidate in (
    Path(__file__).resolve().parents[2] / "analysis",  # repo_root/analysis (로컬 개발)
    Path(__file__).resolve().parent.parent / "analysis",  # /app/analysis (Docker)
):
    if _candidate.is_dir():
        sys.path.insert(0, str(_candidate))
        break
else:
    raise RuntimeError("analysis/ 디렉터리를 못 찾음 (pipeline.py 등 필요)")

from shared import pgmq
from shared.categories import name_patterns
from shared.config import load_settings
from worker.catalog_sync import run_catalog_sync
from worker.model_loader import configure_cache_dirs, load_models
from worker.pipeline import process_product_ingest, process_sketch_search, search
from worker.retrain import run_retrain, sync_adapter
from worker.storage import download_image, get_client

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("worker")
WORKER_NAME = socket.gethostname()  # docker에선 컨테이너 id -> 관리자 대시보드 워커 구분용


async def handle_sketch_search(conn: asyncpg.Connection, body: dict, clip_embed_query, dinov3_embed) -> dict:
    image_bytes = download_image(get_client(), body["sketch_path"], bucket="sketch-uploads")
    q_clip, q_dino, q_ratio = process_sketch_search(image_bytes, clip_embed_query, dinov3_embed)
    results = await search(conn, q_clip, q_dino, q_ratio, k=10, patterns=name_patterns(body.get("category")))
    return {"matches": results}


async def handle_product_ingest(conn: asyncpg.Connection, body: dict, clip_embed, dinov3_embed) -> dict:
    image_bytes = download_image(get_client(), body["storage_path"], bucket="product-images")
    q_clip, q_dino, q_ratio = process_product_ingest(image_bytes, clip_embed, dinov3_embed)
    await conn.execute(
        """update products
           set embedding_clip = $1, embedding_dino = $2, ratio = $3, status = 'active'
           where id = $4""",
        q_clip, q_dino, q_ratio, body["product_id"],
    )
    return {"product_id": body["product_id"]}


async def process_one(pool: asyncpg.Pool, settings, msg, clip_embed, dinov3_embed, clip_embed_query) -> None:
    body = msg.body
    job_id, job_type = body["job_id"], body["job_type"]
    async with pool.acquire() as conn:
        await conn.execute(
            "update jobs set status = 'processing', started_at = now(), worker = $2 where id = $1", job_id, WORKER_NAME,
        )
        try:
            if job_type == "sketch_search":
                await sync_adapter(conn, clip_embed_query, settings.models_bucket)  # 재학습 배포본 반영
                result = await handle_sketch_search(conn, body, clip_embed_query, dinov3_embed)
            elif job_type == "product_ingest":
                result = await handle_product_ingest(conn, body, clip_embed, dinov3_embed)
            else:
                raise ValueError(f"모르는 job_type: {job_type}")
            await conn.execute(
                "update jobs set status = 'done', result = $1 where id = $2", json.dumps(result), job_id,
            )
        except Exception as e:  # noqa: BLE001 -- 워커는 뭐가 터지든 job을 failed로 남겨야 함
            log.exception("job %s 처리 실패", job_id)
            await conn.execute(
                "update jobs set status = 'failed', error_message = $1 where id = $2", str(e), job_id,
            )
            if job_type == "product_ingest" and "product_id" in body:
                await conn.execute(
                    "update products set status = 'failed' where id = $1", body["product_id"],
                )
            await pgmq.delete(conn, settings.queue_name, msg.msg_id)
            return

        await pgmq.delete(conn, settings.queue_name, msg.msg_id)
    log.info("job %s (%s) 완료", job_id, job_type)


async def run() -> None:
    settings = load_settings()
    configure_cache_dirs(settings)
    log.info("모델 로딩 중...")
    pidinet_model, clip_embed, dinov3_embed, clip_embed_query = load_models(settings)
    log.info("모델 로딩 완료, 큐 폴링 시작")

    pool = await asyncpg.create_pool(settings.database_url, min_size=1, max_size=5)
    try:
        while True:
            async with pool.acquire() as conn:
                messages = await pgmq.read(conn, settings.queue_name, settings.visibility_timeout_seconds, qty=1)
                # 검색/등록 우선, 비어 있을 때만 관리 작업(대시보드의 상품 수집/재학습)
                catalog = [] if messages else await pgmq.read(
                    conn, settings.catalog_queue_name, settings.visibility_timeout_seconds, qty=1)
            if catalog and catalog[0].body.get("job_type") == "retrain":
                await run_retrain(pool, settings, catalog[0], WORKER_NAME, clip_embed, dinov3_embed, clip_embed_query)
                continue
            if catalog:
                await run_catalog_sync(pool, settings, catalog[0], WORKER_NAME, pidinet_model, clip_embed, dinov3_embed)
                continue
            if not messages:
                await asyncio.sleep(settings.poll_interval_seconds)
                continue
            for msg in messages:
                await process_one(pool, settings, msg, clip_embed, dinov3_embed, clip_embed_query)
    finally:
        await pool.close()


if __name__ == "__main__":
    asyncio.run(run())
