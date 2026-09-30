"""관리자 대시보드(backend/dashboard/index.html) 서빙 + 실데이터 집계 API.

인증 없음(시연용) -- 공개 배포 전에 접근 제한 필요.
"""

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse

from api import db
from shared import pgmq
from shared.config import load_settings

settings = load_settings()
router = APIRouter(prefix="/admin")
# 로컬(backend/dashboard)과 Docker(/app/dashboard) 둘 다 api/의 형제 디렉터리
DASHBOARD_HTML = Path(__file__).resolve().parent.parent / "dashboard" / "index.html"


@router.get("", include_in_schema=False)
async def dashboard():
    return FileResponse(DASHBOARD_HTML)


@router.get("/stats")
async def stats():
    async with db.get_pool().acquire() as conn:
        inflow = await conn.fetch(
            """select h, count(j.id) filter (where j.job_type = 'sketch_search') as search,
                         count(j.id) filter (where j.job_type = 'product_ingest') as ingest
               from generate_series(date_trunc('hour', now()) - interval '23 hours', date_trunc('hour', now()),
                                    interval '1 hour') h
               left join jobs j on j.created_at >= h and j.created_at < h + interval '1 hour'
               group by h order by h"""
        )
        prev_total = await conn.fetchval(
            """select count(*) from jobs
               where created_at >= date_trunc('hour', now()) - interval '47 hours'
                 and created_at < date_trunc('hour', now()) - interval '23 hours'"""
        )
        # 최근 완료 200건 기준 p95(요청 생성 -> 결과 기록, 큐 대기 포함)
        latency_p95 = await conn.fetchval(
            """select percentile_cont(0.95) within group (order by ms) from (
                 select extract(epoch from updated_at - created_at) * 1000 as ms from jobs
                 where status = 'done' order by updated_at desc limit 200) t"""
        )
        infer = await conn.fetch(
            """select job_type, avg(extract(epoch from updated_at - started_at) * 1000) as avg_ms, count(*) as n
               from jobs where status = 'done' and started_at is not null
                 and updated_at > now() - interval '24 hours'
               group by job_type"""
        )
        # 최근 10분 안에 job을 잡은 워커만 보임(job 없이 놀고 있는 워커는 기록이 없어 안 보임)
        workers = await conn.fetch(
            """select distinct on (worker) worker, status, job_type, id from jobs
               where worker is not null and updated_at > now() - interval '10 minutes'
               order by worker, updated_at desc"""
        )
        queue_length = await conn.fetchval(
            "select queue_length from pgmq.metrics($1::text)", settings.queue_name
        )
        recent = await conn.fetch(
            """select j.created_at, j.job_type, j.status, j.worker, j.error_message,
                      coalesce(p.name, j.result->'matches'->0->>'name') as product_name,  -- 검색은 Top-1 상품명
                      extract(epoch from j.updated_at - coalesce(j.started_at, j.created_at)) * 1000 as ms
               from jobs j left join products p on p.id = j.product_id
               order by j.created_at desc limit 10"""
        )

        catalog = await conn.fetchrow(
            """select count(*) filter (where status = 'active') as active,
                      count(*) filter (where source_id is not null) as ohou,
                      count(*) filter (where seller_id is not null) as seller,
                      max(created_at) filter (where sync_id is not null) as last_synced
               from products"""
        )
        syncs = await conn.fetch(
            """select id, status, limit_per_category, scraped, new_found, inserted, failures, checks,
                      error_message, worker, created_at, finished_at
               from catalog_syncs order by id desc limit 5"""
        )

        # 0005 마이그레이션(평점/재학습) 적용 전이면 해당 카드만 비우고 나머지는 그대로 보여줌
        has_ratings = await conn.fetchval("select to_regclass('public.search_ratings') is not null")
        ratings = has_ratings and await conn.fetchrow(
            """select count(*) as total, count(*) filter (where is_dummy) as dummy, avg(rating)::float8 as avg,
                      array[count(*) filter (where rating = 5), count(*) filter (where rating = 4),
                            count(*) filter (where rating = 3), count(*) filter (where rating = 2),
                            count(*) filter (where rating = 1)] as dist,
                      count(*) filter (where rating >= 4) as pairs
               from search_ratings"""
        )
        retrains = has_ratings and await conn.fetch(
            """select id, status, n_pairs, n_dummy, n_train, n_val, metrics, promoted, error_message, created_at
               from retrain_runs order by id desc limit 5"""
        )
        deployed = has_ratings and await conn.fetchval("select id from retrain_runs where promoted order by id desc limit 1")

    return {
        "ratings": {"total": ratings["total"], "dummy": ratings["dummy"], "avg": ratings["avg"],
                    "dist": list(ratings["dist"]), "pairs": ratings["pairs"]} if has_ratings else None,
        "retrains": [
            {**{k: r[k] for k in ("id", "status", "n_pairs", "n_dummy", "n_train", "n_val", "promoted", "error_message")},
             "metrics": json.loads(r["metrics"]) if r["metrics"] else None,
             "created_at": r["created_at"].isoformat()}
            for r in (retrains or [])
        ],
        "deployed_adapter": deployed or None,  # None = 워커 이미지에 들어있는 기본 체크포인트
        "catalog": {"active": catalog["active"], "ohou": catalog["ohou"], "seller": catalog["seller"],
                    "last_synced": catalog["last_synced"].isoformat() if catalog["last_synced"] else None},
        "syncs": [
            {**{k: r[k] for k in ("id", "status", "limit_per_category", "scraped", "new_found", "inserted",
                                  "error_message", "worker")},
             "failures": json.loads(r["failures"]) if r["failures"] else [],
             "checks": json.loads(r["checks"]) if r["checks"] else [],
             "created_at": r["created_at"].isoformat(),
             "finished_at": r["finished_at"].isoformat() if r["finished_at"] else None}
            for r in syncs
        ],
        "inflow": [{"hour": r["h"].isoformat(), "search": r["search"], "ingest": r["ingest"]} for r in inflow],
        "inflow_prev_total": prev_total,
        "latency_p95_ms": float(latency_p95) if latency_p95 is not None else None,
        "infer": {r["job_type"]: {"avg_ms": float(r["avg_ms"]), "n": r["n"]} for r in infer},
        "workers": [
            {"name": r["worker"], "busy": r["status"] == "processing",
             "job": f"{r['job_type']} {str(r['id'])[:8]}" if r["status"] == "processing" else None}
            for r in workers
        ],
        "queue_length": queue_length,
        "recent": [
            {"time": r["created_at"].isoformat(), "job_type": r["job_type"], "status": r["status"],
             "worker": r["worker"], "target": r["product_name"] or r["error_message"],
             "ms": float(r["ms"]) if r["ms"] is not None else None}
            for r in recent
        ],
    }


