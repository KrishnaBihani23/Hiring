-- Tailored resumes, cover letters and application answers.
--
-- A document is built from profile items the user confirmed or entered. Every
-- line records which item it came from, so a claim can always be traced back
-- to something the person really wrote. Nothing is downloadable until they
-- have approved it, and the original resume is never touched.
alter table public.generated_documents
    add column if not exists job_id uuid references public.jobs (id) on delete set null,
    add column if not exists company_name text,
    add column if not exists job_title text,
    add column if not exists status text not null default 'draft',
    add column if not exists blocks jsonb not null default '[]'::jsonb,
    add column if not exists questions jsonb not null default '[]'::jsonb,
    add column if not exists missing_skills jsonb not null default '[]'::jsonb,
    add column if not exists rejected_lines jsonb not null default '[]'::jsonb,
    add column if not exists needs_user_input jsonb not null default '[]'::jsonb,
    add column if not exists hr_email text,
    add column if not exists email_draft jsonb,
    add column if not exists source_resume_id uuid,
    add column if not exists llm_model text,
    add column if not exists input_tokens integer not null default 0,
    add column if not exists output_tokens integer not null default 0,
    add column if not exists cost_usd numeric not null default 0,
    add column if not exists approved_at timestamptz,
    add column if not exists docx_path text,
    add column if not exists pdf_path text,
    add column if not exists updated_at timestamptz not null default now();

alter table public.generated_documents
    drop constraint if exists generated_documents_type_check,
    drop constraint if exists generated_documents_status_check,
    drop constraint if exists generated_documents_blocks_array,
    drop constraint if exists generated_documents_file_owner,
    drop constraint if exists generated_documents_source_resume_fk;

alter table public.generated_documents
    add constraint generated_documents_type_check
        check (document_type in ('resume', 'cover_letter', 'answers')),
    add constraint generated_documents_status_check
        check (status in ('draft', 'approved')),
    add constraint generated_documents_blocks_array
        check (jsonb_typeof(blocks) = 'array' and jsonb_typeof(questions) = 'array'
               and jsonb_typeof(missing_skills) = 'array'
               and jsonb_typeof(rejected_lines) = 'array'
               and jsonb_typeof(needs_user_input) = 'array'),
    -- Files live under the user's own folder, like resumes do.
    add constraint generated_documents_file_owner check (
        (docx_path is null or split_part(docx_path, '/', 1) = user_id::text)
        and (pdf_path is null or split_part(pdf_path, '/', 1) = user_id::text)),
    -- A tailored resume points at the resume it was built from, and only at
    -- one of this user's own.
    add constraint generated_documents_source_resume_fk
        foreign key (source_resume_id, user_id) references public.resumes (id, user_id)
        on delete set null;

create index if not exists idx_generated_documents_job on public.generated_documents (user_id, job_id);

drop trigger if exists generated_documents_set_updated_at on public.generated_documents;
create trigger generated_documents_set_updated_at
    before update on public.generated_documents
    for each row execute function public.set_updated_at();

comment on column public.generated_documents.blocks is
    'Each line of the document with the profile item it came from and whether the wording is original, reworded or user-entered.';

-- ------------------------------------------------- private storage bucket
insert into storage.buckets (id, name, public)
values ('documents', 'documents', false)
on conflict (id) do nothing;

drop policy if exists "documents_read_own" on storage.objects;
create policy "documents_read_own" on storage.objects
    for select to authenticated
    using (bucket_id = 'documents' and (storage.foldername(name))[1] = auth.uid()::text);

drop policy if exists "documents_insert_own" on storage.objects;
create policy "documents_insert_own" on storage.objects
    for insert to authenticated
    with check (bucket_id = 'documents' and (storage.foldername(name))[1] = auth.uid()::text);

drop policy if exists "documents_update_own" on storage.objects;
create policy "documents_update_own" on storage.objects
    for update to authenticated
    using (bucket_id = 'documents' and (storage.foldername(name))[1] = auth.uid()::text);

drop policy if exists "documents_delete_own" on storage.objects;
create policy "documents_delete_own" on storage.objects
    for delete to authenticated
    using (bucket_id = 'documents' and (storage.foldername(name))[1] = auth.uid()::text);
