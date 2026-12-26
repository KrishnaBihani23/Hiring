-- Job matching: embeddings, extracted job requirements, and the queue that
-- keeps scores fresh.
--
-- Scoring itself happens in code (backend/app/matching/). Nothing here stores
-- a person's name, gender, age, photo, religion, caste, marital status or the
-- standing of their college: none of those may ever reach a score.

-- ----------------------------------------------- the embedding model in use
-- Which model produced a vector, so a model change can be told apart from a
-- content change and old vectors are never compared with new ones.
create table if not exists public.embedding_models (
    id uuid primary key default gen_random_uuid(),
    name text not null,
    version text not null,
    dimensions integer not null,
    licence text not null,
    created_at timestamptz not null default now(),

    unique (name, version),
    constraint embedding_models_dimensions_check check (dimensions between 1 and 4096)
);

alter table public.embedding_models enable row level security;
create policy "embedding_models_read" on public.embedding_models
    for select to authenticated using (true);

-- --------------------------------------------------------- job embeddings
-- Shared, like the jobs themselves. content_hash is the hash of the exact
-- text embedded, so a job is re-embedded only when that text changes.
create table if not exists public.job_embeddings (
    job_id uuid primary key references public.jobs (id) on delete cascade,
    model_id uuid not null references public.embedding_models (id) on delete restrict,
    content_hash text not null,
    embedding vector(384) not null,
    updated_at timestamptz not null default now()
);

create index if not exists job_embeddings_vector_idx
    on public.job_embeddings using hnsw (embedding vector_cosine_ops);

alter table public.job_embeddings enable row level security;
create policy "job_embeddings_read" on public.job_embeddings
    for select to authenticated using (true);

-- ----------------------------------------------------- profile embeddings
-- One vector per user, built only from items they confirmed or entered.
create table if not exists public.profile_embeddings (
    user_id uuid primary key references auth.users (id) on delete cascade,
    model_id uuid not null references public.embedding_models (id) on delete restrict,
    content_hash text not null,
    embedding vector(384) not null,
    updated_at timestamptz not null default now()
);

alter table public.profile_embeddings enable row level security;
create policy "profile_embeddings_select_own" on public.profile_embeddings
    for select using (auth.uid() = user_id);

-- ----------------------------------------------------- job requirements
-- What a posting asks for, read from its own text and cached by the hash of
-- that text, so the same description is never sent to a model twice. Every
-- entry carries the source text it came from.
create table if not exists public.job_requirements (
    description_hash text primary key,
    required_skills jsonb not null default '[]'::jsonb,
    preferred_skills jsonb not null default '[]'::jsonb,
    min_years numeric,
    max_years numeric,
    experience_source_text text,
    education jsonb not null default '[]'::jsonb,
    extracted_by text not null,
    llm_model text,
    input_tokens integer not null default 0,
    output_tokens integer not null default 0,
    created_at timestamptz not null default now(),

    constraint job_requirements_extracted_by_check check (extracted_by in ('code', 'llm')),
    constraint job_requirements_arrays check (
        jsonb_typeof(required_skills) = 'array' and jsonb_typeof(preferred_skills) = 'array'
        and jsonb_typeof(education) = 'array'),
    constraint job_requirements_years check (
        (min_years is null or min_years >= 0) and (max_years is null or max_years >= 0)
        and (min_years is null or max_years is null or min_years <= max_years))
);

alter table public.job_requirements enable row level security;
create policy "job_requirements_read" on public.job_requirements
    for select to authenticated using (true);

-- --------------------------------------------------------- match details
alter table public.job_matches
    add column if not exists matching_skills jsonb not null default '[]'::jsonb,
    add column if not exists missing_skills jsonb not null default '[]'::jsonb,
    add column if not exists related_skills jsonb not null default '[]'::jsonb,
    add column if not exists experience_fit text,
    add column if not exists location_fit text,
    add column if not exists semantic_similarity numeric,
    add column if not exists summary text,
    add column if not exists weights jsonb not null default '{}'::jsonb,
    add column if not exists not_interested boolean not null default false,
    add column if not exists embedding_model text;

alter table public.job_matches
    drop constraint if exists job_matches_similarity_range,
    drop constraint if exists job_matches_skill_arrays;

