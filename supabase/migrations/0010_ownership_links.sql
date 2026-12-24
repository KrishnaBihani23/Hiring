-- Every link between user-owned rows must stay inside one user.
--
-- A plain foreign key does not apply the parent table's RLS, so before this
-- migration user A could, for example, insert an application_events row with
-- user_id = A pointing at user B's application. The fix is a COMPOSITE
-- foreign key (child.x_id, child.user_id) -> parent(id, user_id): Postgres
-- then guarantees the parent row has the same owner as the child. FK checks
-- run for every role, including the backend's service role, so this also
-- protects against a backend bug, not only against direct API calls.
--
-- Job references are different (a job may be shared, owner_user_id null, or
-- private to one user), so they are checked by a trigger below, which also
-- runs for every role.

-- Parents need a unique key on (id, user_id) to be referenced that way.
alter table public.applications
    add constraint applications_id_user_id_key unique (id, user_id);
alter table public.generated_documents
    add constraint generated_documents_id_user_id_key unique (id, user_id);
alter table public.resumes
    add constraint resumes_id_user_id_key unique (id, user_id);

-- application_events -> applications: must be the same user.
alter table public.application_events
    drop constraint if exists application_events_application_id_fkey;
alter table public.application_events
    add constraint application_events_application_owner_fkey
        foreign key (application_id, user_id)
        references public.applications (id, user_id) on delete cascade;

-- generated_documents can point at the resume, job and application they
-- were made for (used by later features; nullable).
alter table public.generated_documents
    add column if not exists resume_id uuid,
    add column if not exists job_id uuid references public.jobs (id) on delete set null,
    add column if not exists application_id uuid;

alter table public.generated_documents
    add constraint generated_documents_resume_owner_fkey
        foreign key (resume_id, user_id)
        references public.resumes (id, user_id) on delete set null (resume_id),
    add constraint generated_documents_application_owner_fkey
        foreign key (application_id, user_id)
        references public.applications (id, user_id) on delete set null (application_id);

-- applications can point at the document sent with them (nullable).
alter table public.applications
    add column if not exists document_id uuid;
alter table public.applications
    add constraint applications_document_owner_fkey
        foreign key (document_id, user_id)
        references public.generated_documents (id, user_id) on delete set null (document_id);

-- A row that references a job may only reference a job its owner can see:
-- a shared job, or a job that same user pasted.
create or replace function public.enforce_visible_job()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
    if new.job_id is not null and not exists (
        select 1 from public.jobs j
        where j.id = new.job_id
          and (j.owner_user_id is null or j.owner_user_id = new.user_id)
    ) then
        raise exception 'job % is not visible to this user', new.job_id
            using errcode = '42501';
    end if;
    return new;
end;
$$;

revoke all on function public.enforce_visible_job() from public, anon, authenticated;

create trigger job_matches_visible_job
    before insert or update of job_id, user_id on public.job_matches
    for each row execute function public.enforce_visible_job();

create trigger applications_visible_job
    before insert or update of job_id, user_id on public.applications
    for each row execute function public.enforce_visible_job();

create trigger generated_documents_visible_job
    before insert or update of job_id, user_id on public.generated_documents
    for each row execute function public.enforce_visible_job();

-- A private job cannot later be handed to another user while other users'
-- rows point at it (owner changes are already blocked for users by RLS;
-- this also covers the service role).
create or replace function public.prevent_job_owner_change()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
    if new.owner_user_id is distinct from old.owner_user_id then
        raise exception 'owner_user_id of a job cannot be changed'
            using errcode = '42501';
    end if;
    return new;
end;
$$;

create trigger jobs_owner_immutable
    before update of owner_user_id on public.jobs
    for each row execute function public.prevent_job_owner_change();
