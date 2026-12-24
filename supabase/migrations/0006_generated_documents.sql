create table if not exists public.generated_documents (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users (id) on delete cascade,
    document_type text not null,
    title text,
    file_path text,
    created_at timestamptz not null default now()
);

create index if not exists idx_generated_documents_user_id on public.generated_documents (user_id);

alter table public.generated_documents enable row level security;

create policy "generated_documents_select_own" on public.generated_documents
    for select using (auth.uid() = user_id);

create policy "generated_documents_insert_own" on public.generated_documents
    for insert with check (auth.uid() = user_id);

create policy "generated_documents_update_own" on public.generated_documents
    for update using (auth.uid() = user_id) with check (auth.uid() = user_id);

create policy "generated_documents_delete_own" on public.generated_documents
    for delete using (auth.uid() = user_id);
