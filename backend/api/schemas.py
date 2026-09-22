from typing import Any, Literal

from pydantic import BaseModel


class JobCreateResponse(BaseModel):
    job_id: str
    product_id: int | None = None


class JobStatusResponse(BaseModel):
    job_id: str
    job_type: Literal["sketch_search", "product_ingest"]
    status: Literal["pending", "processing", "done", "failed"]
    result: dict[str, Any] | None = None
    error_message: str | None = None


class ProductOut(BaseModel):
    id: int
    name: str | None
    brand: str | None
    price: float | None
    storage_path: str | None
    status: str


class ProductStatusUpdate(BaseModel):
    status: Literal["active", "suspended"]
