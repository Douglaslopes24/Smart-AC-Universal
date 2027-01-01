-- Compras da loja, personalização e conquistas com medalhas.

create table public.player_items (
  user_id uuid not null references public.profiles (id) on delete cascade,
  item_id text not null references public.shop_items (id),
  acquired_at timestamptz not null default now(),
  primary key (user_id, item_id)
);

/**
 * Compra um item. Repetir o pedido (toque duplo, rede ruim) não cobra de novo: devolve o saldo
 * com purchased = false.
 */
create function public.purchase_item(p_item text) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  v_me uuid := private.me();
  v_stats public.player_stats := private.lock_player(v_me);
  v_price int;
begin
  if exists (select 1 from public.player_items where user_id = v_me and item_id = p_item) then
    return jsonb_build_object('item', p_item, 'purchased', false, 'coins', v_stats.coins);
  end if;
  select price into v_price from public.shop_items where id = p_item and available and price > 0;
  if not found then
    raise exception 'item_indisponivel';
  end if;
  if v_stats.coins < v_price then
    raise exception 'moedas_insuficientes';
  end if;
  if not private.grant_reward(v_me, 'compra', p_item, 0, -v_price) then
    raise exception 'compra_duplicada';
  end if;
  insert into public.player_items (user_id, item_id) values (v_me, p_item);
  return jsonb_build_object('item', p_item, 'purchased', true, 'coins', v_stats.coins - v_price);
end $$;

/** Usa um avatar ou uma paleta que o jogador já tem. */
create function public.equip_item(p_item text) returns void
language plpgsql security definer set search_path = '' as $$
declare
  v_me uuid := private.me();
  v_kind text;
begin
  select i.kind into v_kind from public.shop_items i
  where i.id = p_item
    and (i.price = 0 or exists (select 1 from public.player_items p where p.user_id = v_me and p.item_id = i.id));
  if not found then
    raise exception 'item_nao_possuido';
  end if;
  update public.profiles
  set avatar = case when v_kind = 'avatar' then p_item else avatar end,
      palette = case when v_kind = 'paleta' then p_item else palette end
  where id = v_me;
end $$;

-- ---------------------------------------------------------------- conquistas

create table public.achievements (
  id text primary key check (id ~ '^[a-z-]{2,40}$'),
  -- Coluna de player_stats que mede a conquista.
  metric text not null,
  bronze int not null check (bronze > 0),
  silver int not null check (silver > bronze),
  gold int not null check (gold > silver),
  sort_order int not null default 0
);
comment on table public.achievements is 'Cada conquista tem três medalhas. Títulos e ícones ficam no aplicativo.';

insert into public.achievements values
  ('palavras', 'words_found', 100, 1000, 10000, 1),
  ('campanha', 'campaign_level', 11, 51, 201, 2),
  ('perfeicao', 'perfect_boards', 10, 100, 500, 3),
  ('sobrevivencia', 'survival_boards', 5, 12, 25, 4),
  ('constancia', 'daily_best_streak', 3, 7, 30, 5),
  ('duelos', 'match_wins', 1, 25, 100, 6),
  ('experiencia', 'level', 5, 20, 50, 7);

create table public.player_achievements (
  user_id uuid not null references public.profiles (id) on delete cascade,
  achievement_id text not null references public.achievements (id),
  medal text not null check (medal in ('bronze', 'prata', 'ouro')),
  unlocked_at timestamptz not null default now(),
  primary key (user_id, achievement_id, medal)
);

/** Entrega as medalhas que os números do jogador já alcançaram. Devolve só as novas. */
create function private.award_achievements(p_user uuid) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare
  v_stats jsonb;
  v_new jsonb := '[]';
  r record;
begin
  select to_jsonb(s) into v_stats from public.player_stats s where user_id = p_user;
  for r in
    select a.id, m.medal, m.coins
    from public.achievements a
    cross join lateral (values ('bronze', a.bronze, 20), ('prata', a.silver, 60), ('ouro', a.gold, 200)) m (medal, goal, coins)
    where (v_stats ->> a.metric)::bigint >= m.goal
      and not exists (
        select 1 from public.player_achievements p
        where p.user_id = p_user and p.achievement_id = a.id and p.medal = m.medal
      )
    order by a.sort_order, m.goal
  loop
    insert into public.player_achievements (user_id, achievement_id, medal) values (p_user, r.id, r.medal)
    on conflict do nothing;
    if private.grant_reward(p_user, 'conquista', r.id || ':' || r.medal, 0, r.coins) then
      v_new := v_new || jsonb_build_object('id', r.id, 'medal', r.medal, 'coins', r.coins);
    end if;
  end loop;
  return v_new;
end $$;
