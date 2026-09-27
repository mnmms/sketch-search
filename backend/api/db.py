"""asyncpg 커넥션 풀. FastAPI lifespan에서 생성/종료."""

import asyncpg

from shared.config import load_settings

settings = load_settings()

_pool: asyncpg.Pool | None = None


async def init_pool() -> None:
    global _pool
    _pool = await asyncpg.create_pool(settings.database_url, min_size=1, max_size=10)


async def close_pool() -> None:
    if _pool is not None:
        await _pool.close()


def get_pool() -> asyncpg.Pool:
    if _pool is None:
        raise RuntimeError("DB pool 초기화 안 됨 -- init_pool()을 lifespan에서 먼저 호출해야 함")
    return _pool
