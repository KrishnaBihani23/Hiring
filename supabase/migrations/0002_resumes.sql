-- Resumes: metadata row per uploaded file. The file itself lives in the
-- private "resumes" storage bucket, see 0007_storage_resumes.sql.
create table if not exists public.resumes (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users (id) on delete cascade,
    file_path text not null,
    file_name text not null,
    content_type text,
    is_primary boolean not null default false,
    created_at timestamptz not null default now()
);

create index if not exists idx_resumes_user_id on public.resumes (user_id);

alter table public.resumes enable row level security;

create policy "resumes_select_own" on public.resumes
    for select using (auth.uid() = user_id);

create policy "resumes_insert_own" on public.resumes
    for insert with check (auth.uid() = user_id);

create policy "resumes_update_own" on public.resumes
    for update using (auth.uid() = user_id) with check (auth.uid() = user_id);

create policy "resumes_delete_own" on public.resumes
    for delete using (auth.uid() = user_id);
