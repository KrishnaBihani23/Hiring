create table if not exists public.job_matches (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users (id) on delete cascade,
    job_id uuid not null references public.jobs (id) on delete cascade,
    score numeric,
    created_at timestamptz not null default now(),

    unique (user_id, job_id)
);

create index if not exists idx_job_matches_user_id on public.job_matches (user_id);

alter table public.job_matches enable row level security;

create policy "job_matches_select_own" on public.job_matches
    for select using (auth.uid() = user_id);

create policy "job_matches_insert_own" on public.job_matches
    for insert with check (auth.uid() = user_id);

create policy "job_matches_update_own" on public.job_matches
    for update using (auth.uid() = user_id) with check (auth.uid() = user_id);

create policy "job_matches_delete_own" on public.job_matches
    for delete using (auth.uid() = user_id);
