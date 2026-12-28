-- The chat assistant.
--
-- Chats and their messages are private to one user by RLS. A message carries
-- the cards a tool produced, so what is shown on screen is built from database
-- records rather than from anything the model wrote.
--
-- An action that would change something, delete something or spend AI money is
-- not carried out when the model asks for it. It is written here as a pending
-- action with a plain description, and only runs when the user presses the
-- button. Reading data needs no confirmation.
create table if not exists public.chats (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users (id) on delete cascade,
    title text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create index if not exists idx_chats_user on public.chats (user_id, updated_at desc);

drop trigger if exists chats_set_updated_at on public.chats;
create trigger chats_set_updated_at
    before update on public.chats
    for each row execute function public.set_updated_at();

alter table public.chats enable row level security;

drop policy if exists "chats_select_own" on public.chats;
create policy "chats_select_own" on public.chats
    for select using (auth.uid() = user_id);
drop policy if exists "chats_insert_own" on public.chats;
create policy "chats_insert_own" on public.chats
    for insert with check (auth.uid() = user_id);
drop policy if exists "chats_update_own" on public.chats;
create policy "chats_update_own" on public.chats
    for update using (auth.uid() = user_id) with check (auth.uid() = user_id);
drop policy if exists "chats_delete_own" on public.chats;
create policy "chats_delete_own" on public.chats
    for delete using (auth.uid() = user_id);

-- A message belongs to one chat AND one user, which needs this pair unique.
-- Added only if it is not there: a foreign key depends on it, so dropping it
-- first would fail on a database where the tables already exist.
do $$
begin
    if not exists (select 1 from pg_constraint where conname = 'chats_id_user_id_key') then
        alter table public.chats add constraint chats_id_user_id_key unique (id, user_id);
    end if;
end
$$;

create table if not exists public.chat_messages (
    id uuid primary key default gen_random_uuid(),
    chat_id uuid not null references public.chats (id) on delete cascade,
    user_id uuid not null references auth.users (id) on delete cascade,
    role text not null,
    content text not null default '',
    -- What a tool returned: cards built from real rows, shown as cards.
    cards jsonb not null default '[]'::jsonb,
    tool_name text,
    tool_args jsonb,
    input_tokens integer not null default 0,
    output_tokens integer not null default 0,
    created_at timestamptz not null default now(),

    constraint chat_messages_role_check check (role in ('user', 'assistant', 'tool', 'system')),
    constraint chat_messages_cards_array check (jsonb_typeof(cards) = 'array'),
    foreign key (chat_id, user_id) references public.chats (id, user_id) on delete cascade
);

create index if not exists idx_chat_messages_chat on public.chat_messages (chat_id, created_at);

alter table public.chat_messages enable row level security;

drop policy if exists "chat_messages_select_own" on public.chat_messages;
create policy "chat_messages_select_own" on public.chat_messages
    for select using (auth.uid() = user_id);
drop policy if exists "chat_messages_insert_own" on public.chat_messages;
create policy "chat_messages_insert_own" on public.chat_messages
    for insert with check (auth.uid() = user_id);
drop policy if exists "chat_messages_delete_own" on public.chat_messages;
create policy "chat_messages_delete_own" on public.chat_messages
    for delete using (auth.uid() = user_id);

-- ------------------------------------------------------ pending actions
create table if not exists public.chat_actions (
    id uuid primary key default gen_random_uuid(),
    chat_id uuid not null references public.chats (id) on delete cascade,
    user_id uuid not null references auth.users (id) on delete cascade,
    tool_name text not null,
    arguments jsonb not null default '{}'::jsonb,
    summary text not null,
    status text not null default 'pending',
    result jsonb,
    created_at timestamptz not null default now(),
    decided_at timestamptz,

    constraint chat_actions_status_check check (status in ('pending', 'done', 'cancelled', 'failed')),
    constraint chat_actions_arguments_object check (jsonb_typeof(arguments) = 'object')
);

create index if not exists idx_chat_actions_pending
    on public.chat_actions (user_id, status) where status = 'pending';

alter table public.chat_actions enable row level security;

drop policy if exists "chat_actions_select_own" on public.chat_actions;
create policy "chat_actions_select_own" on public.chat_actions
    for select using (auth.uid() = user_id);

comment on table public.chat_actions is
    'An action the assistant proposed. It runs only when the user confirms it, and each one runs at most once.';
