"""시연용 더미 평점: 완료된 sketch_search job마다 결과 상위 몇 개에 가짜 평점(is_dummy=true)을 단다.

평점 입력 UI가 아직 없어서 대시보드/재학습 흐름을 보여주려고 만든 데이터 -- 순위가 높을수록
점수가 높게 나오도록만 흉내 냄(실제 만족도 아님). 이걸로 재학습하면 "현재 검색 결과를 더 강화"하는
방향으로만 학습되므로 실제 성능 향상 근거로 쓰면 안 됨. 재실행해도 (job, 상품) 중복은 건너뜀.

지우기: delete from search_ratings where is_dummy;
실행: cd backend && python -m scripts.seed_dummy_ratings
"""

import asyncio
import json
import random
import sys
from datetime import timedelta
from pathlib import Path

import asyncpg

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shared.config import load_settings  # noqa: E402


def dummy_ratings(job_id: str, matches: list[dict]) -> list[tuple[int, int]]:
    """(product_id, rating) 목록. job id로 시드 고정 -> 재실행해도 같은 값."""
    rng = random.Random(job_id)
    ranks = sorted(rng.sample(range(min(5, len(matches))), k=min(rng.randint(1, 3), len(matches))))
    out = []
    for rank in ranks:
        score = 4.7 - 0.55 * rank + rng.gauss(0, 0.9)  # 1위 평균 ~4.7, 5위 ~2.5
        out.append((matches[rank]["id"], max(1, min(5, round(score)))))
    return out


async def main() -> None:
    conn = await asyncpg.connect(load_settings().database_url)
    jobs = await conn.fetch(
        "select id, result, updated_at from jobs where job_type = 'sketch_search' and status = 'done'"
    )
    rows = []
    for j in jobs:
        matches = json.loads(j["result"]).get("matches", []) if j["result"] else []
        for i, (product_id, rating) in enumerate(dummy_ratings(str(j["id"]), matches)):
            rows.append((j["id"], product_id, rating, j["updated_at"] + timedelta(minutes=1 + i)))
    await conn.executemany(
        """insert into search_ratings (job_id, product_id, rating, is_dummy, created_at)
           select $1, $2, $3, true, $4 where exists (select 1 from products where id = $2)
           on conflict (job_id, product_id) do nothing""",
        rows,
    )
    total = await conn.fetchval("select count(*) from search_ratings where is_dummy")
    await conn.close()
    print(f"job {len(jobs)}개에서 더미 평점 {len(rows)}개 생성 시도, 현재 더미 평점 총 {total}개")


if __name__ == "__main__":
    # 1위가 가장 높은 점수를 받는 경향인지 자체 확인
    sample = [r for k in range(500) for r in dummy_ratings(f"job-{k}", [{"id": n} for n in range(10)])]
    assert all(1 <= r <= 5 for _, r in sample)
    avg = lambda pid: sum(r for p, r in sample if p == pid) / max(1, sum(p == pid for p, _ in sample))  # noqa: E731
    assert avg(0) > avg(4), (avg(0), avg(4))
    asyncio.run(main())
