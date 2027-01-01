-- A document is never padded with generic lines to cover a profile that has
-- no work experience, internship or project (or no achievement/certification)
-- yet - the gap is named to the person instead, plainly, as advice kept with
-- the document rather than hidden in a filler sentence.
alter table public.generated_documents
    add column if not exists advice jsonb not null default '[]'::jsonb;

alter table public.generated_documents
    drop constraint if exists generated_documents_advice_array;

alter table public.generated_documents
    add constraint generated_documents_advice_array
        check (jsonb_typeof(advice) = 'array');

comment on column public.generated_documents.advice is
    'Plain-language notes on what would make this document stronger (e.g. no project or experience on the profile yet). Never papered over with generic filler text.';
