-- 구매자 검색(sketch_search)은 로그인 없이 허용 -> user_id 없는 job 허용.
-- product_ingest는 판매자 소유권 때문에 계속 user_id 필수(check로 강제).
alter table jobs alter column user_id drop not null;
alter table jobs add constraint jobs_ingest_requires_user
  check (job_type = 'sketch_search' or user_id is not null);
