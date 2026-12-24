create table if not exists public.applications (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users (id) on delete cascade,
    job_id uuid not null references public.jobs (id) on delete cascade,
    status text not null default 'applied',
    notes text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),

    unique (user_id, job_id)
);

create index if not exists idx_applications_user_id on public.applications (user_id);

create trigger applications_set_updated_at
    before update on public.applications
    for each row execute function public.set_updated_at();

alter table public.applications enable row level security;

create policy "applications_select_own" on public.applications
    for select using (auth.uid() = user_id);

create policy "applications_insert_own" on public.applications
    for insert with check (auth.uid() = user_id);

create policy "applications_update_own" on public.applications
    for update using (auth.uid() = user_id) with check (auth.uid() = user_id);

create policy "applications_delete_own" on public.applications
    for delete using (auth.uid() = user_id);


-- Application events: a timeline of status changes / notes per application.
create table if not exists public.application_events (
    id uuid primary key default gen_random_uuid(),
    application_id uuid not null references public.applications (id) on delete cascade,
    user_id uuid not null references auth.users (id) on delete cascade,
    event_type text not null,
    notes text,
    created_at timestamptz not null default now()
);

create index if not exists idx_application_events_application_id on public.application_events (application_id);
create index if not exists idx_application_events_user_id on public.application_events (user_id);

alter table public.application_events enable row level security;

create policy "application_events_select_own" on public.application_events
    for select using (auth.uid() = user_id);

create policy "application_events_insert_own" on public.application_events
    for insert with check (auth.uid() = user_id);
