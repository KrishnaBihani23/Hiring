-- What kind of work a posting is for.
--
-- The family is read from the title: by code where the title is clear, and by
-- the model in batches of titles only for the rest. `role_families` caches the
-- answer per title wording, so a title is classified once for everybody and a
-- rerun costs nothing.
create table if not exists public.role_families (
    title_key text primary key,
    family text not null,
    source text not null,
    created_at timestamptz not null default now(),

    constraint role_families_family_check check (family in (
        'ai_ml', 'data', 'backend', 'frontend', 'full_stack', 'mobile', 'qa', 'devops',
        'support', 'design', 'product', 'sales', 'marketing', 'hr', 'finance',
        'operations', 'other', 'unknown')),
    constraint role_families_source_check check (source in ('code', 'llm'))
);

alter table public.role_families enable row level security;
drop policy if exists "role_families_read" on public.role_families;
create policy "role_families_read" on public.role_families
    for select to authenticated using (true);

-- Kept on the job as well, so listing and filtering need no join.
alter table public.jobs
    add column if not exists role_family text;

alter table public.jobs
    drop constraint if exists jobs_role_family_check;
alter table public.jobs
    add constraint jobs_role_family_check check (role_family is null or role_family in (
        'ai_ml', 'data', 'backend', 'frontend', 'full_stack', 'mobile', 'qa', 'devops',
        'support', 'design', 'product', 'sales', 'marketing', 'hr', 'finance',
        'operations', 'other', 'unknown'));

create index if not exists jobs_role_family_idx on public.jobs (role_family) where status = 'open';

-- How the posting's family sat against the families the user asked for.
alter table public.job_matches
    add column if not exists role_family text,
    add column if not exists role_fit text;

alter table public.job_matches
    drop constraint if exists job_matches_role_fit_check;
alter table public.job_matches
    add constraint job_matches_role_fit_check check (role_fit is null or role_fit in (
        'exact', 'related', 'unrelated', 'unknown'));

comment on column public.job_matches.role_fit is
    'exact / related: may be recommended (related below exact). unrelated: never recommended, only found through search.';
