-- Company discovery (Part B).
--
-- Companies and their contacts stay shared reference data: logged-in users
-- may read, only the backend (service role) writes. Discovery runs belong to
-- the user who started them (read-only for that user). Usage counters,
-- query history and the work-claiming functions are backend-only.

-- ---------------------------------------------------------------- companies
alter table public.companies
    add column if not exists description text,
    add column if not exists status text not null default 'pending',
    add column if not exists status_reason text,
    add column if not exists pune_evidence_url text,
    add column if not exists pune_evidence_text text,
    add column if not exists size_evidence text,
    add column if not exists size_source_url text,
    add column if not exists industry_source text,
    add column if not exists contact_form_url text,
    add column if not exists last_checked_at timestamptz,
    add column if not exists next_check_at timestamptz,
    add column if not exists check_attempts integer not null default 0,
    add column if not exists checking_started_at timestamptz,
    add column if not exists updated_at timestamptz not null default now();

alter table public.companies
    add constraint companies_status_check check (status in ('pending', 'verified', 'rejected', 'failed')),
    add constraint companies_description_length check (description is null or char_length(description) <= 600),
    add constraint companies_domain_lowercase check (domain is null or domain = lower(domain)),
    -- A size shown as confirmed must say where it came from.
    add constraint companies_size_needs_source check (
        not size_verified or (size_range is not null and size_source_url is not null and size_evidence is not null)
    ),
    add constraint companies_industry_source_check check (industry_source is null or industry_source in ('ai', 'site'));

create index if not exists idx_companies_status on public.companies (status);
create index if not exists idx_companies_area on public.companies (area);
create index if not exists idx_companies_industry on public.companies (industry);
create index if not exists idx_companies_next_check on public.companies (next_check_at) where status in ('verified', 'failed');

-- -------------------------------------------------------- company_contacts
-- Only contacts published on the company's own website, for business or
-- hiring, with the page they came from.
alter table public.company_contacts
    add column if not exists purpose text not null default 'general';

alter table public.company_contacts
    add constraint company_contacts_type_check check (contact_type in ('email', 'phone', 'contact_form')),
    add constraint company_contacts_purpose_check check (purpose in ('hiring', 'general')),
    -- A person's name is kept only for a hiring contact the company lists.
    add constraint company_contacts_name_only_for_hiring check (contact_name is null or purpose = 'hiring'),
    add constraint company_contacts_unique unique (company_id, contact_type, value);

-- ---------------------------------------------------------- discovery_runs
create table if not exists public.discovery_runs (
    id uuid primary key default gen_random_uuid(),
    -- null: started by the system (scheduled run or admin script)
    user_id uuid references auth.users (id) on delete cascade,
    city text not null default 'Pune',
    areas text[] not null default '{}',
    industries text[] not null default '{}',
    sizes text[] not null default '{}',
    status text not null default 'queued'
        check (status in ('queued', 'running', 'completed', 'failed')),
    attempts integer not null default 0,
    started_at timestamptz,
    finished_at timestamptz,
    error_code text,
    searches_used integer not null default 0,
    sites_checked integer not null default 0,
    companies_found integer not null default 0,
    companies_new integer not null default 0,
    llm_tokens integer not null default 0,
    llm_cost_usd numeric(12, 6) not null default 0,
    created_at timestamptz not null default now(),
    constraint discovery_runs_city_check check (city in ('Pune')),
    constraint discovery_runs_lists_check check (
        cardinality(areas) <= 10 and cardinality(industries) <= 10 and cardinality(sizes) <= 5
    )
);

create index if not exists idx_discovery_runs_user on public.discovery_runs (user_id, created_at desc);
create index if not exists idx_discovery_runs_status on public.discovery_runs (status, created_at);

alter table public.discovery_runs enable row level security;
create policy "discovery_runs_select_own" on public.discovery_runs
    for select to authenticated using (user_id = auth.uid());
-- No insert/update/delete policies: runs are created by the backend, which
-- enforces the per-user daily limit.

