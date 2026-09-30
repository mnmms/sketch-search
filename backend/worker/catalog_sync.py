"""관리자 대시보드 "지금 수집" -> 오늘의집 카테고리 스크래핑 -> 신규 상품 임베딩/적재 -> 검증.

스크래핑은 analysis/scrape_ohou_multi.py(Selenium, headless Chrome)를 그대로 재사용하고,
임베딩은 scripts/seed_products.py와 같은 방식(CLIP은 PiDiNet 스케치화, DINOv3는 원본사진)이라
기존 시딩 카탈로그와 섞여도 검색 점수가 일관됨. 결과/검증은 catalog_syncs 행에 기록.
"""

import asyncio
import io
import json
import logging

import asyncpg
import requests
from PIL import Image

from shared import pgmq
from worker.storage import get_client

log = logging.getLogger("worker")
MIN_IMAGE_BYTES = 500  # 이보다 작으면 placeholder/깨진 응답(.claude/commands/ohou-collect.md 기준과 동일)


def _scrape(known_ids: set[int], limit: int) -> tuple[int, list[dict]]:
    """카테고리별로 DB에 없는 상품을 최대 limit개씩. (읽은 상품 수, 신규 상품 목록) 반환."""
    from scrape_ohou_multi import CATEGORY_URLS, build_driver, collect_category

    driver = build_driver(headless=True)
    scraped, new_rows, seen = 0, [], set(known_ids)
    try:
        for url in CATEGORY_URLS:
            rows = collect_category(driver, url, seen, target_new=limit)
            scraped += len(rows)
            fresh = [r for r in rows if r["product_id"] not in seen][:limit]
            seen.update(r["product_id"] for r in fresh)
            new_rows.extend(fresh)
    finally:
        driver.quit()
    return scraped, new_rows


def _embed(row: dict, pidinet_model, clip_embed, dinov3_embed) -> tuple[bytes, str, str, float]:
    """이미지 다운로드 + 임베딩. (저장할 JPEG 바이트, clip, dino, ratio) 반환, 실패 시 예외."""
    from pidinet_sketch import to_sketch
    from pipeline import aspect_ratio
    from scrape_ohou_multi import HEADERS

    resp = requests.get(row["image_url"], headers=HEADERS, timeout=15)
    resp.raise_for_status()
    if len(resp.content) < MIN_IMAGE_BYTES:
        raise ValueError(f"이미지 너무 작음({len(resp.content)}B)")
    raw = Image.open(io.BytesIO(resp.content)).convert("RGB")

    sketch = to_sketch(pidinet_model, raw)
    q_clip = str(clip_embed(Image.fromarray(sketch)).tolist())  # pgvector 텍스트 형식
    q_dino = str(dinov3_embed(raw).tolist())
    buf = io.BytesIO()
    raw.save(buf, format="JPEG", quality=92)
    return buf.getvalue(), q_clip, q_dino, float(aspect_ratio(sketch))


async def _verify(conn: asyncpg.Connection, sync_id: int, inserted: int, bucket: str) -> list[dict]:
    """이번 실행이 넣은 상품(products.sync_id)이 검색에 쓸 수 있는 상태인지 DB에서 다시 확인."""
    row = await conn.fetchrow(
        """select count(*) as n,
                  count(*) filter (where embedding_clip is null or embedding_dino is null or ratio is null) as no_vec,
                  count(*) filter (where status <> 'active') as inactive,
                  count(*) filter (where name is null or name = '' or price is null) as no_meta,
                  array_agg(storage_path) as paths
           from products where sync_id = $1""",
        sync_id,
    )
    checks = [
        {"name": "적재 건수 일치", "ok": row["n"] == inserted, "detail": f"DB {row['n']}건 / 워커 집계 {inserted}건"},
        {"name": "임베딩·비율 채워짐", "ok": row["no_vec"] == 0, "detail": f"누락 {row['no_vec']}건"},
        {"name": "검색 노출(active)", "ok": row["inactive"] == 0, "detail": f"active 아님 {row['inactive']}건"},
        {"name": "상품명·가격 채워짐", "ok": row["no_meta"] == 0, "detail": f"누락 {row['no_meta']}건"},
    ]
    try:
        stored = await conn.fetchval(
            "select count(*) from storage.objects where bucket_id = $1 and name = any($2::text[])",
            bucket, row["paths"] or [],
        )
        checks.append({"name": "Storage 이미지 존재", "ok": stored == row["n"], "detail": f"{stored}/{row['n']}건"})
    except asyncpg.PostgresError as e:  # storage 스키마 권한 없는 연결일 수 있음
        checks.append({"name": "Storage 이미지 존재", "ok": False, "detail": f"확인 불가: {e}"})
    return checks


