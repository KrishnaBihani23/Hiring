-- Resume processing, extracted profile items, job preferences, LLM usage.
--
-- Write model: rows in resumes, resume_texts, profile_items and llm_usage are
-- written ONLY by the backend (service role), which validates files, checks
-- ownership and verifies extracted text. Users can read their own rows
-- through RLS but cannot insert/update them directly, so nobody can, for
-- example, point a resume row at someone else's file or mark an invented
-- item as "verified".

-- ---------------------------------------------------------------- resumes
alter table public.resumes
    add column if not exists status text not null default 'uploaded',
    add column if not exists file_kind text,
    add column if not exists file_size integer,
    add column if not exists sha256 text,
    add column if not exists ai_consent_at timestamptz,
    add column if not exists attempts integer not null default 0,
    add column if not exists processing_started_at timestamptz,
    add column if not exists processed_at timestamptz,
    add column if not exists error_code text,
    add column if not exists notice text,
    add column if not exists stats jsonb not null default '{}'::jsonb,
    add column if not exists extracted_contact jsonb not null default '{}'::jsonb,
    add column if not exists updated_at timestamptz not null default now();

alter table public.resumes
    add constraint resumes_status_check
        check (status in ('uploaded', 'processing', 'needs_review', 'completed', 'failed')),
    add constraint resumes_file_kind_check
        check (file_kind is null or file_kind in ('pdf', 'docx')),
    add constraint resumes_file_size_check
        check (file_size is null or (file_size > 0 and file_size <= 5242880)),
    add constraint resumes_file_path_owner_check
        check (split_part(file_path, '/', 1) = user_id::text);

create index if not exists idx_resumes_status on public.resumes (status, created_at);

create trigger resumes_set_updated_at
    before update on public.resumes
    for each row execute function public.set_updated_at();

-- Users keep read access to their own resume rows; writes go through the API.
drop policy if exists "resumes_insert_own" on public.resumes;
drop policy if exists "resumes_update_own" on public.resumes;
drop policy if exists "resumes_delete_own" on public.resumes;

-- ----------------------------------------------------------- resume_texts
-- Extracted text with email addresses and phone numbers already removed.
-- Kept so item source quotes can be re-checked against the resume later.
create table if not exists public.resume_texts (
    resume_id uuid primary key,
    user_id uuid not null references auth.users (id) on delete cascade,
    redacted_text text not null,
    char_count integer not null,
    page_count integer,
    truncated boolean not null default false,
    created_at timestamptz not null default now(),

    foreign key (resume_id, user_id) references public.resumes (id, user_id) on delete cascade
);

create index if not exists idx_resume_texts_user_id on public.resume_texts (user_id);

alter table public.resume_texts enable row level security;

create policy "resume_texts_select_own" on public.resume_texts
    for select to authenticated using (auth.uid() = user_id);

-- ---------------------------------------------------------- profile_items
-- One row per education entry, job, internship, project, skill,
-- certification or achievement. Later features cite these ids so a
-- generated resume can only claim things that exist here.
create table if not exists public.profile_items (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users (id) on delete cascade,
    resume_id uuid,
    category text not null,
    data jsonb not null default '{}'::jsonb,
    source_text text,
    source text not null,
    verified_status text not null,
    review_status text not null default 'needs_review',
    change_type text,
    matches_item_id uuid,
    confirmed_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),

    unique (id, user_id),
    foreign key (resume_id, user_id) references public.resumes (id, user_id) on delete cascade,
    foreign key (matches_item_id, user_id)
        references public.profile_items (id, user_id) on delete set null (matches_item_id),

    constraint profile_items_category_check check (category in (
        'education', 'experience', 'internship', 'project', 'skill', 'certification', 'achievement'
    )),
    constraint profile_items_data_is_object check (jsonb_typeof(data) = 'object'),
    constraint profile_items_review_status_check
        check (review_status in ('needs_review', 'confirmed')),
    constraint profile_items_change_type_check
        check (change_type is null or change_type in ('new', 'same', 'changed')),
    -- user-entered items have no resume and no quote; resume items always
    -- carry the exact quote they came from.
    constraint profile_items_source_check check (
        (source = 'user' and resume_id is null and source_text is null
            and verified_status = 'user_entered')
        or (source = 'resume' and resume_id is not null and source_text is not null
            and length(source_text) > 0 and verified_status in ('verified', 'user_edited'))
    ),
    constraint profile_items_confirmed_at_check
        check ((review_status = 'confirmed') = (confirmed_at is not null))
);

create index if not exists idx_profile_items_user_id on public.profile_items (user_id, category);
create index if not exists idx_profile_items_resume_id on public.profile_items (resume_id);

create trigger profile_items_set_updated_at
    before update on public.profile_items
    for each row execute function public.set_updated_at();

alter table public.profile_items enable row level security;

create policy "profile_items_select_own" on public.profile_items
    for select to authenticated using (auth.uid() = user_id);

