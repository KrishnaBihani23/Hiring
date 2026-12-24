-- job_matches and applications reference jobs(id) via a foreign key, but a
-- foreign key only checks that the row exists - it does not apply the
-- jobs table's RLS policy. Without this fix, a user who merely knows (or
-- guesses) another user's private, user-pasted job id could still insert
-- a job_matches/applications row pointing at it, even though that job is
-- supposed to be visible only to its owner.
--
-- Replace the insert/update policies so the referenced job must be one
-- this user can actually see (shared, or owned by them). The EXISTS
-- subquery runs as the current role, so it is itself subject to the jobs
-- table's own "jobs_select_shared_or_own" policy.

drop policy if exists "job_matches_insert_own" on public.job_matches;
drop policy if exists "job_matches_update_own" on public.job_matches;

create policy "job_matches_insert_own" on public.job_matches
    for insert with check (
        auth.uid() = user_id
        and exists (
            select 1 from public.jobs j
            where j.id = job_id
              and (j.owner_user_id is null or j.owner_user_id = auth.uid())
        )
    );

create policy "job_matches_update_own" on public.job_matches
    for update using (auth.uid() = user_id) with check (
        auth.uid() = user_id
        and exists (
            select 1 from public.jobs j
            where j.id = job_id
              and (j.owner_user_id is null or j.owner_user_id = auth.uid())
        )
    );

drop policy if exists "applications_insert_own" on public.applications;
drop policy if exists "applications_update_own" on public.applications;

create policy "applications_insert_own" on public.applications
    for insert with check (
        auth.uid() = user_id
        and exists (
            select 1 from public.jobs j
            where j.id = job_id
              and (j.owner_user_id is null or j.owner_user_id = auth.uid())
        )
    );

create policy "applications_update_own" on public.applications
    for update using (auth.uid() = user_id) with check (
        auth.uid() = user_id
        and exists (
            select 1 from public.jobs j
            where j.id = job_id
              and (j.owner_user_id is null or j.owner_user_id = auth.uid())
        )
    );
