-- Rankings. Devolvem só o que aparece na tela: posição, nome, avatar, nível e pontuação.

/**
 * p_board: geral, semanal, mensal, diario, infinito ou multijogador.
 * p_day: dia de referência do diário, da semana ou do mês; vazio = hoje.
 *
 * A linha de quem chama vem sempre, mesmo fora dos primeiros, marcada com me = true.
 */
create function public.leaderboard(p_board text, p_day date default null, p_limit int default 50)
returns table (
  place bigint, me boolean, display_name text, avatar text, level int, score bigint, elapsed_ms int
)
language plpgsql stable security definer set search_path = '' as $$
declare
  v_me uuid := private.me();
  v_day date := coalesce(p_day, private.today());
  v_limit int := least(greatest(coalesce(p_limit, 50), 1), 100);
  v_source text;
begin
  -- Textos fixos: nada do que o aplicativo envia entra no comando.
  v_source := case p_board
    when 'geral' then 'select user_id, xp as score, 0 as tie from public.player_stats where xp > 0'
    when 'semanal' then $q$select user_id, points as score, 0 as tie from public.period_scores
      where kind = 'semana' and period = date_trunc('week', $1)::date$q$
    when 'mensal' then $q$select user_id, points as score, 0 as tie from public.period_scores
      where kind = 'mes' and period = date_trunc('month', $1)::date$q$
    when 'diario' then 'select user_id, score::bigint as score, elapsed_ms as tie from public.daily_attempts
      where day = $1 and submitted_at is not null'
    when 'infinito' then 'select user_id, survival_score::bigint as score, 0 as tie from public.player_stats
      where survival_score > 0'
    when 'multijogador' then 'select user_id, match_rating::bigint as score, 0 as tie from public.player_stats
      where match_played > 0'
  end;
  if v_source is null then
    raise exception 'ranking_inexistente';
  end if;
  return query execute format($q$
    with src as not materialized (
      select x.user_id, x.score, x.tie, p.display_name, p.avatar
      from (%s) x join public.profiles p on p.id = x.user_id and not p.ranking_hidden
    ), top as (
      select rank() over (order by score desc, tie) as place, src.* from src order by score desc, tie, user_id limit $3
    ), mine as (
      select 1 + (
        select count(*) from src o where o.score > s.score or (o.score = s.score and o.tie < s.tie)
      ) as place, s.* from src s where s.user_id = $2 and not exists (select 1 from top where user_id = $2)
    )
    select t.place, t.user_id = $2, t.display_name, t.avatar, st.level, t.score, nullif(t.tie, 0)
    from (select * from top union all select * from mine) t
    join public.player_stats st on st.user_id = t.user_id
    order by t.place, t.user_id <> $2, t.display_name
  $q$, v_source) using v_day, v_me, v_limit;
end $$;
