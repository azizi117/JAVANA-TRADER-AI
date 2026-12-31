-- JAVANA AI TRADING SYSTEM · Supabase schema
-- Safe, additive migration. Signal generation and order execution remain PAPER ONLY.
create extension if not exists pgcrypto;

create table if not exists public.profiles (
  id uuid primary key references auth.users(id) on delete cascade,
  display_name text,
  avatar_url text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.users_settings (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  key text not null,
  value jsonb not null default '{}'::jsonb,
  updated_at timestamptz not null default now(),
  unique(user_id,key)
);

create table if not exists public.signals (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  symbol text not null,
  side text not null check (side in ('BUY','SELL')),
  entry numeric not null check (entry > 0),
  stop_loss numeric not null check (stop_loss > 0),
  tp1 numeric not null check (tp1 > 0),
  tp2 numeric,
  tp3 numeric,
  timeframe text not null,
  score integer not null check (score between 0 and 100),
  status text not null default 'PAPER_OPEN' check (status in ('PAPER_OPEN','PAPER_CLOSED','CANCELLED','EXPIRED')),
  reason jsonb not null default '{}'::jsonb,
  dedupe_key text not null,
  created_at timestamptz not null default now(),
  unique(user_id,dedupe_key)
);

create table if not exists public.signal_history (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  signal_id uuid references public.signals(id) on delete set null,
  symbol text not null,
  side text not null check (side in ('BUY','SELL')),
  entry numeric not null check (entry > 0),
  stop_loss numeric not null check (stop_loss > 0),
  tp1 numeric not null check (tp1 > 0),
  timeframe text not null,
  score integer not null check (score between 0 and 100),
  status text not null default 'CLOSED',
  result text check (result in ('WIN','LOSS','BREAKEVEN','OPEN')),
  pnl_pct numeric,
  created_at timestamptz not null default now(),
  resolved_at timestamptz
);

create table if not exists public.strategies (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  slug text not null,
  name text not null,
  enabled boolean not null default true,
  timeframe text not null default '5min',
  parameters jsonb not null default '{}'::jsonb,
  sort_order integer not null default 0,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique(user_id,slug)
);

create table if not exists public.market_status (
  id text primary key,
  provider text not null,
  status text not null check (status in ('LIVE','STALE','OFFLINE','DEGRADED')),
  last_candle_at timestamptz,
  checked_at timestamptz not null default now(),
  details jsonb not null default '{}'::jsonb
);

create table if not exists public.trading_statistics (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  period_start date not null,
  period_end date not null,
  closed_trades integer not null default 0,
  wins integer not null default 0,
  losses integer not null default 0,
  pnl_pct numeric not null default 0,
  metrics jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  unique(user_id,period_start,period_end)
);

create table if not exists public.notifications (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  title text not null,
  body text not null,
  kind text not null default 'info',
  read_at timestamptz,
  created_at timestamptz not null default now()
);

create table if not exists public.subscriptions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null unique references auth.users(id) on delete cascade,
  plan text not null default 'free',
  status text not null default 'inactive',
  current_period_end timestamptz,
  provider_reference text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.system_logs (
  id bigint generated always as identity primary key,
  user_id uuid references auth.users(id) on delete set null,
  level text not null check (level in ('debug','info','warning','error','critical')),
  event text not null,
  details jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

create index if not exists signals_user_created_idx on public.signals(user_id,created_at desc);
create index if not exists signal_history_user_created_idx on public.signal_history(user_id,created_at desc);
create index if not exists notifications_user_created_idx on public.notifications(user_id,created_at desc);
create index if not exists strategies_user_order_idx on public.strategies(user_id,sort_order);
create index if not exists signal_history_signal_id_idx on public.signal_history(signal_id);
create index if not exists system_logs_user_id_idx on public.system_logs(user_id);

alter table public.profiles enable row level security;
alter table public.users_settings enable row level security;
alter table public.signals enable row level security;
alter table public.signal_history enable row level security;
alter table public.strategies enable row level security;
alter table public.market_status enable row level security;
alter table public.trading_statistics enable row level security;
alter table public.notifications enable row level security;
alter table public.subscriptions enable row level security;
alter table public.system_logs enable row level security;

-- Drop only this migration's policies so the script can be safely re-run.
drop policy if exists "profiles_select_own" on public.profiles;
drop policy if exists "profiles_insert_own" on public.profiles;
drop policy if exists "profiles_update_own" on public.profiles;
create policy "profiles_select_own" on public.profiles for select to authenticated using ((select auth.uid()) = id);
drop policy if exists "profiles_admin_read" on public.profiles;
create policy "profiles_admin_read" on public.profiles for select to authenticated using (((select auth.jwt())->'app_metadata'->>'role')='admin');
create policy "profiles_insert_own" on public.profiles for insert to authenticated with check ((select auth.uid()) = id);
create policy "profiles_update_own" on public.profiles for update to authenticated using ((select auth.uid()) = id) with check ((select auth.uid()) = id);

drop policy if exists "settings_manage_own" on public.users_settings;
create policy "settings_manage_own" on public.users_settings for all to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);

drop policy if exists "signals_select_own" on public.signals;
drop policy if exists "signals_insert_own" on public.signals;
drop policy if exists "signals_update_own" on public.signals;
create policy "signals_select_own" on public.signals for select to authenticated using ((select auth.uid()) = user_id);
drop policy if exists "signals_admin_read" on public.signals;
create policy "signals_admin_read" on public.signals for select to authenticated using (((select auth.jwt())->'app_metadata'->>'role')='admin');
create policy "signals_insert_own" on public.signals for insert to authenticated with check ((select auth.uid()) = user_id);
create policy "signals_update_own" on public.signals for update to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);

