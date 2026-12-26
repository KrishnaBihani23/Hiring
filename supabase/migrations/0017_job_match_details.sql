-- Why a job matched, kept beside the score.
--
-- A score on its own cannot be checked. These columns hold the parts the
-- score was built from, what the posting did not say, and how sure the match
-- is. `location_match` is kept apart from the score so a job whose posting
-- named no location can never be read as a confirmed location match.
alter table public.job_matches
    add column if not exists confidence text not null default 'low',
    add column if not exists location_match text not null default 'unknown',
    add column if not exists reasons jsonb not null default '[]'::jsonb,
    add column if not exists missing_information text[] not null default '{}',
    add column if not exists computed_at timestamptz not null default now();

alter table public.job_matches
    drop constraint if exists job_matches_confidence_check,
    drop constraint if exists job_matches_location_match_check,
    drop constraint if exists job_matches_score_range,
    drop constraint if exists job_matches_reasons_is_array;

alter table public.job_matches
    add constraint job_matches_confidence_check
        check (confidence in ('high', 'medium', 'low')),
    add constraint job_matches_location_match_check
        check (location_match in ('confirmed', 'company_only', 'none', 'unknown')),
    add constraint job_matches_score_range
        check (score is null or (score >= 0 and score <= 100)),
    add constraint job_matches_reasons_is_array
        check (jsonb_typeof(reasons) = 'array');

comment on column public.job_matches.location_match is
    'confirmed: the posting named a location the user wants. company_only: the city came from the company record, so the match is partial. none: elsewhere. unknown: not enough said.';

create index if not exists idx_job_matches_user_score
    on public.job_matches (user_id, score desc);
