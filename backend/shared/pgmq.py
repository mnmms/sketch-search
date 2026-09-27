"""pgmq(Supabase Postgres 확장) 얇은 래퍼. asyncpg로 SQL 함수 직접 호출.

Redis 없이 SQS 유사 enqueue/dequeue/visibility timeout을 SQL로 제공하는 확장이라,
별도 클라이언트 라이브러리 없이 `pgmq.*` 함수만 호출하면 된다.
"""

import json
from dataclasses import dataclass
from typing import Any

import asyncpg


@dataclass
class QueueMessage:
    msg_id: int
    body: dict[str, Any]


async def send(conn: asyncpg.Connection, queue: str, body: dict[str, Any]) -> int:
    """job 메시지 enqueue. msg_id 반환."""
    row = await conn.fetchrow("select * from pgmq.send($1::text, $2::jsonb)", queue, json.dumps(body))
    return row[0]


async def read(conn: asyncpg.Connection, queue: str, visibility_timeout: int, qty: int = 1) -> list[QueueMessage]:
    """큐에서 메시지를 읽는다. 읽힌 메시지는 visibility_timeout(초) 동안 다른 워커에게 안 보임 --
    처리 끝나고 delete()로 지워야 완전히 제거됨. delete 안 하고 그대로 두면(워커 크래시 등)
    timeout 경과 후 자동으로 다시 dequeue 가능해짐(pgmq가 재시도를 이렇게 처리).
    """
    rows = await conn.fetch("select * from pgmq.read($1::text, $2::int, $3::int)", queue, visibility_timeout, qty)
    return [QueueMessage(msg_id=r["msg_id"], body=json.loads(r["message"])) for r in rows]


async def delete(conn: asyncpg.Connection, queue: str, msg_id: int) -> None:
    await conn.execute("select pgmq.delete($1::text, $2::bigint)", queue, msg_id)
