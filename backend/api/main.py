"""FastAPI API 서버. 스펙: docs/superpowers/specs/2026-09-14-inference-architecture-design.md #1

- POST /jobs: job_type으로 sketch_search(구매자)/product_ingest(판매자) 분기
- GET /jobs/{id}: job 상태/결과 조회
- GET /products?seller_id=me: 판매자 본인 상품 목록
- PATCH /products/{id}: 판매자 판매상태(active<->suspended) 전환
"""

import json
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from starlette.requests import Request

from api import admin, db, storage
from api.auth import get_current_user_id, get_optional_user_id
from api.schemas import JobCreateResponse, JobStatusResponse, ProductOut, ProductStatusUpdate
from shared import pgmq
from shared.categories import CATEGORY_KEYWORDS
from shared.config import load_settings

settings = load_settings()
limiter = Limiter(key_func=get_remote_address)

MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10MB
ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.init_pool()
    yield
    await db.close_pool()


app = FastAPI(title="FurniSketch API", lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.include_router(admin.router)
# ui/ 정적 페이지(python -m http.server 5173)에서 직접 호출할 수 있게 허용. 배포 시 CORS_ORIGINS로 교체.
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)


async def _read_validated_image(file: UploadFile) -> tuple[bytes, str]:
    if file.content_type not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(status_code=400, detail=f"지원 안 하는 이미지 타입: {file.content_type}")
    content = await file.read()
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail="이미지 용량 초과(10MB)")
    return content, file.content_type


@app.post("/jobs", response_model=JobCreateResponse)
@limiter.limit("30/minute")
async def create_job(
    request: Request,
    job_type: str,
    file: UploadFile,
    category: str | None = None,  # sketch_search 전용, 없으면 전체 카테고리
    user_id: str | None = Depends(get_optional_user_id),
):
    if category and category not in CATEGORY_KEYWORDS:
        raise HTTPException(status_code=400, detail=f"category는 {', '.join(CATEGORY_KEYWORDS)} 중 하나만 허용")
    if job_type not in ("sketch_search", "product_ingest"):
        raise HTTPException(status_code=400, detail="job_type은 sketch_search 또는 product_ingest만 허용")
    if job_type == "product_ingest" and user_id is None:  # 검색은 로그인 없이 허용, 판매자 등록은 소유자 필요
        raise HTTPException(status_code=401, detail="product_ingest는 로그인 필요")

    content, content_type = await _read_validated_image(file)
    pool = db.get_pool()

    if job_type == "sketch_search":
        path = storage.upload_image(settings.sketch_bucket, content, content_type)
        async with pool.acquire() as conn:
            job_row = await conn.fetchrow(
                """insert into jobs (user_id, job_type, sketch_path, status)
                   values ($1, 'sketch_search', $2, 'pending') returning id""",
                user_id, path,
            )
            job_id = job_row["id"]
            await pgmq.send(conn, settings.queue_name, {
                "job_id": str(job_id), "job_type": "sketch_search", "sketch_path": path,
                "category": category or None,
            })
        return JobCreateResponse(job_id=str(job_id))

    # product_ingest
    path = storage.upload_image(settings.product_bucket, content, content_type)
    async with pool.acquire() as conn:
        async with conn.transaction():
            product_row = await conn.fetchrow(
                """insert into products (seller_id, storage_path, status)
                   values ($1, $2, 'processing') returning id""",
                user_id, path,
            )
            product_id = product_row["id"]
            job_row = await conn.fetchrow(
                """insert into jobs (user_id, job_type, product_id, status)
                   values ($1, 'product_ingest', $2, 'pending') returning id""",
                user_id, product_id,
            )
            job_id = job_row["id"]
        await pgmq.send(conn, settings.queue_name, {
            "job_id": str(job_id), "job_type": "product_ingest",
            "product_id": product_id, "storage_path": path,
        })
    return JobCreateResponse(job_id=str(job_id), product_id=product_id)


@app.get("/jobs/{job_id}", response_model=JobStatusResponse)
async def get_job(job_id: str, user_id: str | None = Depends(get_optional_user_id)):
    pool = db.get_pool()
    async with pool.acquire() as conn:
        # sketch_search 결과는 추측 불가한 job id(UUID)만 알면 조회 가능(상품 목록뿐이라 민감정보 없음)
        row = await conn.fetchrow(
            """select id, job_type, status, result, error_message from jobs
               where id = $1 and (job_type = 'sketch_search' or user_id = $2)""",
            job_id, user_id,
        )
    if row is None:
        raise HTTPException(status_code=404, detail="job 없음")
    result = json.loads(row["result"]) if row["result"] else None
    if result and "matches" in result:
        # 상품 이미지는 private 버킷이라 조회 시점에 signed URL을 붙여줌(결과에 저장하면 만료됨)
        matches = result["matches"]
        urls = storage.signed_urls(settings.product_bucket, [m["storage_path"] for m in matches])
        for m, url in zip(matches, urls):
            m["image_url"] = url
    return JobStatusResponse(
        job_id=str(row["id"]),
        job_type=row["job_type"],
        status=row["status"],
        result=result,
        error_message=row["error_message"],
    )


@app.get("/products", response_model=list[ProductOut])
async def list_my_products(seller_id: str, user_id: str = Depends(get_current_user_id)):
    if seller_id != "me":
        raise HTTPException(status_code=400, detail="seller_id는 'me'만 허용(본인 상품만 조회)")
    pool = db.get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "select id, name, brand, price, storage_path, status from products where seller_id = $1 order by created_at desc",
            user_id,
        )
    return [ProductOut(**dict(r)) for r in rows]


_ALLOWED_TRANSITIONS = {("active", "suspended"), ("suspended", "active")}


@app.patch("/products/{product_id}")
async def update_product_status(product_id: int, body: ProductStatusUpdate, user_id: str = Depends(get_current_user_id)):
    pool = db.get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("select seller_id, status from products where id = $1", product_id)
        if row is None:
            raise HTTPException(status_code=404, detail="상품 없음")
        if str(row["seller_id"]) != user_id:  # asyncpg는 uuid를 UUID 객체로 반환
            raise HTTPException(status_code=403, detail="본인 상품이 아님")
        current = row["status"]
        if (current, body.status) not in _ALLOWED_TRANSITIONS:
            raise HTTPException(status_code=409, detail=f"{current} -> {body.status} 전이는 허용 안 됨")
        await conn.execute("update products set status = $1 where id = $2", body.status, product_id)
    return {"ok": True, "status": body.status}


@app.get("/health")
async def health():
    return {"ok": True}
