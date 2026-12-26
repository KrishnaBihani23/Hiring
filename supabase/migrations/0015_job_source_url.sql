-- Where a job was read from. For a careers page without structured data this
-- is the page whose text the title was taken from, so every such job can be
-- checked against its source.
alter table public.jobs
    add column if not exists source_url text;

alter table public.jobs
    drop constraint if exists jobs_source_url_scheme;
alter table public.jobs
    add constraint jobs_source_url_scheme
    check (source_url is null or source_url ~* '^https?://');

comment on column public.jobs.source_url is
    'The page this job was read from (careers pages read as text always have one).';
