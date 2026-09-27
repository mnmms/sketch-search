"""기존 정제본 카탈로그(로컬 CSV+이미지)를 Supabase(products 테이블+product-images 버킷)로 마이그레이션.

1회성 스크립트. `seller_id=NULL`로 시딩(스펙 문서 "레거시 CSV 업로드는 seller_id=NULL인
일회성 스크립트로 유지" 그대로). CLIP은 PiDiNet 스케치화된 이미지로, DINOv3는 원본사진
그대로 임베딩(HANDOFF.md §6-2 근거 -- 두 모델이 반대 성질이라 같은 원본사진을 다르게 처리).

실행 전: backend/.env에 SUPABASE_URL/SUPABASE_SERVICE_KEY/DATABASE_URL 채워야 함.
실행: cd backend && python -m scripts.seed_products
"""

import asyncio
import sys
from pathlib import Path

import asyncpg
import pandas as pd
from PIL import Image
from supabase import create_client

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "analysis"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pidinet_sketch import load_pidinet, to_sketch  # noqa: E402
from pipeline import aspect_ratio, clip_embed, dinov3_embed  # noqa: E402
from shared.config import load_settings  # noqa: E402

CLEAN_CSV = REPO_ROOT / "data" / "ohou_lighting_products_final_clean.csv"
IMAGE_DIR = REPO_ROOT / "data" / "ohou_lighting_images"


async def main() -> None:
    settings = load_settings()
    supabase = create_client(settings.supabase_url, settings.supabase_service_key)
    pool = await asyncpg.create_pool(settings.database_url, min_size=1, max_size=3)

    df = pd.read_csv(CLEAN_CSV, encoding="utf-8-sig")
    print(f"{len(df)}개 시딩 시작")

    pidinet_model = load_pidinet()

    async with pool.acquire() as conn:
        existing = await conn.fetch("select source_id from products where source_id is not null")
        done_ids = {r["source_id"] for r in existing}

    inserted, skipped = 0, 0
    for i, row in df.iterrows():
        product_id = int(row["product_id"])
        if product_id in done_ids:
            skipped += 1
            continue

        local_path = REPO_ROOT / row["image_path"]
        if not local_path.exists():
            print(f"  #{product_id}: 이미지 파일 없음, 건너뜀")
            continue

        raw_image = Image.open(local_path).convert("RGB")
        sketch = to_sketch(pidinet_model, local_path)  # CLIP 카탈로그 임베딩용(PiDiNet 스케치화)

        q_clip = str(clip_embed(Image.fromarray(sketch)).tolist())  # pgvector 텍스트 형식(asyncpg는 list 거부)
        q_dino = str(dinov3_embed(raw_image).tolist())  # DINOv3는 원본사진 그대로
        ratio = float(aspect_ratio(sketch))

        storage_path = f"seed/{product_id}.jpg"
        with open(local_path, "rb") as f:
            supabase.storage.from_(settings.product_bucket).upload(
                storage_path, f.read(), {"content-type": "image/jpeg", "upsert": "true"},
            )

        price = None if pd.isna(row["price"]) else float(row["price"])
        async with pool.acquire() as conn:
            await conn.execute(
                """insert into products
                   (source_id, name, brand, price, image_url, storage_path, ratio,
                    embedding_clip, embedding_dino, seller_id, status)
                   values ($1, $2, $3, $4, $5, $6, $7, $8, $9, null, 'active')
                   on conflict (source_id) do nothing""",
                product_id, row["name"], row.get("brand"), price, row.get("image_url"),
                storage_path, ratio, q_clip, q_dino,
            )
        inserted += 1
        if inserted % 100 == 0:
            print(f"  {inserted}개 삽입, {skipped}개 스킵 (진행: {i+1}/{len(df)})")

    await pool.close()
    print(f"완료: {inserted}개 삽입, {skipped}개 이미 있어서 스킵")


if __name__ == "__main__":
    asyncio.run(main())