-- ------------------------------------------------------- discovery_queries
-- Which searches were already run, so a new run tries new ones.
create table if not exists public.discovery_queries (
    query text primary key,
    last_run_at timestamptz not null default now(),
    results integer not null default 0,
    new_sites integer not null default 0
);
alter table public.discovery_queries enable row level security;
-- backend-only: no policies

-- ------------------------------------------------------------ service_usage
-- Daily counters for paid services (web searches, LLM tokens, LLM cost).
create table if not exists public.service_usage (
    day date not null,
    kind text not null,
    amount numeric(14, 6) not null default 0,
    primary key (day, kind)
);
alter table public.service_usage enable row level security;
-- backend-only: no policies

-- Atomically adds p_amount to today's counter if it stays within p_limit.
-- Returns false (and adds nothing) if the limit would be exceeded.
create or replace function public.usage_consume(p_kind text, p_amount numeric, p_limit numeric)
returns boolean
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_rows integer;
begin
    if p_amount < 0 then
        raise exception 'amount must not be negative';
    end if;
    insert into public.service_usage (day, kind, amount)
    values (current_date, p_kind, 0)
    on conflict (day, kind) do nothing;

    update public.service_usage
       set amount = amount + p_amount
     where day = current_date and kind = p_kind
       and amount + p_amount <= p_limit;
    get diagnostics v_rows = row_count;
    return v_rows = 1;
end;
$$;

-- Records usage that already happened (e.g. the real token count after an
-- LLM call), even if it passes the limit; later calls are then refused.
create or replace function public.usage_record(p_kind text, p_amount numeric)
returns void
language plpgsql
security definer
set search_path = ''
as $$
begin
    insert into public.service_usage (day, kind, amount)
    values (current_date, p_kind, greatest(p_amount, 0))
    on conflict (day, kind) do update set amount = public.service_usage.amount + greatest(excluded.amount, 0);
end;
$$;

-- Claims the next queued discovery run (or one stuck in "running" after a
-- restart). Runs that keep failing are marked failed.
create or replace function public.claim_discovery_run(p_stale_seconds integer, p_max_attempts integer)
returns setof public.discovery_runs
language plpgsql
security definer
set search_path = ''
as $$
begin
    update public.discovery_runs
       set status = 'failed', error_code = 'too_many_attempts', finished_at = now()
     where status = 'running'
       and started_at < now() - make_interval(secs => p_stale_seconds)
       and attempts >= p_max_attempts;

    return query
    update public.discovery_runs r
       set status = 'running', attempts = r.attempts + 1, started_at = now(), error_code = null
     where r.id = (
        select c.id from public.discovery_runs c
         where c.status = 'queued'
            or (c.status = 'running' and c.started_at < now() - make_interval(secs => p_stale_seconds))
         order by c.created_at
         for update skip locked
         limit 1
     )
    returning r.*;
end;
$$;

-- Claims companies whose weekly recheck is due.
create or replace function public.claim_company_rechecks(p_limit integer, p_stale_seconds integer)
returns setof public.companies
language plpgsql
security definer
set search_path = ''
as $$
begin
    return query
    update public.companies co
       set checking_started_at = now()
     where co.id in (
        select c.id from public.companies c
         where c.status in ('verified', 'failed')
           and c.next_check_at is not null and c.next_check_at <= now()
           and (c.checking_started_at is null
                or c.checking_started_at < now() - make_interval(secs => p_stale_seconds))
         order by c.next_check_at
         for update skip locked
         limit p_limit
     )
    returning co.*;
end;
$$;

revoke all on function public.usage_consume(text, numeric, numeric) from public, anon, authenticated;
revoke all on function public.usage_record(text, numeric) from public, anon, authenticated;
revoke all on function public.claim_discovery_run(integer, integer) from public, anon, authenticated;
revoke all on function public.claim_company_rechecks(integer, integer) from public, anon, authenticated;
grant execute on function public.usage_consume(text, numeric, numeric) to service_role;
grant execute on function public.usage_record(text, numeric) to service_role;
grant execute on function public.claim_discovery_run(integer, integer) to service_role;
grant execute on function public.claim_company_rechecks(integer, integer) to service_role;
