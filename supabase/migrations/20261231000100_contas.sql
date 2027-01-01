-- Contas, progresso e livro-caixa das recompensas.
--
-- Regra geral de acesso: o aplicativo só LÊ tabelas, e só as linhas do próprio jogador. Toda
-- escrita passa por uma função que valida o pedido. As permissões ficam reunidas em
-- 20261231000900_acesso.sql.

create schema if not exists private;
comment on schema private is 'Regras internas e gabaritos. Fora da API: nunca adicione em config.jsonc > api.schemas.';

-- ---------------------------------------------------------------- utilidades

/** Dia do jogo, no fuso de Brasília. */
create function private.today() returns date
language sql stable set search_path = '' as $$
  select (now() at time zone 'America/Sao_Paulo')::date
$$;

/** Nível do jogador: chegar ao nível L custa 50·L·(L−1) XP no total. */
create function private.level_for_xp(p_xp bigint) returns int
language sql immutable strict set search_path = '' as $$
  select floor((1 + sqrt((50 + 4 * p_xp) / 50.0::float8)) / 2)::int
$$;

/** Quem está chamando. Erros vão para o aplicativo como códigos, que ele traduz. */
create function private.me() returns uuid
language plpgsql stable set search_path = '' as $$
declare
  v_id uuid := (select auth.uid());
begin
  if v_id is null then
    raise exception 'login_necessario' using errcode = '28000';
  end if;
  return v_id;
end $$;

-- ---------------------------------------------------------------- loja (referenciada pelo perfil)

create table public.shop_items (
  id text primary key check (id ~ '^[a-z0-9-]{2,40}$'),
  kind text not null check (kind in ('avatar', 'paleta')),
  price int not null check (price >= 0),
  available boolean not null default true,
  sort_order int not null default 0
);
comment on table public.shop_items is 'Catálogo da loja. Preço 0 = todos já têm. Nomes e desenhos ficam no aplicativo.';

insert into public.shop_items (id, kind, price, sort_order) values
  ('lupa', 'avatar', 0, 1), ('folha', 'avatar', 0, 2), ('estrela', 'avatar', 0, 3), ('onda', 'avatar', 0, 4),
  ('coruja', 'avatar', 150, 5), ('raposa', 'avatar', 150, 6), ('tucano', 'avatar', 300, 7),
  ('foguete', 'avatar', 300, 8), ('onca', 'avatar', 500, 9), ('coroa', 'avatar', 1000, 10),
  ('amarelo', 'paleta', 0, 1), ('menta', 'paleta', 200, 2), ('coral', 'paleta', 200, 3),
  ('lavanda', 'paleta', 300, 4), ('neon', 'paleta', 500, 5);

-- ---------------------------------------------------------------- perfil e números do jogador

create table public.profiles (
  id uuid primary key references auth.users (id) on delete cascade,
  display_name text not null check (
    char_length(display_name) between 3 and 20
    and display_name ~ '^[A-Za-z0-9À-ÖØ-öø-ÿ_. -]+$'
    and display_name = btrim(display_name)
  ),
  avatar text not null default 'lupa' references public.shop_items (id),
  palette text not null default 'amarelo' references public.shop_items (id),
  ranking_hidden boolean not null default false,
  created_at timestamptz not null default now()
);
comment on column public.profiles.ranking_hidden is 'Moderação: tira a conta de todos os rankings. Só pelo painel do Supabase.';

create table public.player_stats (
  user_id uuid primary key references public.profiles (id) on delete cascade,
  xp bigint not null default 0 check (xp >= 0),
  level int not null generated always as (private.level_for_xp(xp)) stored,
  coins int not null default 0 check (coins >= 0),
  -- Próximo nível a jogar na campanha, como no aplicativo.
  campaign_level int not null default 1 check (campaign_level >= 1),
  games_played int not null default 0,
  words_found int not null default 0,
  perfect_boards int not null default 0,
  survival_score int not null default 0,
  survival_boards int not null default 0,
  daily_played int not null default 0,
  -- Vale enquanto daily_last_day for hoje ou ontem.
  daily_streak int not null default 0,
  daily_best_streak int not null default 0,
  daily_last_day date,
  match_rating int not null default 1000,
  match_played int not null default 0,
  match_wins int not null default 0,
  match_losses int not null default 0,
  match_draws int not null default 0
);
create index player_stats_xp on public.player_stats (xp desc) where xp > 0;
create index player_stats_survival on public.player_stats (survival_score desc) where survival_score > 0;
create index player_stats_rating on public.player_stats (match_rating desc) where match_played > 0;

-- ---------------------------------------------------------------- livro-caixa

create table public.reward_ledger (
  id bigint generated always as identity primary key,
  user_id uuid not null references public.profiles (id) on delete cascade,
  source text not null check (source in ('jogo', 'diario', 'partida', 'conquista', 'compra')),
  source_id text not null,
  xp int not null check (xp >= 0),
  coins int not null,
  created_at timestamptz not null default now(),
  -- É esta regra que impede pagar a mesma recompensa duas vezes, mesmo com pedidos simultâneos.
  unique (user_id, source, source_id),
  check (coins >= 0 or source = 'compra')
);
create index reward_ledger_history on public.reward_ledger (user_id, created_at desc);
comment on table public.reward_ledger is 'Todo XP e toda moeda entram ou saem por aqui. A soma bate sempre com player_stats.';

