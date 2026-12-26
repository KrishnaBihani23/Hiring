-- Never queue a rescore for a user who is being deleted.
--
-- Deleting a user cascades to their profile_items and job_preferences, and the
-- triggers on those tables queued a rescore for the very user whose row had
-- just gone. The insert then broke the foreign key and the whole delete failed
-- (GoTrue returned 500 and the account could not be removed).
--
-- The guard belongs here, in the one function every trigger goes through.
create or replace function public.queue_match_refresh(p_user_id uuid, p_reason text)
returns void
language sql
security definer
set search_path = ''
as $$
    insert into public.match_queue (user_id, reason, queued_at, claimed_at, attempts)
    select p_user_id, p_reason, now(), null, 0
     where p_user_id is not null
       and exists (select 1 from auth.users u where u.id = p_user_id)
    on conflict (user_id) do update
        set reason = excluded.reason, queued_at = now(), claimed_at = null, attempts = 0;
$$;

revoke all on function public.queue_match_refresh(uuid, text) from public, anon, authenticated;
