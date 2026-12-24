-- Companies: shared reference data. Logged-in users can only read; only
-- the backend (service role, which bypasses RLS) writes.
create table if not exists public.companies (
    id uuid primary key default gen_random_uuid(),
    name text not null,
    domain text unique,
    city text,
    area text,
    industry text,
    size_range text,
    size_verified boolean not null default false,
    website text,
    careers_url text,
    ats_type text,
    ats_slug text,
    source_url text,
    last_verified_at timestamptz,
    created_at timestamptz not null default now()
);

create index if not exists idx_companies_name on public.companies (name);

alter table public.companies enable row level security;

create policy "companies_select_authenticated" on public.companies
    for select to authenticated using (true);

-- Intentionally no insert/update/delete policy for authenticated/anon:
-- only the service role (which bypasses RLS) may write.

-- Company contacts: shared reference data, same read/write split as companies.
create table if not exists public.company_contacts (
    id uuid primary key default gen_random_uuid(),
    company_id uuid not null references public.companies (id) on delete cascade,
    contact_type text not null,
    value text not null,
    contact_name text,
    source_url text not null,
    last_verified_at timestamptz,
    created_at timestamptz not null default now()
);

create index if not exists idx_company_contacts_company_id on public.company_contacts (company_id);

alter table public.company_contacts enable row level security;

create policy "company_contacts_select_authenticated" on public.company_contacts
    for select to authenticated using (true);
