"""관리자 대시보드(backend/dashboard/index.html) 서빙 + 실데이터 집계 API.

인증 없음(시연용) -- 공개 배포 전에 접근 제한 필요.
"""

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse

from api import db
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


    return {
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

