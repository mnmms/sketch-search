-- 검색결과 평점(재학습 데이터) + 재학습 실행 기록/배포 모델 버전.
-- 재학습: 관리자 대시보드 "재학습" -> furnisketch_catalog 큐(관리 작업 공용) -> 워커(worker/retrain.py)가
-- 평점 4점 이상 (스케치, 상품) 쌍으로 CLIP 쿼리 어댑터를 이어서 학습 -> 검증 Top-5가 기존 이상이면
-- models 버킷에 올리고 promoted=true -> 모든 워커가 다음 검색부터 새 어댑터 사용.
create table if not exists search_ratings (
  id          bigint primary key generated always as identity,
  job_id      uuid not null references jobs(id) on delete cascade,  -- sketch_search job(스케치 = jobs.sketch_path)
  product_id  bigint not null references products(id) on delete cascade,
  rating      smallint not null check (rating between 1 and 5),
  is_dummy    boolean not null default false,  -- scripts/seed_dummy_ratings.py가 만든 가짜 평점
  created_at  timestamptz not null default now(),
  unique (job_id, product_id)
);

create table if not exists retrain_runs (
  id              bigint primary key generated always as identity,
  status          text not null default 'pending' check (status in ('pending', 'running', 'done', 'failed')),
  n_pairs         int,      -- 학습에 쓸 수 있는 평점 4+ 쌍
  n_dummy         int,      -- 그중 더미 평점
  n_train         int,
  n_val           int,
  metrics         jsonb,    -- {old: {top1, top5}, new: {top1, top5}, loss}
  promoted        boolean not null default false,
  checkpoint_path text,     -- models 버킷 경로
  error_message   text,
  worker          text,
  created_at      timestamptz not null default now(),
  started_at      timestamptz,
  finished_at     timestamptz
);

alter table search_ratings enable row level security;
alter table retrain_runs enable row level security;
