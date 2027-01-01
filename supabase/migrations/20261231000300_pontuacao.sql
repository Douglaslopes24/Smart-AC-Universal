-- Pontuação refeita no servidor. São as mesmas contas de engine/.../game/Scoring.kt e
-- GameState.kt; contract/games.json, gerado pelo motor em Kotlin, confere as duas.

/** 6x6 vale 100%, 9x9 vale 150%, 12x12 vale 200%. */
create function private.size_percent(p_size int) returns int
language sql immutable strict set search_path = '' as $$ select 100 + (p_size - 6) * 100 / 6 $$;

create function private.par_ms(p_size int, p_word_count int) returns int
language sql immutable strict set search_path = '' as $$ select p_word_count * p_size * 2000 $$;

create function private.word_points(p_size int, p_word jsonb, p_combo int, p_hinted boolean) returns int
language sql immutable strict set search_path = '' as $$
  select (
    length(p_word ->> 'letters') * 10 * (
      100
      + case when (p_word ->> 'dRow')::int <> 0 and (p_word ->> 'dCol')::int <> 0 then 25 else 0 end
      + case when (p_word ->> 'dCol')::int < 0 or ((p_word ->> 'dCol')::int = 0 and (p_word ->> 'dRow')::int < 0)
          then 25 else 0 end
      + least(p_combo * 10, 50)
    ) / 100 * private.size_percent(p_size) / 100
  ) / case when p_hinted then 2 else 1 end
$$;

create function private.completion_points(p_size int, p_word_count int, p_elapsed_ms bigint, p_hints int) returns int
language sql immutable strict set search_path = '' as $$
  select ((greatest((private.par_ms(p_size, p_word_count) - p_elapsed_ms) / 1000, 0) * 2
    + case when p_hints = 0 then 100 else 0 end) * private.size_percent(p_size) / 100)::int
$$;

create function private.stars(p_size int, p_word_count int, p_completed boolean, p_elapsed_ms bigint, p_hints int)
returns int
language sql immutable strict set search_path = '' as $$
  select case
    when not p_completed then 0
    when p_elapsed_ms <= private.par_ms(p_size, p_word_count) and p_hints = 0 then 3
    when p_elapsed_ms <= private.par_ms(p_size, p_word_count) * 2 and p_hints <= 2 then 2
    else 1
  end
$$;

/** Palavra (posição na lista, a partir de 0) traçada entre as duas pontas, em qualquer sentido. */
create function private.word_between(p_words jsonb, p_r1 int, p_c1 int, p_r2 int, p_c2 int) returns int
language sql immutable strict set search_path = '' as $$
  select i::int - 1
  from jsonb_array_elements(p_words) with ordinality as t (w, i)
  cross join lateral (
    select (w ->> 'row')::int as r, (w ->> 'col')::int as c,
      (w ->> 'row')::int + (w ->> 'dRow')::int * (length(w ->> 'letters') - 1) as er,
      (w ->> 'col')::int + (w ->> 'dCol')::int * (length(w ->> 'letters') - 1) as ec
  ) p
  where (r, c, er, ec) = (p_r1, p_c1, p_r2, p_c2) or (er, ec, r, c) = (p_r1, p_c1, p_r2, p_c2)
  limit 1
$$;

create type private.replay_result as (
  -- completa, tempo (acabou o relógio) ou parcial (o jogador saiu)
  status text,
  word_points int,
  score int,
  stars int,
  found int,
  hints int,
  mistakes int,
  elapsed_ms bigint,
  -- Só quando há limite: o que sobrou, levado ao próximo tabuleiro na sobrevivência.
  time_left_ms bigint,
  -- Menor intervalo entre duas palavras seguidas e momento da última.
  fastest_ms bigint,
  last_word_ms bigint
);

/**
 * Refaz uma partida a partir do que o jogador fez, sem confiar em nenhum total informado.
 *
 * Eventos, em ordem de tempo: [ms, "s", linha1, coluna1, linha2, coluna2] para um traço e
 * [ms, "h"] para uma dica. Levanta 'eventos_invalidos' se a sequência não puder ter acontecido.
 */
create function private.replay_board(
  p_board jsonb, p_events jsonb, p_elapsed_ms bigint, p_limit_ms bigint default null, p_bonus_ms int default 0
) returns private.replay_result
language plpgsql immutable set search_path = '' as $$
declare
  v_words jsonb := p_board -> 'words';
  v_size int := (p_board ->> 'size')::int;
  v_count int := jsonb_array_length(p_board -> 'words');
  v_found boolean[] := array_fill(false, array[v_count]);
  v_hinted boolean[] := array_fill(false, array[v_count]);
  v_combo int := 0;
  v_combo_broken boolean := false;
  v_time bigint := 0;
  v_event jsonb;
  v_index int;
  r private.replay_result;
  v_r1 int; v_c1 int; v_r2 int; v_c2 int;
