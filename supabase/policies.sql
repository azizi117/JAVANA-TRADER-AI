-- JAVANA Supabase RLS policies. Apply after schema.sql.
-- Authorization uses auth.uid() and trusted app_metadata claims only.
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

drop policy if exists profiles_select_own on public.profiles;
create policy profiles_select_own on public.profiles for select to authenticated using ((select auth.uid())=id);
drop policy if exists profiles_insert_own on public.profiles;
create policy profiles_insert_own on public.profiles for insert to authenticated with check ((select auth.uid())=id);
drop policy if exists profiles_update_own on public.profiles;
create policy profiles_update_own on public.profiles for update to authenticated using ((select auth.uid())=id) with check ((select auth.uid())=id);

drop policy if exists settings_manage_own on public.users_settings;
create policy settings_manage_own on public.users_settings for all to authenticated using ((select auth.uid())=user_id) with check ((select auth.uid())=user_id);
drop policy if exists signals_select_own on public.signals;
create policy signals_select_own on public.signals for select to authenticated using ((select auth.uid())=user_id);
drop policy if exists signals_insert_own on public.signals;
create policy signals_insert_own on public.signals for insert to authenticated with check ((select auth.uid())=user_id);
drop policy if exists signals_update_own on public.signals;
create policy signals_update_own on public.signals for update to authenticated using ((select auth.uid())=user_id) with check ((select auth.uid())=user_id);

drop policy if exists signal_history_select_own on public.signal_history;
create policy signal_history_select_own on public.signal_history for select to authenticated using ((select auth.uid())=user_id);
drop policy if exists signal_history_insert_own on public.signal_history;
create policy signal_history_insert_own on public.signal_history for insert to authenticated with check ((select auth.uid())=user_id);
drop policy if exists strategies_manage_own on public.strategies;
create policy strategies_manage_own on public.strategies for all to authenticated using ((select auth.uid())=user_id) with check ((select auth.uid())=user_id);

drop policy if exists market_status_read_authenticated on public.market_status;
create policy market_status_read_authenticated on public.market_status for select to authenticated using (true);
drop policy if exists market_status_admin_write on public.market_status;
create policy market_status_admin_write on public.market_status for all to authenticated using (((select auth.jwt())->'app_metadata'->>'role')='admin') with check (((select auth.jwt())->'app_metadata'->>'role')='admin');

drop policy if exists statistics_manage_own on public.trading_statistics;
create policy statistics_manage_own on public.trading_statistics for all to authenticated using ((select auth.uid())=user_id) with check ((select auth.uid())=user_id);
drop policy if exists notifications_manage_own on public.notifications;
create policy notifications_manage_own on public.notifications for all to authenticated using ((select auth.uid())=user_id) with check ((select auth.uid())=user_id);
drop policy if exists subscriptions_read_own on public.subscriptions;
create policy subscriptions_read_own on public.subscriptions for select to authenticated using ((select auth.uid())=user_id);
drop policy if exists system_logs_admin_read on public.system_logs;
create policy system_logs_admin_read on public.system_logs for select to authenticated using (((select auth.jwt())->'app_metadata'->>'role')='admin');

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

-- Aggregate only the authenticated user's own RLS-visible history.
grant execute on function public.get_user_performance() to authenticated;
