-- 오늘의집 상품 수집(관리자 대시보드 "지금 수집" 버튼) 실행 기록 + 검증 결과.
-- API가 행 생성 + pgmq enqueue, 워커(backend/worker/catalog_sync.py)가 스크래핑 -> 임베딩 -> products 적재 -> 검증.
create table if not exists catalog_syncs (
  id             bigint primary key generated always as identity,
  status         text not null default 'pending'
                 check (status in ('pending', 'running', 'done', 'failed')),
  limit_per_category int not null,
  scraped        int,          -- 카테고리 페이지에서 읽은 상품 수
  new_found      int,          -- 그중 DB에 없던 상품 수
  inserted       int,          -- 실제 products에 들어간 수
  failures       jsonb,        -- [{product_id, reason}] 상품 단위 실패(이미지 다운로드/임베딩 등)
  checks         jsonb,        -- [{name, ok, detail}] 적재 후 검증 결과
  error_message  text,         -- 실행 자체가 실패했을 때(스크래핑 차단 등)
  worker         text,
  created_at     timestamptz not null default now(),
  started_at     timestamptz,
  finished_at    timestamptz
);

-- 어느 수집 실행이 넣은 상품인지(검증 쿼리용). 시딩/판매자 등록 상품은 null.
alter table products add column if not exists sync_id bigint references catalog_syncs(id) on delete set null;
create index if not exists products_sync_idx on products (sync_id);

-- 수집 전용 큐(검색/등록 큐와 분리 -- catalog_sync를 모르는 워커가 집어가지 않게)
select pgmq.create('furnisketch_catalog');

-- 정책 없음 = anon/authenticated 접근 불가, service_role(API/워커)만 사용
alter table catalog_syncs enable row level security;