@router.post("/catalog-sync")
async def start_catalog_sync(limit: int = Query(20, ge=1, le=200)):
    """오늘의집 카테고리(analysis/scrape_ohou_multi.py의 CATEGORY_URLS)에서 카테고리당 최대 limit개 신규 상품 수집.
    실제 작업은 워커(worker/catalog_sync.py)가 함 -- 여기선 기록 행 생성 + enqueue만."""
    async with db.get_pool().acquire() as conn:
        async with conn.transaction():
            # 동시에 두 번 돌면 같은 상품을 두 워커가 임베딩함 -> 하나만 허용
            await conn.execute("lock table catalog_syncs in share row exclusive mode")
            running = await conn.fetchval("select id from catalog_syncs where status in ('pending', 'running') limit 1")
            if running is not None:
                raise HTTPException(status_code=409, detail=f"이미 진행 중인 수집이 있음(#{running})")
            sync_id = await conn.fetchval(
                "insert into catalog_syncs (limit_per_category) values ($1) returning id", limit
            )
            await pgmq.send(conn, settings.catalog_queue_name, {"job_type": "catalog_sync", "sync_id": sync_id, "limit": limit})
    return {"sync_id": sync_id}


@router.post("/retrain")
async def start_retrain():
    """평점 4점 이상 (스케치, 상품) 쌍으로 CLIP 쿼리 어댑터 재학습. 실제 작업은 워커(worker/retrain.py)."""
    async with db.get_pool().acquire() as conn:
        async with conn.transaction():
            await conn.execute("lock table retrain_runs in share row exclusive mode")
            running = await conn.fetchval("select id from retrain_runs where status in ('pending', 'running') limit 1")
            if running is not None:
                raise HTTPException(status_code=409, detail=f"이미 진행 중인 재학습이 있음(#{running})")
            run_id = await conn.fetchval("insert into retrain_runs default values returning id")
            await pgmq.send(conn, settings.catalog_queue_name, {"job_type": "retrain", "run_id": run_id})
    return {"run_id": run_id}
