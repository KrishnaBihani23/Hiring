-- Private storage bucket for resumes. Files are stored under a path
-- prefixed with the owning user's id: "{user_id}/{filename}". Policies
-- below require the first path segment to match auth.uid().
insert into storage.buckets (id, name, public)
values ('resumes', 'resumes', false)
on conflict (id) do nothing;

create policy "resumes_storage_select_own" on storage.objects
    for select to authenticated
    using (
        bucket_id = 'resumes'
        and (storage.foldername(name))[1] = auth.uid()::text
    );

create policy "resumes_storage_insert_own" on storage.objects
    for insert to authenticated
    with check (
        bucket_id = 'resumes'
        and (storage.foldername(name))[1] = auth.uid()::text
    );

create policy "resumes_storage_update_own" on storage.objects
    for update to authenticated
    using (
        bucket_id = 'resumes'
        and (storage.foldername(name))[1] = auth.uid()::text
    )
    with check (
        bucket_id = 'resumes'
        and (storage.foldername(name))[1] = auth.uid()::text
    );

create policy "resumes_storage_delete_own" on storage.objects
    for delete to authenticated
    using (
        bucket_id = 'resumes'
        and (storage.foldername(name))[1] = auth.uid()::text
    );