begin
  r.word_points := 0; r.found := 0; r.hints := 0; r.mistakes := 0; r.last_word_ms := 0;
  if jsonb_typeof(p_events) is distinct from 'array' or jsonb_array_length(p_events) > 2000 or p_elapsed_ms is null then
    raise exception 'eventos_invalidos';
  end if;

  for v_event in select value from jsonb_array_elements(p_events) loop
    if v_event ->> 0 is null or (v_event ->> 0)::bigint < v_time or r.found = v_count then
      raise exception 'eventos_invalidos';
    end if;
    v_time := (v_event ->> 0)::bigint;
    if v_time >= p_limit_ms + r.found * p_bonus_ms then
      raise exception 'eventos_invalidos';
    end if;

    if v_event ->> 1 = 'h' then
      -- Mesma ordem do aplicativo: a primeira palavra que falta e ainda não tem dica.
      select i into v_index from generate_series(1, v_count) i
      where not v_found[i] and not v_hinted[i] order by i limit 1;
      if found then
        v_hinted[v_index] := true;
        r.hints := r.hints + 1;
      end if;
    elsif v_event ->> 1 = 's' then
      v_r1 := (v_event ->> 2)::int; v_c1 := (v_event ->> 3)::int;
      v_r2 := (v_event ->> 4)::int; v_c2 := (v_event ->> 5)::int;
      if v_r1 is null or v_c1 is null or v_r2 is null or v_c2 is null then
        raise exception 'eventos_invalidos';
      end if;
      -- Toque simples, traço torto ou fora da grade não contam como erro.
      continue when (v_r1 = v_r2 and v_c1 = v_c2)
        or not (v_r1 = v_r2 or v_c1 = v_c2 or abs(v_r1 - v_r2) = abs(v_c1 - v_c2))
        or least(v_r1, v_c1, v_r2, v_c2) < 0 or greatest(v_r1, v_c1, v_r2, v_c2) >= v_size;
      v_index := private.word_between(v_words, v_r1, v_c1, v_r2, v_c2) + 1;
      if v_index is null then
        r.mistakes := r.mistakes + 1;
        v_combo_broken := true;
      elsif not v_found[v_index] then
        v_combo := case
          when r.found > 0 and not v_combo_broken and v_time - r.last_word_ms <= 10000 then v_combo + 1 else 0
        end;
        v_combo_broken := false;
        v_found[v_index] := true;
        r.word_points := r.word_points
          + private.word_points(v_size, v_words -> (v_index - 1), v_combo, v_hinted[v_index]);
        r.fastest_ms := least(r.fastest_ms, v_time - r.last_word_ms);
        r.last_word_ms := v_time;
        r.found := r.found + 1;
      end if;
    else
      raise exception 'eventos_invalidos';
    end if;
  end loop;

  if r.found = v_count then
    r.status := 'completa';
    r.elapsed_ms := r.last_word_ms;
  else
    if p_elapsed_ms < v_time then
      raise exception 'eventos_invalidos';
    end if;
    r.status := 'parcial';
    r.elapsed_ms := p_elapsed_ms;
    if p_elapsed_ms >= p_limit_ms + r.found * p_bonus_ms then
      r.status := 'tempo';
      r.elapsed_ms := p_limit_ms + r.found * p_bonus_ms;
    end if;
  end if;
  r.time_left_ms := p_limit_ms + r.found * p_bonus_ms - r.elapsed_ms;
  r.score := r.word_points + case
    when r.status = 'completa' then private.completion_points(v_size, v_count, r.elapsed_ms, r.hints) else 0
  end;
  r.stars := private.stars(v_size, v_count, r.status = 'completa', r.elapsed_ms, r.hints);
  return r;
exception
  when invalid_text_representation or numeric_value_out_of_range or null_value_not_allowed
    or invalid_parameter_value or datatype_mismatch then
    raise exception 'eventos_invalidos';
end $$;

/** Ninguém acha palavras em menos de 1/4 de segundo, nem mantém duas por segundo. */
create function private.humanly_possible(r private.replay_result) returns boolean
language sql immutable set search_path = '' as $$
  select (r).found = 0 or ((r).fastest_ms >= 250 and (r).last_word_ms >= (r).found * 500)
$$;
