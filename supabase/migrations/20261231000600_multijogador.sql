-- Partidas em tempo real entre dois jogadores.
--
-- Os dois recebem o mesmo tabuleiro e disputam as palavras: cada uma vale para quem achar
-- primeiro, pela ordem em que os pedidos chegam aqui. O aplicativo só manda o traço; quem confere
-- a palavra, dá os pontos e encerra a partida é o banco.
--
-- Ordem das travas, para nunca haver impasse: fila rápida, conta, partida, números dos jogadores
-- (por id).

create table public.matches (
  id uuid primary key default gen_random_uuid(),
  kind text not null check (kind in ('rapida', 'privada')),
  status text not null default 'aguardando' check (status in ('aguardando', 'jogando', 'encerrada', 'cancelada')),
  -- Convite da sala privada.
  code text,
  difficulty text not null,
  themes text not null,
  size int not null,
  word_count int not null,
  created_at timestamptz not null default clock_timestamp(),
  starts_at timestamptz,
  ends_at timestamptz,
  finished_at timestamptz,
  end_reason text check (end_reason in ('palavras', 'tempo', 'desistencia', 'abandono')),
  -- Vale classificação e recompensa.
  ranked boolean not null default false
);
create unique index matches_open_code on public.matches (code) where status = 'aguardando';
create index matches_open on public.matches (created_at) where status in ('aguardando', 'jogando');

create table public.match_players (
  match_id uuid not null references public.matches (id) on delete cascade,
  slot smallint not null check (slot in (1, 2)),
  -- Nulo quando a conta foi apagada: o adversário mantém o próprio histórico.
  user_id uuid references public.profiles (id) on delete set null,
  ready boolean not null default false,
  score int not null default 0,
  words int not null default 0,
  last_word_ms int,
  result text check (result in ('vitoria', 'derrota', 'empate')),
  rating_before int,
  rating_after int,
  xp int not null default 0,
  coins int not null default 0,
  active boolean not null default true,
  primary key (match_id, slot),
  unique (match_id, user_id)
);
-- Ninguém participa de duas partidas ao mesmo tempo.
create unique index match_players_one_active on public.match_players (user_id) where active;
create index match_players_history on public.match_players (user_id);

create table public.match_words (
  match_id uuid not null references public.matches (id) on delete cascade,
  word_index int not null,
  letters text not null,
  slot smallint not null,
  points int not null,
  at_ms int not null,
  primary key (match_id, word_index)
);

create table private.match_boards (
  match_id uuid primary key references public.matches (id) on delete cascade,
  board jsonb not null
);

/** Presença e sequência de cada jogador. Fica fora do Realtime porque muda a cada instante. */
create table private.match_live (
  match_id uuid not null,
  slot smallint not null,
  seen_at timestamptz not null default clock_timestamp(),
  last_claim_at timestamptz,
  combo int not null default 0,
  combo_broken boolean not null default false,
  primary key (match_id, slot),
  foreign key (match_id, slot) references public.match_players (match_id, slot) on delete cascade
);

