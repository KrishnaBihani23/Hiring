-- Core extensions used across the app.
create extension if not exists pgcrypto;  -- gen_random_uuid()
create extension if not exists vector;    -- pgvector, for future resume/job embeddings

-- Shared trigger to keep updated_at current on row updates.
create or replace function public.set_updated_at()
returns trigger
language plpgsql
as $$
begin
    new.updated_at = now();
    return new;
end;
$$;
