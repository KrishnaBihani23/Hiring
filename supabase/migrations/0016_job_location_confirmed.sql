-- Whether the job posting itself stated a location.
--
-- A careers page often lists a role without repeating the city. The collector
-- may still place such a role in its company's confirmed Pune office, but that
-- placement comes from the company, not from the posting, so it must never be
-- presented as a confirmed job location. These rows stay in Pune results and
-- carry the label "Pune company, job location not mentioned"; they are counted
-- apart from jobs whose own posting named the city.
alter table public.jobs
    add column if not exists location_confirmed boolean not null default true;

comment on column public.jobs.location_confirmed is
    'true when the job posting named its own location; false when the city came from the company record only.';

-- Backfill: careers-page jobs whose posting listed no location at all.
update public.jobs
set location_confirmed = false
where source = 'schema_org'
  and coalesce(location, '') = ''
  and locations = '{}'::text[]
  and cities <> '{}'::text[];

create index if not exists jobs_location_unconfirmed_idx
    on public.jobs (status)
    where location_confirmed = false;
