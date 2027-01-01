-- Partidas jogadas sem internet: campanha, clássico e sobrevivência.
--
-- O aplicativo envia o que o jogador fez; a função `submit-game` monta de novo os tabuleiros a
-- partir das seeds e o banco refaz a partida. Isso impede inventar placares, mas não impede um
-- programa de jogar sozinho sem conexão. Por isso há um teto diário de XP e moedas.

create table public.game_results (
  user_id uuid not null references public.profiles (id) on delete cascade,
  -- Criado no aparelho; também é a seed do clássico e da sobrevivência.
  id uuid not null,
  mode text not null check (mode in ('campanha', 'classico', 'sobrevivencia')),
  difficulty text check (difficulty in ('facil', 'normal', 'dificil', 'automatico')),
  themes text not null,
  level int not null,
  boards int not null,
  score int not null,
  stars int not null,
  words_found int not null,
  hints int not null,
  mistakes int not null,
  elapsed_ms bigint not null,
  completed boolean not null,
  finished_at timestamptz not null,
  received_at timestamptz not null default now(),
  xp int not null,
  coins int not null,
  primary key (user_id, id)
);
create index game_results_history on public.game_results (user_id, finished_at desc);
create index game_results_received on public.game_results (user_id, received_at);

/**
 * Chamada só pela função `submit-game`.
 *
 * p_game: id, mode, difficulty, themes, level, finished_at.
 * p_boards: lista de {board, events, elapsed_ms, start_ms, bonus_ms}, na ordem jogada.
 *
 * Devolve status 'aceita', 'repetida', 'recusada' (com reason) ou 'adiada' (muitas partidas hoje;
 * o aplicativo guarda e tenta depois).
 */
create function public.service_submit_game(p_user uuid, p_game jsonb, p_boards jsonb) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  c_daily_games constant int := 300;
  c_daily_xp constant int := 10000;
  c_daily_coins constant int := 300;
  v_id uuid := (p_game ->> 'id')::uuid;
  v_mode text := p_game ->> 'mode';
  v_level int := (p_game ->> 'level')::int;
  v_day_start timestamptz := private.today()::timestamp at time zone 'America/Sao_Paulo';
  v_old public.game_results;
  v_new public.game_results;
  v_item jsonb;
  v_carried bigint := 0;
  v_pending boolean := false;
  v_perfect int := 0;
  v_paid boolean;
  v_today record;
  r private.replay_result;
begin
  perform private.lock_player(p_user);
  select * into v_old from public.game_results where user_id = p_user and id = v_id;
  if found then
    return jsonb_build_object('id', v_id, 'status', 'repetida', 'score', v_old.score, 'stars', v_old.stars,
      'xp', v_old.xp, 'coins', v_old.coins);
  end if;
  if (select count(*) from public.game_results where user_id = p_user and received_at >= v_day_start) >= c_daily_games then
    return jsonb_build_object('id', v_id, 'status', 'adiada', 'reason', 'limite_diario');
  end if;

  v_new.user_id := p_user; v_new.id := v_id; v_new.mode := v_mode; v_new.level := v_level;
  v_new.difficulty := p_game ->> 'difficulty'; v_new.themes := p_game ->> 'themes';
  v_new.boards := 0; v_new.score := 0; v_new.stars := 0; v_new.words_found := 0; v_new.hints := 0;
  v_new.mistakes := 0; v_new.elapsed_ms := 0; v_new.completed := false;
  -- O relógio do aparelho pode estar errado; o histórico não aceita datas no futuro.
  v_new.finished_at := least((p_game ->> 'finished_at')::timestamptz, now());
  v_new.received_at := now();

  begin
    if jsonb_array_length(p_boards) = 0 or (v_mode <> 'sobrevivencia' and jsonb_array_length(p_boards) <> 1) then
      raise exception 'tabuleiros_invalidos';
    end if;
    for v_item in select value from jsonb_array_elements(p_boards) loop
      -- Só se chega ao próximo tabuleiro completando o anterior.
      if v_pending then
        raise exception 'tabuleiros_invalidos';
      end if;
      r := private.replay_board(
        v_item -> 'board', v_item -> 'events', (v_item ->> 'elapsed_ms')::bigint,
        v_carried + (v_item ->> 'start_ms')::bigint, coalesce((v_item ->> 'bonus_ms')::int, 0)
      );
      if not private.humanly_possible(r) then
        raise exception 'ritmo_impossivel';
      end if;
      v_carried := coalesce(r.time_left_ms, 0);
      v_pending := r.status <> 'completa';
      v_perfect := v_perfect + (r.stars = 3)::int;
      v_new.boards := v_new.boards + (r.status = 'completa')::int;
      v_new.score := v_new.score + r.score;
      v_new.stars := r.stars;
      v_new.words_found := v_new.words_found + r.found;
      v_new.hints := v_new.hints + r.hints;
      v_new.mistakes := v_new.mistakes + r.mistakes;
      v_new.elapsed_ms := v_new.elapsed_ms + r.elapsed_ms;
    end loop;
  exception when raise_exception then
    return jsonb_build_object('id', v_id, 'status', 'recusada', 'reason', sqlerrm);
  end;
  v_new.completed := v_mode <> 'sobrevivencia' and v_new.boards = 1;
  if v_mode = 'sobrevivencia' then
    v_new.stars := 0;
  end if;

  select coalesce(sum(xp), 0) as xp, coalesce(sum(coins), 0) as coins into v_today
  from public.reward_ledger where user_id = p_user and source = 'jogo' and created_at >= v_day_start;
  v_new.xp := least(v_new.score / 10, greatest(c_daily_xp - v_today.xp, 0));
  v_new.coins := least(
    case when v_mode = 'sobrevivencia' then least(v_new.boards * 2, 40) else v_new.stars end,
    greatest(c_daily_coins - v_today.coins, 0)
  );
  -- Cada nível da campanha paga uma vez: o tabuleiro é sempre o mesmo e daria para decorar.
  if v_mode = 'campanha' and not v_new.completed then
    v_paid := false;
  elsif v_new.xp = 0 and v_new.coins = 0 then
    v_paid := false;
  else
    v_paid := private.grant_reward(
      p_user, 'jogo', case when v_mode = 'campanha' then 'campanha:' || v_level else v_id::text end,
      v_new.xp, v_new.coins
    );
  end if;
  if not v_paid then
    v_new.xp := 0;
    v_new.coins := 0;
  end if;
  insert into public.game_results select v_new.*;

  update public.player_stats
  set games_played = games_played + 1,
    words_found = words_found + v_new.words_found,
    perfect_boards = perfect_boards + v_perfect,
    campaign_level = case
      when v_mode = 'campanha' and v_new.completed then greatest(campaign_level, v_level + 1) else campaign_level
    end,
    survival_score = case when v_mode = 'sobrevivencia' then greatest(survival_score, v_new.score) else survival_score end,
    survival_boards = case
      when v_mode = 'sobrevivencia' then greatest(survival_boards, v_new.boards) else survival_boards
    end
  where user_id = p_user;

  return jsonb_build_object('id', v_id, 'status', 'aceita', 'score', v_new.score, 'stars', v_new.stars,
    'xp', v_new.xp, 'coins', v_new.coins, 'achievements', private.award_achievements(p_user));
end $$;