create table public.period_scores (
  kind text not null check (kind in ('semana', 'mes')),
  period date not null,
  user_id uuid not null references public.profiles (id) on delete cascade,
  points bigint not null default 0,
  primary key (kind, period, user_id)
);
create index period_scores_ranking on public.period_scores (kind, period, points desc);
create index period_scores_user on public.period_scores (user_id);

/**
 * Único lugar que mexe em XP e moedas. Devolve false, sem mudar nada, se a recompensa já foi
 * paga.
 */
create function private.grant_reward(p_user uuid, p_source text, p_source_id text, p_xp int, p_coins int)
returns boolean
language plpgsql security definer set search_path = '' as $$
declare
  v_day date := private.today();
begin
  insert into public.reward_ledger (user_id, source, source_id, xp, coins)
  values (p_user, p_source, p_source_id, p_xp, p_coins)
  on conflict do nothing;
  if not found then
    return false;
  end if;

  update public.player_stats set xp = xp + p_xp, coins = coins + p_coins where user_id = p_user;

  if p_xp > 0 then
    insert into public.period_scores as s (kind, period, user_id, points)
    values ('semana', date_trunc('week', v_day)::date, p_user, p_xp),
           ('mes', date_trunc('month', v_day)::date, p_user, p_xp)
    on conflict (kind, period, user_id) do update set points = s.points + excluded.points;
  end if;
  return true;
end $$;

/** Tranca a linha do jogador: recompensas e compras da mesma conta acontecem uma de cada vez. */
create function private.lock_player(p_user uuid) returns public.player_stats
language plpgsql security definer set search_path = '' as $$
declare
  v_stats public.player_stats;
begin
  select * into v_stats from public.player_stats where user_id = p_user for update;
  if not found then
    raise exception 'jogador_inexistente';
  end if;
  return v_stats;
end $$;

-- ---------------------------------------------------------------- criação da conta

create function private.on_user_created() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  -- O nome nunca vem do cadastro: metadados do login podem trazer nome real ou e-mail.
  insert into public.profiles (id, display_name)
  values (new.id, 'Jogador ' || (10000 + floor(random() * 90000))::int);
  insert into public.player_stats (user_id) values (new.id);
  return new;
end $$;

create trigger word_hunter_new_user after insert on auth.users
for each row execute function private.on_user_created();

-- ---------------------------------------------------------------- nome do jogador

create table private.blocked_names (
  term text primary key check (term ~ '^[A-Z]{3,}$'),
  -- true: só a palavra inteira, porque o trecho aparece em nomes comuns ("Picasso", "Manus").
  whole boolean not null default false
);
insert into private.blocked_names (term) values
  ('PUTA'), ('PUTO'), ('MERDA'), ('BOSTA'), ('CARALHO'), ('PORRA'), ('BUCETA'), ('BOCETA'), ('CACETE'),
  ('FODA'), ('FODE'), ('VIADO'), ('VIADA'), ('BICHA'), ('SAPATAO'), ('TRAVECO'), ('PIROCA'), ('XOTA'),
  ('XOXOTA'), ('XERECA'), ('PUNHETA'), ('SIRIRICA'), ('BOQUETE'), ('CORNO'), ('OTARIO'), ('ARROMBAD'),
  ('DESGRACA'), ('ESTUPRO'), ('ESTUPRADOR'), ('PEDOFIL'), ('NAZISTA'), ('NAZISMO'), ('HITLER'), ('CRIOULO'),
  ('RETARDADO'), ('VAGABUND'), ('PORNO'), ('SUICID'), ('CUZAO'), ('PENIS'), ('GOZO'),
  ('NIGGER'), ('NIGGA'), ('FAGGOT'), ('FUCK'), ('SHIT'), ('BITCH'), ('CUNT'),
  -- Nomes que se passariam pela equipe do jogo.
  ('ADMIN'), ('MODERADOR'), ('SUPORTE'), ('WORDHUNTER');
insert into private.blocked_names (term, whole) values
  ('PICA', true), ('TETA', true), ('ANUS', true), ('NAZI', true), ('RAPE', true), ('VEADO', true);

/** Compara o começo e o fim de cada parte do nome: "Computador" pode, "Putaria" não. */
create function private.name_allowed(p_name text) returns boolean
language sql stable security definer set search_path = '' as $$
  with clean as (
    select translate(
      upper(regexp_replace(normalize(p_name, NFD), '[\u0300-\u036f]', '', 'g')),
      '0134578', 'OIEASTB'
    ) as name
  ), parts as (
    select regexp_replace(name, '[^A-Z]', '', 'g') as part from clean
    union
    select part from clean, regexp_split_to_table(name, '[^A-Z]+') as part
  )
  select not exists (
    select 1 from parts p join private.blocked_names b
      on p.part = b.term or (not b.whole and (p.part like b.term || '%' or p.part like '%' || b.term))
  )
$$;

create function public.rename_player(p_name text) returns text
language plpgsql security definer set search_path = '' as $$
declare
  v_me uuid := private.me();
  v_name text := btrim(regexp_replace(coalesce(p_name, ''), '\s+', ' ', 'g'));
begin
  if char_length(v_name) not between 3 and 20 or v_name !~ '^[A-Za-z0-9À-ÖØ-öø-ÿ_. -]+$' then
    raise exception 'nome_invalido';
  end if;
  if not private.name_allowed(v_name) then
    raise exception 'nome_proibido';
  end if;
  update public.profiles set display_name = v_name where id = v_me;
  return v_name;
end $$;