/** Usada pelas regras de acesso: a consulta direta à própria tabela entraria em laço. */
create function private.in_match(p_match uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (
    select 1 from public.match_players where match_id = p_match and user_id = (select auth.uid())
  )
$$;

-- ---------------------------------------------------------------- ciclo da partida

/** Encerra, desempata, classifica e recompensa. A partida já deve estar trancada. */
create function private.finish_match(p_match uuid, p_reason text, p_loser smallint default null) returns void
language plpgsql security definer set search_path = '' as $$
declare
  m public.matches;
  a public.match_players;
  b public.match_players;
  v_winner smallint;
  v_ranked boolean;
  v_delta int := 0;
  v_rating_a int;
  v_rating_b int;
  v_points numeric;
  r record;
begin
  select * into m from public.matches where id = p_match for update;
  if m.status <> 'jogando' then
    return;
  end if;
  select * into a from public.match_players where match_id = p_match and slot = 1;
  select * into b from public.match_players where match_id = p_match and slot = 2;

  -- Desempate: pontos, depois quantidade de palavras, depois quem achou a última antes.
  v_winner := case
    when p_loser is not null then 3 - p_loser
    when a.score <> b.score then case when a.score > b.score then 1 else 2 end
    when a.words <> b.words then case when a.words > b.words then 1 else 2 end
    when a.last_word_ms <> b.last_word_ms then case when a.last_word_ms < b.last_word_ms then 1 else 2 end
  end;

  -- Só vale classificação a partida rápida com alguma palavra achada, e no máximo três por dia
  -- contra a mesma pessoa, para duas contas combinadas não fabricarem pontos.
  v_ranked := m.kind = 'rapida' and a.user_id is not null and b.user_id is not null and a.words + b.words > 0
    and (
      select count(*) from public.matches o
      join public.match_players x on x.match_id = o.id and x.user_id = a.user_id
      join public.match_players y on y.match_id = o.id and y.user_id = b.user_id
      where o.ranked and o.finished_at >= private.today()::timestamp at time zone 'America/Sao_Paulo'
    ) < 3;

  if v_ranked then
    perform 1 from public.player_stats where user_id in (a.user_id, b.user_id) order by user_id for update;
    select match_rating into v_rating_a from public.player_stats where user_id = a.user_id;
    select match_rating into v_rating_b from public.player_stats where user_id = b.user_id;
    -- Elo com K = 32.
    v_points := case v_winner when 1 then 1 when 2 then 0 else 0.5 end;
    v_delta := round(32 * (v_points - 1 / (1 + power(10::numeric, (v_rating_b - v_rating_a) / 400.0))));
  end if;

  update public.matches
  set status = 'encerrada', finished_at = clock_timestamp(), end_reason = p_reason, ranked = v_ranked
  where id = p_match;

  for r in
    select slot, user_id, words,
      case when v_winner is null then 'empate' when v_winner = slot then 'vitoria' else 'derrota' end as result
    from public.match_players where match_id = p_match order by user_id
  loop
    update public.match_players p
    set active = false, result = r.result,
      rating_before = case when v_ranked then case r.slot when 1 then v_rating_a else v_rating_b end end,
      rating_after = case when v_ranked then
        greatest(case r.slot when 1 then v_rating_a + v_delta else v_rating_b - v_delta end, 100) end,
      xp = case when v_ranked and r.words > 0
        then case r.result when 'vitoria' then 60 when 'empate' then 40 else 20 end else 0 end,
      coins = case when v_ranked and r.words > 0
        then case r.result when 'vitoria' then 15 when 'empate' then 10 else 5 end else 0 end
    where p.match_id = p_match and p.slot = r.slot;

    if v_ranked then
      update public.player_stats s
      set match_rating = p.rating_after,
        match_played = match_played + 1,
        match_wins = match_wins + (r.result = 'vitoria')::int,
        match_losses = match_losses + (r.result = 'derrota')::int,
        match_draws = match_draws + (r.result = 'empate')::int,
        words_found = words_found + r.words
      from public.match_players p
      where s.user_id = r.user_id and p.match_id = p_match and p.slot = r.slot;
      perform private.grant_reward(p.user_id, 'partida', p_match::text, p.xp, p.coins)
      from public.match_players p where p.match_id = p_match and p.slot = r.slot and p.xp + p.coins > 0;
      perform private.award_achievements(r.user_id);
    end if;
  end loop;
end $$;

create function private.cancel_match(p_match uuid) returns void
language plpgsql security definer set search_path = '' as $$
begin
  update public.matches set status = 'cancelada', finished_at = clock_timestamp()
  where id = p_match and status = 'aguardando';
  if found then
    update public.match_players set active = false where match_id = p_match;
  end if;
end $$;

/** Tranca a partida e aplica o que o tempo já decidiu: fim do relógio, abandono ou sala vazia. */
create function private.refresh_match(p_match uuid) returns public.matches
language plpgsql security definer set search_path = '' as $$
declare
  m public.matches;
  v_now timestamptz;
  v_gone smallint[];
begin
  select * into m from public.matches where id = p_match for update;
  v_now := clock_timestamp();
  if m.status = 'jogando' then
    select coalesce(array_agg(l.slot), '{}') into v_gone
    from private.match_live l where l.match_id = p_match and l.seen_at < v_now - interval '45 seconds';
    if v_now >= m.ends_at then
      perform private.finish_match(p_match, 'tempo');
    elsif cardinality(v_gone) = 1 and v_now >= m.starts_at then
      perform private.finish_match(p_match, 'abandono', v_gone[1]);
    end if;
  elsif m.status = 'aguardando' then
    -- Quem some da fila por 15 segundos sai dela: o aplicativo vê 'cancelada' e procura de novo.
    -- Assim nunca há duas pessoas esperando sem se encontrar. A sala privada espera o convidado.
    if exists (
      select 1 from private.match_live l where l.match_id = p_match and l.slot = 1
        and l.seen_at < v_now - case m.kind when 'rapida' then interval '15 seconds' else interval '10 minutes' end
    ) then
      perform private.cancel_match(p_match);
    end if;
  end if;
  select * into m from public.matches where id = p_match;
  return m;
end $$;

create function private.add_player(p_match uuid, p_slot smallint, p_user uuid) returns void
language sql security definer set search_path = '' as $$
  insert into public.match_players (match_id, slot, user_id) values (p_match, p_slot, p_user);
  insert into private.match_live (match_id, slot) values (p_match, p_slot);
$$;

/** Contagem de 5 segundos, para os dois aparelhos começarem juntos, e 15 segundos por palavra. */
create function private.start_match(p_match uuid) returns void
language sql security definer set search_path = '' as $$
  update private.match_live set seen_at = clock_timestamp() where match_id = p_match;
  update public.match_players set ready = true where match_id = p_match;
  update public.matches
  set status = 'jogando',
    starts_at = clock_timestamp() + interval '5 seconds',
    ends_at = clock_timestamp() + interval '5 seconds' + word_count * interval '15 seconds'
  where id = p_match and status = 'aguardando';
$$;

/** Tudo o que um aparelho precisa para desenhar a partida, inclusive ao voltar de uma queda. */
create function private.match_json(p_match uuid, p_user uuid) returns jsonb
language sql volatile security definer set search_path = '' as $$
  select jsonb_build_object(
    'id', m.id, 'kind', m.kind, 'status', m.status, 'code', m.code, 'difficulty', m.difficulty, 'themes', m.themes,
    'size', m.size, 'word_count', m.word_count, 'ranked', m.ranked, 'end_reason', m.end_reason,
    'server_now', clock_timestamp(), 'starts_at', m.starts_at, 'ends_at', m.ends_at,
    'you', (select slot from public.match_players where match_id = m.id and user_id = p_user),
    'players', (
      select jsonb_agg(jsonb_build_object(
        'slot', p.slot, 'name', f.display_name, 'avatar', f.avatar, 'level', s.level, 'ready', p.ready,
        'online', l.seen_at > clock_timestamp() - interval '12 seconds',
        'score', p.score, 'words', p.words, 'result', p.result,
        'rating_before', p.rating_before, 'rating_after', p.rating_after, 'xp', p.xp, 'coins', p.coins
      ) order by p.slot)
      from public.match_players p
      left join public.profiles f on f.id = p.user_id
      left join public.player_stats s on s.user_id = p.user_id
      left join private.match_live l on l.match_id = p.match_id and l.slot = p.slot
      where p.match_id = m.id
    ),
    -- Só depois que os dois confirmaram.
    'board', case when m.status in ('jogando', 'encerrada') then
      (select private.public_board(b.board) from private.match_boards b where b.match_id = m.id) end,
    'found', coalesce((
      select jsonb_agg(jsonb_build_object('letters', w.letters, 'slot', w.slot, 'points', w.points, 'at_ms', w.at_ms)
        order by w.at_ms)
      from public.match_words w where w.match_id = m.id
    ), '[]')
  )
  from public.matches m where m.id = p_match
$$;

/** Tranca a partida, confirma que quem chama participa dela e marca a presença. */
create function private.enter_match(p_match uuid, p_user uuid) returns public.matches
language plpgsql security definer set search_path = '' as $$
declare
  v_slot smallint;
  v_last_seen timestamptz;
begin
  perform 1 from public.matches where id = p_match for update;
  v_slot := private.slot_of(p_match, p_user);
  select seen_at into v_last_seen from private.match_live where match_id = p_match and slot = v_slot;
  if not found then
    raise exception 'partida_inexistente';
  end if;
  -- Na espera, decide antes de marcar a presença, para uma ausência longa não passar despercebida.
  if (select status from public.matches where id = p_match) = 'aguardando' then
    perform private.refresh_match(p_match);
  end if;
  -- Se quem chama também estava fora, a queda foi dos dois (ou do servidor): o prazo do
  -- adversário recomeça, para a vitória não ir para quem voltou primeiro.
  update private.match_live set seen_at = clock_timestamp()
  where match_id = p_match and (slot = v_slot or v_last_seen < clock_timestamp() - interval '45 seconds');
  return private.refresh_match(p_match);
end $$;

create function private.slot_of(p_match uuid, p_user uuid) returns smallint
language sql stable security definer set search_path = '' as $$
  select slot from public.match_players where match_id = p_match and user_id = p_user
$$;

/**
 * Libera o jogador para uma nova partida. Devolve a partida em andamento, se houver, para que
 * ele volte a ela em vez de abrir outra.
 */
create function private.leave_waiting(p_user uuid) returns uuid
language plpgsql security definer set search_path = '' as $$
declare
  v_match uuid;
  m public.matches;
  v_slot smallint;
begin
  -- Dois pedidos do mesmo jogador (toque duplo) esperam um pelo outro.
  perform pg_advisory_xact_lock(hashtextextended('jogador:' || p_user, 0));
  select match_id into v_match from public.match_players where user_id = p_user and active;
  if not found then
    return null;
  end if;
  m := private.enter_match(v_match, p_user);
  v_slot := private.slot_of(v_match, p_user);
  if m.status = 'jogando' then
    return v_match;
  end if;
  if m.status = 'aguardando' then
    if m.kind = 'privada' and v_slot = 2 then
      delete from public.match_players where match_id = v_match and slot = 2;
      update public.match_players set ready = false where match_id = v_match;
    else
      perform private.cancel_match(v_match);
    end if;
  end if;
  return null;
end $$;

-- ---------------------------------------------------------------- chamadas pela função `match-create`

/** Partida rápida: entra na de quem espera há mais tempo ou abre uma nova com [p_board]. */
create function public.service_quick_match(p_user uuid, p_board jsonb) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  v_match uuid;
  m public.matches;
begin
  -- Uma procura por vez: duas pessoas procurando juntas sempre se encontram.
  perform pg_advisory_xact_lock(hashtextextended('fila-rapida', 0));
  v_match := private.leave_waiting(p_user);
  if v_match is not null then
    return private.match_json(v_match, p_user);
  end if;
  perform private.check_match_quota(p_user);

  loop
    select w.id into v_match
    from public.matches w join private.match_live l on l.match_id = w.id and l.slot = 1
    where w.kind = 'rapida' and w.status = 'aguardando' and l.seen_at > clock_timestamp() - interval '15 seconds'
    order by w.created_at limit 1;
    exit when v_match is null;
    -- Espera a vez na sala em vez de pulá-la: o dono pode só estar consultando o estado.
    m := private.refresh_match(v_match);
    if m.status = 'aguardando' then
      perform private.add_player(v_match, 2::smallint, p_user);
      perform private.start_match(v_match);
      return private.match_json(v_match, p_user);
    end if;
  end loop;

  insert into public.matches (kind, difficulty, themes, size, word_count)
  values ('rapida', 'rapida', 'todos', (p_board ->> 'size')::int, (p_board ->> 'wordCount')::int)
  returning id into v_match;
  insert into private.match_boards values (v_match, p_board);
  perform private.add_player(v_match, 1::smallint, p_user);
  return private.match_json(v_match, p_user);
end $$;

create function public.service_private_match(p_user uuid, p_difficulty text, p_themes text, p_board jsonb) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  -- Sem vogais, para não formar palavras, nem letras que se confundem com números.
  c_alphabet constant text := 'BCDFGHJKMNPQRSTVWXYZ23456789';
  v_match uuid := private.leave_waiting(p_user);
  v_code text;
begin
  if v_match is null then
    perform private.check_match_quota(p_user);
    for i in 1..10 loop
      select string_agg(substr(c_alphabet, 1 + get_byte(b, n) % 28, 1), '') into v_code
      from (select extensions.gen_random_bytes(6) as b offset 0) x, generate_series(0, 5) n;
      insert into public.matches (kind, code, difficulty, themes, size, word_count)
      values ('privada', v_code, p_difficulty, p_themes, (p_board ->> 'size')::int, (p_board ->> 'wordCount')::int)
      on conflict do nothing
      returning id into v_match;
      exit when v_match is not null;
    end loop;
    insert into private.match_boards values (v_match, p_board);
    perform private.add_player(v_match, 1::smallint, p_user);
  end if;
  return private.match_json(v_match, p_user);
end $$;

/** Limite de partidas abertas por dia, contra abuso. */
create function private.check_match_quota(p_user uuid) returns void
language plpgsql security definer set search_path = '' as $$
begin
  if (
    select count(*) from public.match_players p join public.matches m on m.id = p.match_id
    where p.user_id = p_user and m.created_at > now() - interval '1 day'
  ) >= 200 then
    raise exception 'limite_diario';
  end if;
end $$;

/** Chamada por `delete-account` antes de apagar a conta: o adversário não fica preso. */
create function public.service_leave_all(p_user uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare
  v_match uuid := private.leave_waiting(p_user);
begin
  if v_match is not null then
    perform private.finish_match(v_match, 'desistencia', private.slot_of(v_match, p_user));
  end if;
end $$;

-- ---------------------------------------------------------------- chamadas pelo aplicativo

create function public.join_match(p_code text) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  v_me uuid := private.me();
  v_match uuid;
  v_current uuid;
  m public.matches;
begin
  select id into v_match from public.matches
  where code = upper(btrim(p_code)) and kind = 'privada' and status = 'aguardando';
  if not found then
    raise exception 'sala_inexistente';
  end if;
  -- Quem abre o próprio convite, ou o mesmo convite duas vezes, só volta para a sala.
  if private.in_match(v_match) then
    perform private.enter_match(v_match, v_me);
    return private.match_json(v_match, v_me);
  end if;
  v_current := private.leave_waiting(v_me);
  if v_current is not null then
    raise exception 'partida_em_andamento';
  end if;
  m := private.refresh_match(v_match);
  if m.status <> 'aguardando' then
    raise exception 'sala_inexistente';
  end if;
  if (select count(*) from public.match_players where match_id = v_match) > 1 then
    raise exception 'sala_cheia';
  end if;
  perform private.add_player(v_match, 2::smallint, v_me);
  return private.match_json(v_match, v_me);
end $$;

/** Na sala privada, a partida começa quando os dois confirmam. */
create function public.set_match_ready(p_match uuid, p_ready boolean) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  v_me uuid := private.me();
  m public.matches;
  v_slot smallint;
begin
  m := private.enter_match(p_match, v_me);
  v_slot := private.slot_of(p_match, v_me);
  if m.status = 'aguardando' then
    update public.match_players set ready = coalesce(p_ready, false) where match_id = p_match and slot = v_slot;
    if (select count(*) from public.match_players where match_id = p_match and ready) = 2 then
      perform private.start_match(p_match);
    end if;
  end if;
  return private.match_json(p_match, v_me);
end $$;

/**
 * Estado completo da partida. O aplicativo chama ao entrar, ao voltar de uma queda e a cada 5
 * segundos: é o sinal de que o jogador continua ali. Fora por 45 segundos, ele perde.
 */
create function public.match_state(p_match uuid) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  v_me uuid := private.me();
begin
  perform private.enter_match(p_match, v_me);
  return private.match_json(p_match, v_me);
end $$;

/** Partida em aberto de quem chama, ou nulo. Usada quando o aplicativo reabre. */
create function public.current_match() returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  v_me uuid := private.me();
  v_match uuid;
begin
  select match_id into v_match from public.match_players where user_id = v_me and active;
  return case when v_match is null then null else public.match_state(v_match) end;
end $$;

/** Traço do jogador. A resposta diz o que aconteceu e quantos pontos valeu. */
create function public.claim_word(p_match uuid, p_r1 int, p_c1 int, p_r2 int, p_c2 int) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  v_me uuid := private.me();
  m public.matches;
  v_slot smallint;
  v_live private.match_live;
  v_player public.match_players;
  v_words jsonb;
  v_index int;
  v_now timestamptz;
  v_at int;
  v_combo int;
  v_points int;
begin
  m := private.enter_match(p_match, v_me);
  v_slot := private.slot_of(p_match, v_me);
  v_now := clock_timestamp();
  if m.status <> 'jogando' then
    return jsonb_build_object('outcome', 'encerrada');
  end if;
  if v_now < m.starts_at then
    return jsonb_build_object('outcome', 'cedo');
  end if;
  select * into v_live from private.match_live where match_id = p_match and slot = v_slot;
  if v_live.last_claim_at > v_now - interval '250 milliseconds' then
    return jsonb_build_object('outcome', 'rapido_demais');
  end if;

  select board -> 'words' into v_words from private.match_boards where match_id = p_match;
  v_index := private.word_between(v_words, p_r1, p_c1, p_r2, p_c2);
  if v_index is null then
    update private.match_live set last_claim_at = v_now, combo_broken = true where match_id = p_match and slot = v_slot;
    return jsonb_build_object('outcome', 'errou');
  end if;
  if exists (select 1 from public.match_words where match_id = p_match and word_index = v_index) then
    update private.match_live set last_claim_at = v_now where match_id = p_match and slot = v_slot;
    return jsonb_build_object('outcome', 'ja_achada');
  end if;

  select * into v_player from public.match_players where match_id = p_match and slot = v_slot;
  v_at := (extract(epoch from v_now - m.starts_at) * 1000)::int;
  v_combo := case
    when v_player.words > 0 and not v_live.combo_broken and v_at - v_player.last_word_ms <= 10000 then v_live.combo + 1
    else 0
  end;
  v_points := private.word_points(m.size, v_words -> v_index, v_combo, false);
  insert into public.match_words values (p_match, v_index, v_words -> v_index ->> 'letters', v_slot, v_points, v_at);
  update public.match_players
  set score = score + v_points, words = words + 1, last_word_ms = v_at
  where match_id = p_match and slot = v_slot;
  update private.match_live set last_claim_at = v_now, combo = v_combo, combo_broken = false
  where match_id = p_match and slot = v_slot;

  if (select count(*) from public.match_words where match_id = p_match) = m.word_count then
    perform private.finish_match(p_match, 'palavras');
  end if;
  return jsonb_build_object('outcome', 'achou', 'letters', v_words -> v_index ->> 'letters',
    'points', v_points, 'combo', v_combo, 'at_ms', v_at);
end $$;

/** Sair da sala de espera cancela sem punição; sair durante a partida é desistir. */
create function public.leave_match(p_match uuid) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  v_me uuid := private.me();
  m public.matches;
  v_slot smallint;
begin
  m := private.enter_match(p_match, v_me);
  v_slot := private.slot_of(p_match, v_me);
  if m.status = 'jogando' then
    perform private.finish_match(p_match, 'desistencia', v_slot);
  elsif m.status = 'aguardando' and m.kind = 'privada' and v_slot = 2 then
    delete from public.match_players where match_id = p_match and slot = 2;
    update public.match_players set ready = false where match_id = p_match;
    return null;
  elsif m.status = 'aguardando' then
    perform private.cancel_match(p_match);
  end if;
  return private.match_json(p_match, v_me);
end $$;

create function public.match_history(p_limit int default 30, p_before timestamptz default null)
returns table (
  match_id uuid, kind text, finished_at timestamptz, end_reason text, ranked boolean,
  result text, score int, words int, rating_change int, xp int, coins int,
  opponent_name text, opponent_avatar text, opponent_score int, opponent_words int
)
language sql stable security definer set search_path = '' as $$
  select m.id, m.kind, m.finished_at, m.end_reason, m.ranked,
    me.result, me.score, me.words, me.rating_after - me.rating_before, me.xp, me.coins,
    f.display_name, f.avatar, o.score, o.words
  from public.match_players me
  join public.matches m on m.id = me.match_id and m.status = 'encerrada'
  join public.match_players o on o.match_id = me.match_id and o.slot <> me.slot
  left join public.profiles f on f.id = o.user_id
  where me.user_id = private.me() and (p_before is null or m.finished_at < p_before)
  order by m.finished_at desc
  limit least(greatest(coalesce(p_limit, 30), 1), 100)
$$;

-- ---------------------------------------------------------------- faxina

/** Encerra partidas que ninguém mais acompanha e apaga salas canceladas. Roda a cada minuto. */
create function private.sweep_matches() returns int
language plpgsql security definer set search_path = '' as $$
declare
  v_id uuid;
  v_count int := 0;
begin
  for v_id in
    select id from public.matches where status = 'aguardando' or (status = 'jogando' and ends_at < clock_timestamp())
    order by created_at
    for update skip locked
  loop
    perform private.refresh_match(v_id);
    v_count := v_count + 1;
  end loop;
  delete from public.matches where status = 'cancelada' and finished_at < now() - interval '1 day';
  return v_count;
end $$;
