-- FurniSketch 백엔드 초기 스키마
-- 스펙: docs/superpowers/specs/2026-09-14-inference-architecture-design.md
--
-- Supabase SQL Editor에서 그대로 실행하거나 `supabase db push`로 적용.
-- pgmq는 Supabase 프로젝트에서 Database > Extensions에서 먼저 켜야 하는 경우가 있음
-- (대시보드에 없으면 아래 CREATE EXTENSION이 대신 처리).

create extension if not exists vector;
create extension if not exists pgmq;

-- ============================================================
-- products: 기존 오늘의집 시딩 카탈로그 + 판매자 등록 상품 공용 테이블
-- ============================================================
create table if not exists products (
  id             bigint primary key generated always as identity,
  source_id      bigint unique,  -- 오늘의집 시딩 카탈로그의 원래 product_id (판매자 등록 상품은 null)
  name           text,
  brand          text,
  price          numeric,
  image_url      text,           -- 원본 외부 URL(시딩 카탈로그용, 참고용)
  storage_path   text,           -- Supabase Storage 안의 실제 경로(product-images 버킷 기준)
  ratio          double precision,             -- 가로/세로 비율(속성 필터용)
  embedding_clip vector(512),                  -- CLIP(ViT-B/32)
  embedding_dino vector(1024),                 -- DINOv3(ViT-L/16), 원본사진 그대로 계산(스케치화 안 함)
  seller_id      uuid references auth.users(id) on delete set null,  -- null이면 시딩 카탈로그(1회성 임포트)
  status         text not null default 'processing'
                 check (status in ('processing', 'active', 'suspended', 'failed')),
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now()
);

create index if not exists products_status_idx on products (status);
create index if not exists products_seller_idx on products (seller_id);

-- 코사인 거리(<=>) 기준 근사 최근접 이웃 인덱스. 카탈로그 규모가 수만 건 이상으로
-- 커지면 lists 파라미터 재튜닝 필요(HANDOFF.md 참고).
create index if not exists products_embedding_clip_idx
  on products using ivfflat (embedding_clip vector_cosine_ops) with (lists = 100);
create index if not exists products_embedding_dino_idx
  on products using ivfflat (embedding_dino vector_cosine_ops) with (lists = 100);

-- ============================================================
-- jobs: 비동기 작업(구매자 스케치 검색 / 판매자 상품 등록) 공용 테이블
-- ============================================================
create table if not exists jobs (
  id             uuid primary key default gen_random_uuid(),
  user_id        uuid not null references auth.users(id) on delete cascade,
  job_type       text not null check (job_type in ('sketch_search', 'product_ingest')),
  sketch_path    text,               -- job_type=sketch_search 전용(Storage 안 경로)
  product_id     bigint references products(id) on delete cascade,  -- job_type=product_ingest 전용
  status         text not null default 'pending'
                 check (status in ('pending', 'processing', 'done', 'failed')),
  result         jsonb,
  error_message  text,
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now()
);

create index if not exists jobs_user_idx on jobs (user_id);
create index if not exists jobs_status_idx on jobs (status);

-- updated_at 자동 갱신
create or replace function set_updated_at() returns trigger as $$
begin
  new.updated_at = now();
  return new;
end;
$$ language plpgsql;

drop trigger if exists products_set_updated_at on products;
create trigger products_set_updated_at before update on products
  for each row execute function set_updated_at();

drop trigger if exists jobs_set_updated_at on jobs;
create trigger jobs_set_updated_at before update on jobs
  for each row execute function set_updated_at();

-- ============================================================
-- pgmq 큐 생성
-- ============================================================
select pgmq.create('furnisketch_jobs');

-- ============================================================
-- RLS
-- ============================================================
alter table products enable row level security;
alter table jobs enable row level security;

-- 구매자: active 상품만 조회 가능
create policy products_select_active on products
  for select using (status = 'active');

-- 판매자: 본인이 등록한 상품은 상태 무관하게 조회 가능
create policy products_select_own on products
  for select using (seller_id = auth.uid());

-- 판매자: 본인 상품만 UPDATE 시도 가능(어떤 컬럼을 얼마나 바꿀 수 있는지는
-- API 레이어에서 추가로 제한 -- active<->suspended 전이만 허용, 스펙 참고)
create policy products_update_own on products
  for update using (seller_id = auth.uid())
  with check (seller_id = auth.uid());

-- jobs: 본인 job만 조회/생성 가능
create policy jobs_select_own on jobs
  for select using (user_id = auth.uid());
create policy jobs_insert_own on jobs
  for insert with check (user_id = auth.uid());

-- service_role(워커/서버 백엔드 키)은 RLS를 우회하므로 별도 정책 불필요.
