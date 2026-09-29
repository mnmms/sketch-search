"""워커의 실제 처리 로직: sketch_search(검색) / product_ingest(상품 등록).

임베딩 계산 자체는 analysis/pipeline.py(검증된 오프라인 실험 코드)를 그대로 재사용하고,
여기서는 그 임베딩을 Postgres(pgvector)에 넣고 빼는 부분만 담당한다.

카탈로그가 6074개 규모에서 CLIP 임베딩 공간이 압축돼있다는 게(HANDOFF.md §10-2) 이미
알려진 한계라, 속성 필터(비율)로 후보를 먼저 좁히는 절차는 analysis/pipeline.py의
_filter_with_widening과 동일한 정책(widen_policy=last_step_exception)을 SQL로 재현한다.
"""

import io

import asyncpg
from PIL import Image

WIDEN_STEPS = (0.2, 0.35, 0.6, 1.0)
MIN_CANDIDATES = 15
CLIP_WEIGHT = 0.3
DINO_WEIGHT = 0.7


async def _count_candidates(conn: asyncpg.Connection, q_ratio: float, tol: float, patterns) -> int:
    lo, hi = q_ratio / (2 ** tol) if tol != float("inf") else 0, q_ratio * (2 ** tol) if tol != float("inf") else 1e9
    row = await conn.fetchrow(
        # patterns(카테고리 키워드, shared/categories.py)가 null이면 전체, 아니면 상품명에 키워드 포함
        """select count(*) from products
           where status = 'active' and ratio between $1 and $2
             and ($3::text[] is null or name like any($3::text[]))""",
        lo, hi, patterns,
    )
    return row[0]


async def _pick_ratio_band(conn: asyncpg.Connection, q_ratio: float, patterns=None) -> tuple[float, float]:
    """analysis/pipeline.py의 _filter_with_widening(policy='last_step_exception') 이식.

    마지막 widen 단계는 멈춤 조건으로 인정하지 않고, 그래도 부족하면 필터 자체를 없앤다
    (HANDOFF.md §6 -- 이 정책 덕분에 Top-10 64.7%->70.6% 개선된 근거가 있어서 그대로 이식).
    """
    for tol in WIDEN_STEPS[:-1]:
        lo, hi = q_ratio / (2 ** tol), q_ratio * (2 ** tol)
        n = await _count_candidates(conn, q_ratio, tol, patterns)
        if n >= MIN_CANDIDATES:
            return lo, hi
    return 0.0, 1e9  # 그래도 부족하면 비율 필터 없이 전체 후보


async def search(conn: asyncpg.Connection, q_clip: str, q_dino: str, q_ratio: float, k: int = 10,
                 patterns: list[str] | None = None):
    """CLIP+DINOv3 앙상블(0.3:0.7)로 재랭킹된 상위 k개 상품 반환. patterns 주면 그 카테고리 안에서만."""
    lo, hi = await _pick_ratio_band(conn, q_ratio, patterns)
    rows = await conn.fetch(
        """
        select id, name, price::float8 as price, storage_path,  -- numeric->Decimal은 json 직렬화 안 됨
               (1 - (embedding_clip <=> $1)) as clip_sim,
               (1 - (embedding_dino <=> $2)) as dino_sim,
               ($3 * (1 - (embedding_clip <=> $1))) + ($4 * (1 - (embedding_dino <=> $2))) as score
        from products
        where status = 'active' and ratio between $5 and $6
          and ($8::text[] is null or name like any($8::text[]))
        order by score desc
        limit $7
        """,
        q_clip, q_dino, CLIP_WEIGHT, DINO_WEIGHT, lo, hi, k, patterns,
    )
    return [dict(r) for r in rows]


def process_sketch_search(image_bytes: bytes, clip_embed, dinov3_embed):
    """스케치 정규화 + CLIP/DINOv3 쿼리 임베딩 계산(DB 접근 없는 순수 계산 부분).

    analysis/pipeline.py의 _normalize_query_sketch/aspect_ratio를 그대로 재사용.
    """
    from pipeline import _normalize_query_sketch, aspect_ratio
    import numpy as np

    image = Image.open(io.BytesIO(image_bytes))
    cleaned = _normalize_query_sketch(image)
    q_clip = clip_embed(cleaned)
    q_dino = dinov3_embed(cleaned)
    q_ratio = aspect_ratio(np.array(cleaned))
    # pgvector 텍스트 형식('[0.1, ...]')으로 넘김 -- asyncpg는 vector 타입을 몰라서 list를 거부함
    return str(q_clip.tolist()), str(q_dino.tolist()), float(q_ratio)


def process_product_ingest(image_bytes: bytes, clip_embed, dinov3_embed):
    """판매자가 올린 상품 원본사진 -> (CLIP 임베딩, DINOv3 임베딩, 비율).

    실물 사진이라 PiDiNet 스케치화는 생략(스펙 §3) -- CLIP은 원래 스케치화된 카탈로그
    기준으로 학습된 인덱스라 원칙적으로는 여기도 스케치화해야 이론상 일관되지만,
    스펙 문서가 명시한 대로 "실물 사진이라 생략"을 그대로 따른다(속도/단순함 우선,
    실측 검증은 아직 안 함 -- HANDOFF.md에 열린 질문으로 남겨둠).
    DINOv3는 원래도 원본사진을 써야 하므로 그대로 적용.
    """
    from pipeline import aspect_ratio
    import numpy as np

    image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    q_clip = clip_embed(image)
    q_dino = dinov3_embed(image)
    q_ratio = aspect_ratio(np.array(image.convert("L")))
    # pgvector 텍스트 형식('[0.1, ...]')으로 넘김 -- asyncpg는 vector 타입을 몰라서 list를 거부함
    return str(q_clip.tolist()), str(q_dino.tolist()), float(q_ratio)
