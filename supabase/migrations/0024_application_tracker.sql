-- The application tracker.
--
-- An application keeps a copy of the job as it was when it was added, so the
-- record still reads properly after the posting closes or changes. Every
-- status change is written to application_events, which the user cannot edit:
-- it is their own history, and it goes when their data goes.
alter table public.applications
    add column if not exists job_snapshot jsonb not null default '{}'::jsonb,
    add column if not exists company_id uuid references public.companies (id) on delete set null,
    add column if not exists company_name text,
    add column if not exists job_title text,
    add column if not exists job_url text,
    add column if not exists source text not null default 'job',
    add column if not exists resume_document_id uuid,
    add column if not exists cover_letter_document_id uuid,
    add column if not exists applied_on date,
    add column if not exists deadline_on date,
    add column if not exists interview_at timestamptz,
    add column if not exists follow_up_on date,
    add column if not exists archived boolean not null default false;

alter table public.applications
    alter column job_id drop not null,
    alter column status set default 'saved';

alter table public.applications
    drop constraint if exists applications_status_check,
    drop constraint if exists applications_source_check,
    drop constraint if exists applications_snapshot_object,
    drop constraint if exists applications_manual_needs_title,
    drop constraint if exists applications_resume_document_fk,
    drop constraint if exists applications_cover_letter_document_fk;

alter table public.applications
    add constraint applications_status_check check (status in (
        'saved', 'preparing', 'ready_to_apply', 'applied', 'assessment', 'interview',
        'offer', 'selected', 'rejected', 'withdrawn')),
    add constraint applications_source_check check (source in ('job', 'company', 'manual')),
    add constraint applications_snapshot_object check (jsonb_typeof(job_snapshot) = 'object'),
    -- An application without a job must still say what it is for.
    add constraint applications_manual_needs_title
        check (job_id is not null or coalesce(job_title, '') <> ''),
    -- The exact document versions used, and only this user's own. Only the
    -- document column is cleared when a document is deleted: without naming it,
    -- Postgres would null every column of the key, user_id included, and the
    -- delete would fail against the not-null column.
    add constraint applications_resume_document_fk
        foreign key (resume_document_id, user_id)
        references public.generated_documents (id, user_id)
        on delete set null (resume_document_id),
    add constraint applications_cover_letter_document_fk
        foreign key (cover_letter_document_id, user_id)
        references public.generated_documents (id, user_id)
        on delete set null (cover_letter_document_id);

-- One application per job per user; a manual row has no job to clash on.
drop index if exists applications_user_job_unique;
create unique index if not exists applications_user_job_unique
    on public.applications (user_id, job_id) where job_id is not null;

create index if not exists idx_applications_status on public.applications (user_id, status);
create index if not exists idx_applications_follow_up on public.applications (user_id, follow_up_on)
    where follow_up_on is not null;
create index if not exists idx_applications_interview on public.applications (user_id, interview_at)
    where interview_at is not null;

-- ------------------------------------------------------------- the history
alter table public.application_events
    add column if not exists from_status text,
    add column if not exists to_status text,
    add column if not exists happened_at timestamptz not null default now();

alter table public.application_events
    drop constraint if exists application_events_type_check;
alter table public.application_events
    add constraint application_events_type_check check (event_type in (
        'created', 'status_changed', 'note_added', 'document_linked', 'reminder_set'));

create index if not exists idx_application_events_time
    on public.application_events (user_id, happened_at desc);

-- History is written by the backend and never changed afterwards. Dropping the
-- user's own update and delete policies leaves reading (and the cascade when
-- the account or the application goes) but no way to rewrite the past.
drop policy if exists "application_events_update_own" on public.application_events;
drop policy if exists "application_events_delete_own" on public.application_events;

comment on table public.application_events is
    'Append-only history of an application. Users read it; only the backend writes it; it is removed with the application or the account.';

-- Every status change leaves a row, whoever makes the change.
create or replace function public.record_application_status_change()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
    if tg_op = 'INSERT' then
        insert into public.application_events (application_id, user_id, event_type, from_status,
                                               to_status, notes, happened_at)
        values (new.id, new.user_id, 'created', null, new.status, null, now());
    elsif new.status is distinct from old.status then
        insert into public.application_events (application_id, user_id, event_type, from_status,
                                               to_status, notes, happened_at)
        values (new.id, new.user_id, 'status_changed', old.status, new.status, null, now());
    end if;
    return null;
end;
$$;

drop trigger if exists applications_record_status on public.applications;
create trigger applications_record_status
    after insert or update of status on public.applications
    for each row execute function public.record_application_status_change();

revoke all on function public.record_application_status_change() from public, anon, authenticated;
