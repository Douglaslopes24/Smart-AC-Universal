-- Desafio diário: um tabuleiro por dia, igual para todos, e uma tentativa por jogador.
--
-- O relógio é do servidor: começa quando o tabuleiro é entregue e não pausa. O aplicativo
-- informa o próprio tempo, mas ele só é aceito com até 15 segundos de diferença do tempo real.

create table private.daily_boards (
  day date primary key,
  seed text not null,
  difficulty text not null default 'normal',
  board jsonb not null,
  created_at timestamptz not null default now()
);

create table public.daily_attempts (
  day date not null references private.daily_boards (day),
  user_id uuid not null references public.profiles (id) on delete cascade,
  started_at timestamptz not null default clock_timestamp(),
  submitted_at timestamptz,
  score int,
  stars int,
  words_found int,
  mistakes int,
  completed boolean,
  elapsed_ms int,
  xp int,
  coins int,
  primary key (day, user_id)
);
create index daily_attempts_ranking on public.daily_attempts (day, score desc, elapsed_ms) where submitted_at is not null;
create index daily_attempts_user on public.daily_attempts (user_id, day desc);

/** O tabuleiro como o jogador pode ver: letras e lista de palavras, sem as posições. */
create function private.public_board(p_board jsonb) returns jsonb
language sql immutable strict set search_path = '' as $$
  select jsonb_build_object(
    'size', p_board -> 'size',
    'rows', p_board -> 'rows',
    'words', (
      select jsonb_agg(jsonb_build_object('display', w -> 'display', 'letters', w -> 'letters') order by i)
      from jsonb_array_elements(p_board -> 'words') with ordinality as t (w, i)
    )
  )
$$;

create function private.daily_result(p_attempt public.daily_attempts) returns jsonb
language sql stable security definer set search_path = '' as $$
  select case when (p_attempt).submitted_at is null then null else jsonb_build_object(
    'day', (p_attempt).day, 'score', (p_attempt).score, 'stars', (p_attempt).stars,
    'words_found', (p_attempt).words_found, 'completed', (p_attempt).completed,
    'elapsed_ms', (p_attempt).elapsed_ms, 'xp', (p_attempt).xp, 'coins', (p_attempt).coins,
    'place', 1 + (
      select count(*) from public.daily_attempts o join public.profiles p on p.id = o.user_id
      where o.day = (p_attempt).day and o.submitted_at is not null and not p.ranking_hidden
        and (o.score > (p_attempt).score or (o.score = (p_attempt).score and o.elapsed_ms < (p_attempt).elapsed_ms))
    )
  ) end
$$;

/**
 * Chamada só pela função `daily-start`. Sem tabuleiro para hoje e sem [p_board], devolve
 * needs_board para que a função gere um. Se dois pedidos gerarem ao mesmo tempo, vale o primeiro.
 */
create function public.service_daily_start(p_user uuid, p_seed text default null, p_board jsonb default null)
returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  v_day date := private.today();
  v_board jsonb;
  v_attempt public.daily_attempts;
begin
  if p_board is not null then
    insert into private.daily_boards (day, seed, board) values (v_day, p_seed, p_board) on conflict do nothing;
  end if;
  select board into v_board from private.daily_boards where day = v_day;
  if not found then
    return jsonb_build_object('needs_board', true, 'day', v_day);
  end if;

  insert into public.daily_attempts (day, user_id) values (v_day, p_user) on conflict do nothing;
  select * into v_attempt from public.daily_attempts where day = v_day and user_id = p_user;
  return jsonb_build_object(
    'day', v_day,
    'difficulty', 'normal',
    'board', private.public_board(v_board),
    -- Quem fecha o aplicativo e volta continua de onde o relógio está.
    'elapsed_ms', (extract(epoch from clock_timestamp() - v_attempt.started_at) * 1000)::bigint,
    'result', private.daily_result(v_attempt)
  );
end $$;

/** Entrega o resultado. Repetir o envio devolve o que já foi gravado. */
create function public.submit_daily(p_day date, p_events jsonb, p_elapsed_ms int) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  v_me uuid := private.me();
  v_stats public.player_stats := private.lock_player(v_me);
  v_attempt public.daily_attempts;
  v_board jsonb;
  v_real_ms bigint;
  v_elapsed bigint;
  v_streak int;
  v_completed boolean;
  r private.replay_result;
begin
  select * into v_attempt from public.daily_attempts where day = p_day and user_id = v_me for update;
  if not found then
    raise exception 'desafio_nao_iniciado';
  end if;
  if v_attempt.submitted_at is not null then
    return private.daily_result(v_attempt) || jsonb_build_object('repeated', true);
  end if;
  -- Quem começa perto da meia-noite tem meia hora para terminar.
  if clock_timestamp() > greatest(
    ((p_day + 1)::timestamp at time zone 'America/Sao_Paulo'), v_attempt.started_at + interval '30 minutes'
  ) then
    raise exception 'desafio_encerrado';
  end if;

  select board into v_board from private.daily_boards where day = p_day;
  v_real_ms := (extract(epoch from clock_timestamp() - v_attempt.started_at) * 1000)::bigint;
  r := private.replay_board(v_board, p_events, p_elapsed_ms);
  if r.hints > 0 then
    raise exception 'dica_nao_permitida';
  end if;
  if greatest(r.elapsed_ms, r.last_word_ms) > v_real_ms then
    raise exception 'tempo_invalido';
  end if;
  if not private.humanly_possible(r) then
    raise exception 'ritmo_impossivel';
  end if;

  v_elapsed := greatest(r.elapsed_ms, v_real_ms - 15000);
  v_completed := r.status = 'completa';
  if v_completed then
    r.score := r.word_points
      + private.completion_points((v_board ->> 'size')::int, (v_board ->> 'wordCount')::int, v_elapsed, 0);
    r.stars := private.stars((v_board ->> 'size')::int, (v_board ->> 'wordCount')::int, true, v_elapsed, 0);
  end if;

  -- A sequência conta dias em que o jogador achou ao menos uma palavra.
  v_streak := v_stats.daily_streak;
  if r.found > 0 and (v_stats.daily_last_day is null or v_stats.daily_last_day < p_day) then
    v_streak := case when v_stats.daily_last_day = p_day - 1 then v_streak + 1 else 1 end;
  end if;

  update public.daily_attempts
  set submitted_at = clock_timestamp(), score = r.score, stars = r.stars, words_found = r.found,
    mistakes = r.mistakes, completed = v_completed, elapsed_ms = least(v_elapsed, 2147483647),
    xp = case when r.found > 0 then 20 + r.score / 10 else 0 end,
    coins = case when r.found > 0 then case when v_completed then 20 else 5 end + 5 * least(v_streak, 7) else 0 end
  where day = p_day and user_id = v_me
  returning * into v_attempt;

  update public.player_stats
  set daily_played = daily_played + 1,
    words_found = words_found + r.found,
    perfect_boards = perfect_boards + (r.stars = 3)::int,
    daily_streak = v_streak,
    daily_best_streak = greatest(daily_best_streak, v_streak),
    daily_last_day = case when r.found > 0 then greatest(daily_last_day, p_day) else daily_last_day end
  where user_id = v_me;
  perform private.grant_reward(v_me, 'diario', p_day::text, v_attempt.xp, v_attempt.coins);

  return private.daily_result(v_attempt) || jsonb_build_object(
    'repeated', false, 'streak', v_streak, 'achievements', private.award_achievements(v_me)
  );
end $$;
