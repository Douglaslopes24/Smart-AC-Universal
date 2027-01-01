/** Nada pode ser lido ou alterado fora das regras, mesmo por quem tem a chave do aplicativo. */
import { assert, assertEquals } from "@std/assert";
import { Client, newPlayers, sql, visitor } from "./support.ts";

const PLAYER_FUNCTIONS = [
  "claim_word", "current_match", "equip_item", "join_match", "leaderboard", "leave_match", "match_history",
  "match_state", "purchase_item", "rename_player", "set_match_ready", "submit_daily",
];
const SERVER_FUNCTIONS = [
  "service_daily_start", "service_leave_all", "service_private_match", "service_quick_match", "service_submit_game",
];

Deno.test("só as funções e tabelas previstas estão abertas", async () => {
  const functions = async (role: string) =>
    (await sql`select n.nspname || '.' || p.proname as name from pg_proc p join pg_namespace n on n.oid = p.pronamespace
      where n.nspname in ('public', 'private') and has_function_privilege(${role}, p.oid, 'execute')
        and has_schema_privilege(${role}, n.oid, 'usage') order by 1`).map((r) => r.name);
  assertEquals(await functions("anon"), []);
  assertEquals(await functions("authenticated"), ["private.in_match", ...PLAYER_FUNCTIONS.map((f) => `public.${f}`)]);
  assertEquals(await functions("service_role"), SERVER_FUNCTIONS.map((f) => `public.${f}`));

  const grants = await sql`
    select c.relname, r.rolname, p.privilege from pg_class c
    cross join (values ('anon'), ('authenticated'), ('service_role')) r (rolname)
    cross join (values ('select'), ('insert'), ('update'), ('delete'), ('truncate'), ('references'), ('trigger')) p (privilege)
    where c.relnamespace in ('public'::regnamespace, 'private'::regnamespace) and c.relkind in ('r', 'v', 'm', 'p')
      and has_table_privilege(r.rolname, c.oid, p.privilege) order by 1`;
  assertEquals([...new Set(grants.map((g) => `${g.rolname}:${g.privilege}`))], ["authenticated:select"]);
  assertEquals(grants.map((g) => g.relname), [
    "achievements", "daily_attempts", "game_results", "match_players", "match_words", "matches",
    "player_achievements", "player_items", "player_stats", "reward_ledger", "shop_items",
  ]);
});

Deno.test("toda tabela tem regra de linha e toda função tem caminho de busca fixo", async () => {
  const open = await sql`select relname from pg_class where relkind = 'r' and not relrowsecurity
    and relnamespace in ('public'::regnamespace, 'private'::regnamespace)`;
  assertEquals(open.map((t) => t.relname), []);
  const loose = await sql`select proname from pg_proc where pronamespace in ('public'::regnamespace, 'private'::regnamespace)
    and not coalesce(proconfig @> array['search_path=""'], false)`;
  assertEquals(loose.map((f) => f.proname), []);
});

Deno.test("sem login não se lê nem se chama nada", async () => {
  for (const table of ["profiles", "player_stats", "matches", "shop_items", "reward_ledger", "period_scores"]) {
    const { status } = await visitor.rest("GET", `${table}?select=*`);
    assert(status === 401 || status === 403, `${table}: ${status}`);
  }
  for (const name of [...PLAYER_FUNCTIONS, ...SERVER_FUNCTIONS]) {
    const { status } = await visitor.rpc(name);
    assert(status >= 400, `${name}: ${status}`);
  }
  for (const name of ["daily-start", "submit-game", "match-create", "delete-account"]) {
    for (const client of [visitor, new Client("", "token-falso")]) {
      const { status, body } = await client.edge(name, { confirm: "apagar", kind: "rapida" });
      assertEquals([status, body.error ?? "gateway"], [401, body.error ? "login_necessario" : "gateway"], name);
    }
  }
});

Deno.test("o jogador não altera tabela nenhuma nem chama função do servidor", async () => {
  const [me] = await newPlayers(1);
  const attempts = [
    me.rest("PATCH", `player_stats?user_id=eq.${me.id}`, { coins: 99999 }),
    me.rest("PATCH", `profiles?id=eq.${me.id}`, { display_name: "Invasor" }),
    me.rest("POST", "reward_ledger", { user_id: me.id, source: "jogo", source_id: "x", xp: 1, coins: 1 }),
    me.rest("POST", "player_items", { user_id: me.id, item_id: "coroa" }),
    me.rest("POST", "player_achievements", { user_id: me.id, achievement_id: "duelos", medal: "ouro" }),
    me.rest("DELETE", `reward_ledger?user_id=eq.${me.id}`),
    me.rest("PATCH", "shop_items?id=eq.coroa", { price: 0 }),
    me.rpc("service_submit_game", { p_user: me.id, p_game: {}, p_boards: [] }),
    me.rpc("service_daily_start", { p_user: me.id }),
    me.rpc("grant_reward", { p_user: me.id, p_source: "jogo", p_source_id: "x", p_xp: 9, p_coins: 9 }),
  ];
  for (const { status, body } of await Promise.all(attempts)) {
    assert([401, 403, 404].includes(status), `${status} ${JSON.stringify(body)}`);
  }
  const stats = await me.stats();
  assertEquals([stats.coins, stats.xp], [0, 0]);
});

Deno.test("cada um só vê os próprios dados", async () => {
  const [me, other] = await newPlayers(2);
  const profiles = await me.rest("GET", "profiles?select=id,display_name");
  assertEquals(profiles.body.map((p: { id: string }) => p.id), [me.id]);
  for (const table of ["player_stats", "reward_ledger", "player_items", "daily_attempts", "game_results"]) {
    assertEquals((await me.rest("GET", `${table}?user_id=eq.${other.id}`)).body, [], table);
  }
  // O selo de moderação não aparece nem para o próprio jogador.
  assertEquals((await me.rest("GET", "profiles?select=ranking_hidden")).status, 403);
});

Deno.test("os gabaritos ficam fora da API", async () => {
  const [me] = await newPlayers(1);
  for (const table of ["daily_boards", "match_boards", "blocked_names"]) {
    assertEquals((await me.rest("GET", `${table}?select=*`)).status, 404);
  }
  const hidden = await fetch(`${Deno.env.get("API_URL")}/rest/v1/daily_boards`, {
    headers: { apikey: Deno.env.get("PUBLISHABLE_KEY")!, authorization: `Bearer ${me.token}`, "accept-profile": "private" },
  });
  await hidden.body?.cancel();
  assertEquals(hidden.status, 406);
});
