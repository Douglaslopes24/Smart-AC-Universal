-- Quem pode o quê. Tudo começa fechado e só o que está listado aqui abre.
--
-- * anon (sem login): nada.
-- * authenticated (jogador, inclusive visitante): lê as próprias linhas e chama as funções do jogo.
-- * service_role (só as Edge Functions): chama as funções service_*. Não lê tabelas.
--
-- Função ou tabela nova precisa de uma linha aqui, na própria migração, ou fica inacessível.
-- supabase/tests/security.test.ts confere esta lista.

revoke all on all tables in schema public, private from public, anon, authenticated, service_role;
revoke all on all sequences in schema public, private from public, anon, authenticated, service_role;
revoke all on all functions in schema public, private from public, anon, authenticated, service_role;
revoke all on schema private from public, anon, authenticated, service_role;

alter default privileges revoke execute on functions from public;
alter default privileges in schema public revoke all on tables from anon, authenticated, service_role;
alter default privileges in schema public revoke all on sequences from anon, authenticated, service_role;
alter default privileges in schema public revoke all on functions from anon, authenticated, service_role;

-- ---------------------------------------------------------------- tabelas

alter table public.shop_items enable row level security;
alter table public.achievements enable row level security;
alter table public.profiles enable row level security;
alter table public.player_stats enable row level security;
alter table public.reward_ledger enable row level security;
alter table public.period_scores enable row level security;
alter table public.player_items enable row level security;
alter table public.player_achievements enable row level security;
alter table public.daily_attempts enable row level security;
alter table public.game_results enable row level security;
alter table public.matches enable row level security;
alter table public.match_players enable row level security;
alter table public.match_words enable row level security;
alter table private.blocked_names enable row level security;
alter table private.daily_boards enable row level security;
alter table private.match_boards enable row level security;
alter table private.match_live enable row level security;

grant select on public.shop_items, public.achievements to authenticated;
create policy catalogo on public.shop_items for select to authenticated using (true);
create policy catalogo on public.achievements for select to authenticated using (true);

grant select (id, display_name, avatar, palette, created_at) on public.profiles to authenticated;
create policy proprio on public.profiles for select to authenticated using (id = (select auth.uid()));

grant select on public.player_stats, public.reward_ledger, public.player_items, public.player_achievements,
  public.daily_attempts, public.game_results to authenticated;
create policy proprio on public.player_stats for select to authenticated using (user_id = (select auth.uid()));
create policy proprio on public.reward_ledger for select to authenticated using (user_id = (select auth.uid()));
create policy proprio on public.player_items for select to authenticated using (user_id = (select auth.uid()));
create policy proprio on public.player_achievements for select to authenticated using (user_id = (select auth.uid()));
create policy proprio on public.daily_attempts for select to authenticated using (user_id = (select auth.uid()));
create policy proprio on public.game_results for select to authenticated using (user_id = (select auth.uid()));

-- period_scores não é lida direto: só pelo ranking.

grant usage on schema private to authenticated;
grant execute on function private.in_match(uuid) to authenticated;
grant select on public.matches, public.match_players, public.match_words to authenticated;
create policy participante on public.matches for select to authenticated using (private.in_match(id));
create policy participante on public.match_players for select to authenticated using (private.in_match(match_id));
create policy participante on public.match_words for select to authenticated using (private.in_match(match_id));

-- ---------------------------------------------------------------- funções

grant execute on function
  public.rename_player(text),
  public.purchase_item(text),
  public.equip_item(text),
  public.submit_daily(date, jsonb, int),
  public.leaderboard(text, date, int),
  public.join_match(text),
  public.set_match_ready(uuid, boolean),
  public.match_state(uuid),
  public.current_match(),
  public.claim_word(uuid, int, int, int, int),
  public.leave_match(uuid),
  public.match_history(int, timestamptz)
to authenticated;

grant execute on function
  public.service_daily_start(uuid, text, jsonb),
  public.service_submit_game(uuid, jsonb, jsonb),
  public.service_quick_match(uuid, jsonb),
  public.service_private_match(uuid, text, text, jsonb),
  public.service_leave_all(uuid)
to service_role;
