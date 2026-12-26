-- What kind of organisation a company is, so the Companies page can hide
-- training institutes by default and mark staffing agencies.
--
-- 'unknown' is the honest default: a type is only set when the company's own
-- website says so (see app/discovery/site_reader.py).
alter table public.companies
    add column if not exists company_type text not null default 'unknown',
    add column if not exists company_type_evidence text,
    add column if not exists company_type_source_url text;

alter table public.companies
    drop constraint if exists companies_company_type_check;
alter table public.companies
    add constraint companies_company_type_check
    check (company_type in ('employer', 'training_institute', 'staffing_agency', 'unknown'));

-- A type other than 'unknown' must say where it came from.
alter table public.companies
    drop constraint if exists companies_company_type_needs_source;
alter table public.companies
    add constraint companies_company_type_needs_source
    check (
        company_type = 'unknown'
        or company_type = 'employer'
        or (company_type_evidence is not null and company_type_source_url is not null)
    );

create index if not exists companies_company_type_idx on public.companies (company_type)
    where status = 'verified';

comment on column public.companies.company_type is
    'employer | training_institute | staffing_agency | unknown, from the company''s own website.';