drop policy if exists "signal_history_select_own" on public.signal_history;
drop policy if exists "signal_history_insert_own" on public.signal_history;
create policy "signal_history_select_own" on public.signal_history for select to authenticated using ((select auth.uid()) = user_id);
create policy "signal_history_insert_own" on public.signal_history for insert to authenticated with check ((select auth.uid()) = user_id);

drop policy if exists "strategies_manage_own" on public.strategies;
create policy "strategies_manage_own" on public.strategies for all to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);

drop policy if exists "market_status_read_authenticated" on public.market_status;
create policy "market_status_read_authenticated" on public.market_status for select to authenticated using (true);
drop policy if exists "market_status_admin_write" on public.market_status;
drop policy if exists "market_status_admin_insert" on public.market_status;
drop policy if exists "market_status_admin_update" on public.market_status;
drop policy if exists "market_status_admin_delete" on public.market_status;
create policy "market_status_admin_insert" on public.market_status for insert to authenticated with check (((select auth.jwt()) -> 'app_metadata' ->> 'role') = 'admin');
create policy "market_status_admin_update" on public.market_status for update to authenticated using (((select auth.jwt()) -> 'app_metadata' ->> 'role') = 'admin') with check (((select auth.jwt()) -> 'app_metadata' ->> 'role') = 'admin');
create policy "market_status_admin_delete" on public.market_status for delete to authenticated using (((select auth.jwt()) -> 'app_metadata' ->> 'role') = 'admin');

drop policy if exists "statistics_manage_own" on public.trading_statistics;
create policy "statistics_manage_own" on public.trading_statistics for all to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);

drop policy if exists "notifications_manage_own" on public.notifications;
create policy "notifications_manage_own" on public.notifications for all to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);

drop policy if exists "subscriptions_read_own" on public.subscriptions;
create policy "subscriptions_read_own" on public.subscriptions for select to authenticated using ((select auth.uid()) = user_id);
drop policy if exists "subscriptions_admin_read" on public.subscriptions;
create policy "subscriptions_admin_read" on public.subscriptions for select to authenticated using (((select auth.jwt())->'app_metadata'->>'role')='admin');

drop policy if exists "system_logs_admin_read" on public.system_logs;
create policy "system_logs_admin_read" on public.system_logs for select to authenticated using (((select auth.jwt()) -> 'app_metadata' ->> 'role') = 'admin');

grant select,insert,update on public.profiles to authenticated;
grant select,insert,update,delete on public.users_settings to authenticated;
grant select,insert,update on public.signals to authenticated;
grant select,insert on public.signal_history to authenticated;
grant select,insert,update,delete on public.strategies to authenticated;
grant select on public.market_status to authenticated;
grant select,insert,update,delete on public.trading_statistics to authenticated;
grant select,insert,update on public.notifications to authenticated;
grant select on public.subscriptions to authenticated;
grant select on public.system_logs to authenticated;
grant all on public.profiles,public.users_settings,public.signals,public.signal_history,public.strategies,public.market_status,public.trading_statistics,public.notifications,public.subscriptions,public.system_logs to service_role;

do $$
begin
  if not exists (select 1 from pg_publication_tables where pubname='supabase_realtime' and schemaname='public' and tablename='signals') then
    alter publication supabase_realtime add table public.signals;
  end if;
  if not exists (select 1 from pg_publication_tables where pubname='supabase_realtime' and schemaname='public' and tablename='signal_history') then
    alter publication supabase_realtime add table public.signal_history;
  end if;
end $$;

-- Aggregate performance inside Postgres so the dashboard never estimates totals from a truncated page.
create or replace function public.get_user_performance()
returns table(closed_trades bigint, wins bigint, losses bigint, pnl_pct numeric)
language sql
stable
security invoker
set search_path = ''
as $$
  select
    count(*)::bigint,
    count(*) filter (where result = 'WIN')::bigint,
    count(*) filter (where result = 'LOSS')::bigint,
    coalesce(sum(pnl_pct), 0)::numeric
  from public.signal_history
  where user_id = (select auth.uid())
    and result in ('WIN','LOSS','BREAKEVEN')
$$;
grant execute on function public.get_user_performance() to authenticated;