-- -------------------------------------------------------- job_preferences
create table if not exists public.job_preferences (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null unique references auth.users (id) on delete cascade,
    roles text[] not null default '{}',
    locations text[] not null default '{}',
    work_modes text[] not null default '{}',
    job_types text[] not null default '{}',
    experience_level text,
    expected_salary_min integer,
    expected_salary_max integer,
    salary_currency text not null default 'INR',
    salary_period text not null default 'yearly',
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),

    constraint job_preferences_work_modes_check
        check (work_modes <@ array['onsite', 'remote', 'hybrid']::text[]),
    constraint job_preferences_job_types_check
        check (job_types <@ array['full_time', 'internship', 'part_time', 'contract', 'apprenticeship']::text[]),
    constraint job_preferences_experience_level_check
        check (experience_level is null or experience_level in ('fresher', '0-1', '1-3', '3-5', '5+')),
    constraint job_preferences_salary_check check (
        (expected_salary_min is null or expected_salary_min >= 0)
        and (expected_salary_max is null or expected_salary_max >= 0)
        and (expected_salary_min is null or expected_salary_max is null
             or expected_salary_min <= expected_salary_max)
    ),
    constraint job_preferences_salary_period_check check (salary_period in ('yearly', 'monthly')),
    constraint job_preferences_array_sizes check (
        cardinality(roles) <= 20 and cardinality(locations) <= 20
    )
);

create trigger job_preferences_set_updated_at
    before update on public.job_preferences
    for each row execute function public.set_updated_at();

alter table public.job_preferences enable row level security;

create policy "job_preferences_select_own" on public.job_preferences
    for select to authenticated using (auth.uid() = user_id);
create policy "job_preferences_insert_own" on public.job_preferences
    for insert to authenticated with check (auth.uid() = user_id);
create policy "job_preferences_update_own" on public.job_preferences
    for update to authenticated using (auth.uid() = user_id) with check (auth.uid() = user_id);
create policy "job_preferences_delete_own" on public.job_preferences
    for delete to authenticated using (auth.uid() = user_id);

-- -------------------------------------------------------------- profiles
alter table public.profiles
    add column if not exists contact_email text,
    add column if not exists links text[] not null default '{}';

-- -------------------------------------------------------------- llm_usage
create table if not exists public.llm_usage (
    user_id uuid not null references auth.users (id) on delete cascade,
    usage_date date not null default current_date,
    request_count integer not null default 0,
    input_tokens integer not null default 0,
    output_tokens integer not null default 0,
    primary key (user_id, usage_date)
);

alter table public.llm_usage enable row level security;

create policy "llm_usage_select_own" on public.llm_usage
    for select to authenticated using (auth.uid() = user_id);

-- Atomically takes one unit of a user's daily LLM allowance.
-- Returns false when the limit is already used up.
create or replace function public.llm_consume(p_user_id uuid, p_daily_limit integer)
returns boolean
language plpgsql
security definer
set search_path = ''
as $$
declare
    consumed integer;
begin
    insert into public.llm_usage as u (user_id, usage_date, request_count)
    values (p_user_id, current_date, 1)
    on conflict (user_id, usage_date) do update
        set request_count = u.request_count + 1
        where u.request_count < p_daily_limit
    returning u.request_count into consumed;
    return consumed is not null and consumed <= p_daily_limit;
end;
$$;

create or replace function public.llm_record_tokens(p_user_id uuid, p_input integer, p_output integer)
returns void
language sql
security definer
set search_path = ''
as $$
    update public.llm_usage
       set input_tokens = input_tokens + greatest(p_input, 0),
           output_tokens = output_tokens + greatest(p_output, 0)
     where user_id = p_user_id and usage_date = current_date;
$$;

-- --------------------------------------------------------- job claiming
-- Claims the oldest resume waiting for processing. A resume stuck in
-- "processing" longer than p_stale_seconds (e.g. the server restarted
-- mid-way) is claimed again; after p_max_attempts it is marked failed.
create or replace function public.claim_resume_job(p_stale_seconds integer, p_max_attempts integer)
returns setof public.resumes
language plpgsql
security definer
set search_path = ''
as $$
begin
    update public.resumes
       set status = 'failed', error_code = 'too_many_attempts', processing_started_at = null
     where status = 'processing'
       and processing_started_at < now() - make_interval(secs => p_stale_seconds)
       and attempts >= p_max_attempts;

    return query
    update public.resumes r
       set status = 'processing',
           attempts = r.attempts + 1,
           processing_started_at = now(),
           error_code = null
     where r.id = (
        select c.id from public.resumes c
         where c.status = 'uploaded'
            or (c.status = 'processing'
                and c.processing_started_at < now() - make_interval(secs => p_stale_seconds))
         order by c.created_at
         for update skip locked
         limit 1
     )
    returning r.*;
end;
$$;

revoke all on function public.llm_consume(uuid, integer) from public, anon, authenticated;
revoke all on function public.llm_record_tokens(uuid, integer, integer) from public, anon, authenticated;
revoke all on function public.claim_resume_job(integer, integer) from public, anon, authenticated;
grant execute on function public.llm_consume(uuid, integer) to service_role;
grant execute on function public.llm_record_tokens(uuid, integer, integer) to service_role;
grant execute on function public.claim_resume_job(integer, integer) to service_role;

-- ---------------------------------------------------------------- storage
-- Originals are uploaded only by the backend (after file-type checks) and
-- are never modified. Users may still read files in their own folder.
drop policy if exists "resumes_storage_insert_own" on storage.objects;
drop policy if exists "resumes_storage_update_own" on storage.objects;
drop policy if exists "resumes_storage_delete_own" on storage.objects;

update storage.buckets
   set file_size_limit = 5242880,
       allowed_mime_types = array[
           'application/pdf',
           'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
       ]
 where id = 'resumes';