async def run_catalog_sync(pool: asyncpg.Pool, settings, msg, worker_name: str,
                           pidinet_model, clip_embed, dinov3_embed) -> None:
    sync_id, limit = msg.body["sync_id"], msg.body["limit"]
    async with pool.acquire() as conn:
        # 몇 분씩 걸려서 visibility timeout(60초) 지나면 다른 워커가 또 집어감 -> 시작하자마자 ack.
        # ponytail: 워커가 도중에 죽으면 running으로 남음(재시도 없음), 대시보드에서 보고 다시 누르면 됨
        await pgmq.delete(conn, settings.catalog_queue_name, msg.msg_id)
        await conn.execute(
            "update catalog_syncs set status = 'running', started_at = now(), worker = $2 where id = $1",
            sync_id, worker_name,
        )
    try:
        async with pool.acquire() as conn:
            known = {r["source_id"] for r in await conn.fetch("select source_id from products where source_id is not null")}
        scraped, new_rows = await asyncio.to_thread(_scrape, known, limit)
        log.info("catalog_sync %s: 스크랩 %d, 신규 %d", sync_id, scraped, len(new_rows))

        storage = get_client().storage.from_(settings.product_bucket)
        inserted, failures = 0, []
        for row in new_rows:
            pid = row["product_id"]
            try:
                jpeg, q_clip, q_dino, ratio = _embed(row, pidinet_model, clip_embed, dinov3_embed)
                path = f"seed/{pid}.jpg"
                storage.upload(path, jpeg, {"content-type": "image/jpeg", "upsert": "true"})
                async with pool.acquire() as conn:
                    new_id = await conn.fetchval(
                        """insert into products (source_id, name, brand, price, image_url, storage_path, ratio,
                                                 embedding_clip, embedding_dino, status, sync_id)
                           values ($1, $2, $3, $4, $5, $6, $7, $8, $9, 'active', $10)
                           on conflict (source_id) do nothing returning id""",
                        pid, row["name"], row["brand"], row["price"], row["image_url"], path,
                        ratio, q_clip, q_dino, sync_id,
                    )
                if new_id is None:
                    failures.append({"product_id": pid, "reason": "이미 있음(동시 적재)"})
                else:
                    inserted += 1
            except Exception as e:  # noqa: BLE001 -- 상품 하나 실패로 전체 수집을 멈추지 않음
                log.warning("catalog_sync %s: #%s 실패: %s", sync_id, pid, e)
                failures.append({"product_id": pid, "reason": str(e)[:200]})

        async with pool.acquire() as conn:
            checks = await _verify(conn, sync_id, inserted, settings.product_bucket)
            await conn.execute(
                """update catalog_syncs set status = 'done', finished_at = now(), scraped = $2, new_found = $3,
                          inserted = $4, failures = $5, checks = $6 where id = $1""",
                sync_id, scraped, len(new_rows), inserted, json.dumps(failures, ensure_ascii=False),
                json.dumps(checks, ensure_ascii=False),
            )
        log.info("catalog_sync %s 완료: 적재 %d, 실패 %d", sync_id, inserted, len(failures))
    except Exception as e:  # noqa: BLE001 -- 스크래핑 차단/브라우저 실행 실패 등은 실행 전체 실패로 기록
        log.exception("catalog_sync %s 실패", sync_id)
        async with pool.acquire() as conn:
            await conn.execute(
                "update catalog_syncs set status = 'failed', finished_at = now(), error_message = $2 where id = $1",
                sync_id, str(e)[:500],
            )
