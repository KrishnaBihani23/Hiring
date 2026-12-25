-- Job collection (Part C).
--
-- job_boards: public job boards found for companies (Greenhouse, Lever,
-- Ashby APIs, or a careers page with schema.org JobPosting data).
-- Backend-only. Shared jobs (owner_user_id null) come only from these
-- boards. Pasted jobs (owner_user_id set) stay private to their owner.
-- saved_jobs: a user's bookmarks.

-- --------------------------------------------------------------- job_boards
create table if not exists public.job_boards (
    id uuid primary key default gen_random_uuid(),
    company_id uuid references public.companies (id) on delete set null,
    ats_type text not null check (ats_type in ('greenhouse', 'lever', 'ashby', 'schema_org')),
    -- board token / site name for ATS boards; the careers page URL for schema_org
    slug text not null,
    board_name text,
    found_via text not null check (found_via in ('company_site', 'web_search')),
    status text not null default 'active' check (status in ('active', 'invalid', 'blocked')),
    last_success_at timestamptz,
    last_attempt_at timestamptz,
    next_fetch_at timestamptz not null default now(),
    fetching_started_at timestamptz,
    consecutive_failures integer not null default 0,
    last_error text,
    jobs_open integer not null default 0,
    created_at timestamptz not null default now(),
    constraint job_boards_unique unique (ats_type, slug),
    constraint job_boards_slug_length check (char_length(slug) between 1 and 2000)
);

create index if not exists idx_job_boards_due on public.job_boards (next_fetch_at) where status = 'active';
create index if not exists idx_job_boards_company on public.job_boards (company_id);

alter table public.job_boards enable row level security;
-- backend-only: no policies

-- --------------------------------------------------------------------- jobs
alter table public.jobs
    add column if not exists company_name text,
    add column if not exists board_id uuid references public.job_boards (id) on delete set null,
    add column if not exists status text not null default 'open',
    add column if not exists locations text[] not null default '{}',
    add column if not exists cities text[] not null default '{}',
    add column if not exists is_remote boolean not null default false,
    add column if not exists experience_level text,
    add column if not exists experience_evidence text,
    add column if not exists department text,
    add column if not exists first_seen_at timestamptz not null default now(),
    add column if not exists last_seen_at timestamptz not null default now(),
    add column if not exists last_checked_at timestamptz not null default now(),
    add column if not exists closed_at timestamptz,
    add column if not exists dedupe_key text,
    add column if not exists updated_at timestamptz not null default now();

alter table public.jobs
    add constraint jobs_status_check check (status in ('open', 'closed')),
    add constraint jobs_closed_at_check check ((status = 'closed') = (closed_at is not null)),
    add constraint jobs_cities_check check (cities <@ array['pune', 'bengaluru', 'remote_india']::text[]),
    add constraint jobs_experience_check check (experience_level is null or experience_level in ('fresher', 'internship')),
    -- A fresher/internship label must say where in the job text it came from.
    add constraint jobs_experience_evidence_check check (experience_level is null or experience_evidence is not null),
    add constraint jobs_title_length check (char_length(title) between 1 and 300),
    add constraint jobs_description_length check (description is null or char_length(description) <= 30000),
    add constraint jobs_link_scheme check (
        (job_url is null or job_url ~* '^https?://') and (apply_url is null or apply_url ~* '^https?://')
    ),
    -- Shared jobs always come from a board.
    add constraint jobs_shared_from_board check (owner_user_id is not null or source in ('greenhouse', 'lever', 'ashby', 'schema_org'));

create index if not exists idx_jobs_status on public.jobs (status);
create index if not exists idx_jobs_board on public.jobs (board_id);
create index if not exists idx_jobs_cities on public.jobs using gin (cities);
create index if not exists idx_jobs_experience on public.jobs (experience_level);
create index if not exists idx_jobs_dedupe on public.jobs (dedupe_key) where owner_user_id is null and status = 'open';

-- --------------------------------------------------------------- saved_jobs
create table if not exists public.saved_jobs (
    user_id uuid not null references auth.users (id) on delete cascade,
    job_id uuid not null references public.jobs (id) on delete cascade,
    created_at timestamptz not null default now(),
    primary key (user_id, job_id)
);

create index if not exists idx_saved_jobs_job on public.saved_jobs (job_id);

alter table public.saved_jobs enable row level security;
create policy "saved_jobs_select_own" on public.saved_jobs
    for select to authenticated using (user_id = auth.uid());
create policy "saved_jobs_insert_own" on public.saved_jobs
    for insert to authenticated with check (user_id = auth.uid());
create policy "saved_jobs_delete_own" on public.saved_jobs
    for delete to authenticated using (user_id = auth.uid());

-- A user can only save a job they can see (shared, or pasted by them) -
-- also enforced for the backend's own role.
create trigger saved_jobs_visible_job
    before insert or update of job_id, user_id on public.saved_jobs
    for each row execute function public.enforce_visible_job();

-- ------------------------------------------------------------ claim boards
create or replace function public.claim_due_job_boards(p_limit integer, p_stale_seconds integer)
returns setof public.job_boards
language plpgsql
security definer
set search_path = ''
as $$
begin
    return query
    update public.job_boards jb
       set fetching_started_at = now()
     where jb.id in (
        select b.id from public.job_boards b
         where b.status = 'active'
           and b.next_fetch_at <= now()
           and (b.fetching_started_at is null
                or b.fetching_started_at < now() - make_interval(secs => p_stale_seconds))
         order by b.next_fetch_at
         for update skip locked
         limit p_limit
     )
    returning jb.*;
end;
$$;

revoke all on function public.claim_due_job_boards(integer, integer) from public, anon, authenticated;
grant execute on function public.claim_due_job_boards(integer, integer) to service_role;
