-- Only queue a rescore for someone who can actually be scored.
--
-- A change to the shared jobs used to queue every user who had saved any
-- preferences, including people with nothing on their profile yet. Those runs
-- can produce nothing - matching reads only items the user confirmed or
-- entered - so they were work the queue did not need to carry.
create or replace function public.queue_match_refresh_all_users()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
    insert into public.match_queue (user_id, reason, queued_at, claimed_at, attempts)
    select p.user_id, 'jobs_changed', now(), null, 0
      from public.job_preferences p
     where exists (
        select 1 from public.profile_items i
         where i.user_id = p.user_id
           and (i.review_status = 'confirmed' or i.source = 'user'))
    on conflict (user_id) do update
        set reason = excluded.reason, queued_at = now(), claimed_at = null, attempts = 0;
    return null;
end;
$$;
