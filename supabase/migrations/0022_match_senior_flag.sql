-- Whether this posting is a senior role for someone who asked for fresher
-- work. Stored so recommendations can leave it out without re-deriving it.
alter table public.job_matches
    add column if not exists senior_for_fresher boolean not null default false;

create index if not exists idx_job_matches_recommendable
    on public.job_matches (user_id, not_interested, senior_for_fresher, score desc);
