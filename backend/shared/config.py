"""API/워커 공용 환경변수 설정. 둘 다 이 모듈을 그대로 import해서 씀."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    supabase_url: str
    supabase_service_key: str
    supabase_jwt_secret: str
    database_url: str
    sketch_bucket: str = "sketch-uploads"
    product_bucket: str = "product-images"
    models_bucket: str = "models"
    queue_name: str = "furnisketch_jobs"
    # 관리 작업(상품 수집/재학습)은 별도 큐 -- 옛 워커(이 작업들을 모름)가 공용 큐에서 집어가 죽는 걸 막음
    catalog_queue_name: str = "furnisketch_catalog"
    model_cache_dir: str = "/model-cache"
    visibility_timeout_seconds: int = 60  # pgmq read visibility timeout
    poll_interval_seconds: float = 2.0


def load_settings() -> Settings:
    def require(name: str) -> str:
        value = os.environ.get(name)
        if not value:
            raise RuntimeError(f"환경변수 {name}이 설정 안 됨 (.env 참고)")
        return value

    return Settings(
        supabase_url=require("SUPABASE_URL"),
        supabase_service_key=require("SUPABASE_SERVICE_KEY"),
        supabase_jwt_secret=require("SUPABASE_JWT_SECRET"),
        database_url=require("DATABASE_URL"),
        model_cache_dir=os.environ.get("MODEL_CACHE_DIR", "/model-cache"),
    )
