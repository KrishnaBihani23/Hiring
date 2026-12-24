-- Jobs: two kinds of rows in one table.
--   1. Shared jobs: owner_user_id is null, sourced by the backend (e.g. a
--      future scraper). Read-only for every logged-in user.
--   2. User-pasted jobs: owner_user_id is set, visible only to that user.
-- (source, external_id) must be unique among shared jobs so the same
-- posting is never duplicated.
create table if not exists public.jobs (
    id uuid primary key default gen_random_uuid(),
    source text not null,
    external_id text,
    title text not null,
    description text,
    location text,
    employment_type text,
    salary text,
    job_url text,
    apply_url text,
    posted_at timestamptz,
    company_id uuid references public.companies (id) on delete set null,
    owner_user_id uuid references auth.users (id) on delete cascade,
    created_at timestamptz not null default now(),

    constraint jobs_owned_or_shared check (
        (owner_user_id is not null) or (external_id is not null)
    )
);

-- Unique only among shared jobs (owner_user_id is null); user-pasted jobs
-- are exempt since they have no external_id/source identity to dedupe on.
create unique index if not exists uq_jobs_shared_source_external_id
    on public.jobs (source, external_id)
    where owner_user_id is null;

create index if not exists idx_jobs_owner_user_id on public.jobs (owner_user_id);
create index if not exists idx_jobs_company_id on public.jobs (company_id);
create index if not exists idx_jobs_posted_at on public.jobs (posted_at desc);

alter table public.jobs enable row level security;

create policy "jobs_select_shared_or_own" on public.jobs
    for select to authenticated
    using (owner_user_id is null or owner_user_id = auth.uid());

create policy "jobs_insert_own" on public.jobs
    for insert to authenticated
    with check (owner_user_id = auth.uid());

create policy "jobs_update_own" on public.jobs
    for update to authenticated
    using (owner_user_id = auth.uid())
    with check (owner_user_id = auth.uid());

create policy "jobs_delete_own" on public.jobs
    for delete to authenticated
    using (owner_user_id = auth.uid());
