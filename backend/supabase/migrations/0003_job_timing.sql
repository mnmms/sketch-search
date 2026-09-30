-- 관리자 대시보드(backend/dashboard)용: 큐 대기와 추론 시간을 나눠 재고, 어느 워커가 처리했는지 기록.
-- 추론 시간 = updated_at(done/failed 시점) - started_at, 큐 대기 = started_at - created_at.
alter table jobs add column if not exists started_at timestamptz;
alter table jobs add column if not exists worker text;
create index if not exists jobs_created_idx on jobs (created_at desc);