alter table public.job_matches
    add constraint job_matches_similarity_range
        check (semantic_similarity is null or (semantic_similarity >= -1 and semantic_similarity <= 1)),
    add constraint job_matches_skill_arrays
        check (jsonb_typeof(matching_skills) = 'array' and jsonb_typeof(missing_skills) = 'array'
               and jsonb_typeof(related_skills) = 'array');

comment on column public.job_matches.score is
    'How well the posting lines up with the profile, 0-100. NOT a chance of being selected.';

create index if not exists idx_job_matches_user_interest
    on public.job_matches (user_id, not_interested, score desc);

-- ------------------------------------------------------------- the queue
-- Whose scores need recomputing. Filled by triggers when a profile, the
-- preferences or the jobs change; drained by the background worker.
create table if not exists public.match_queue (
    user_id uuid primary key references auth.users (id) on delete cascade,
    reason text not null,
    queued_at timestamptz not null default now(),
    claimed_at timestamptz,
    attempts integer not null default 0,
    last_error text
);

alter table public.match_queue enable row level security;  -- service role only

create or replace function public.queue_match_refresh(p_user_id uuid, p_reason text)
returns void
language sql
security definer
set search_path = ''
as $$
    insert into public.match_queue (user_id, reason, queued_at, claimed_at, attempts)
    values (p_user_id, p_reason, now(), null, 0)
    on conflict (user_id) do update
        set reason = excluded.reason, queued_at = now(), claimed_at = null, attempts = 0;
$$;

create or replace function public.queue_match_refresh_for_row()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
    perform public.queue_match_refresh(coalesce(new.user_id, old.user_id), tg_argv[0]);
    return null;
end;
$$;

drop trigger if exists profile_items_queue_match on public.profile_items;
create trigger profile_items_queue_match
    after insert or update or delete on public.profile_items
    for each row execute function public.queue_match_refresh_for_row('profile_changed');

drop trigger if exists job_preferences_queue_match on public.job_preferences;
create trigger job_preferences_queue_match
    after insert or update or delete on public.job_preferences
    for each row execute function public.queue_match_refresh_for_row('preferences_changed');

-- When the shared jobs change, every user with preferences needs rescoring.
-- Done once per statement, not once per row, so a refresh of 600 jobs queues
-- each user a single time.
create or replace function public.queue_match_refresh_all_users()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
    insert into public.match_queue (user_id, reason, queued_at, claimed_at, attempts)
    select p.user_id, 'jobs_changed', now(), null, 0 from public.job_preferences p
    on conflict (user_id) do update
        set reason = excluded.reason, queued_at = now(), claimed_at = null, attempts = 0;
    return null;
end;
$$;

drop trigger if exists jobs_queue_match on public.jobs;
create trigger jobs_queue_match
    after insert or delete or update of status, title, description, cities, location_confirmed,
          experience_level, employment_type on public.jobs
    for each statement execute function public.queue_match_refresh_all_users();

-- Claims queued users for the worker. A claim left behind by a restart is
-- claimed again after p_stale_seconds; past p_max_attempts the row is dropped
-- so one broken profile cannot block the queue for ever.
create or replace function public.claim_match_refresh(p_limit integer, p_stale_seconds integer,
                                                      p_max_attempts integer)
returns setof public.match_queue
language plpgsql
security definer
set search_path = ''
as $$
begin
    delete from public.match_queue where attempts >= p_max_attempts;
    return query
    update public.match_queue q
       set claimed_at = now(), attempts = q.attempts + 1
     where q.user_id in (
        select user_id from public.match_queue
         where claimed_at is null
            or claimed_at < now() - make_interval(secs => p_stale_seconds)
         order by queued_at
         limit p_limit
         for update skip locked)
    returning q.*;
end;
$$;

revoke all on function public.queue_match_refresh(uuid, text) from public, anon, authenticated;
revoke all on function public.queue_match_refresh_for_row() from public, anon, authenticated;
revoke all on function public.queue_match_refresh_all_users() from public, anon, authenticated;
revoke all on function public.claim_match_refresh(integer, integer, integer) from public, anon, authenticated;
grant execute on function public.claim_match_refresh(integer, integer, integer) to service_role;
