/** Entrada como visitante, rankings gerais e exclusão da conta. */
import { assert, assertEquals } from "@std/assert";
import { API_URL, Client, type Json, newPlayers, ok, PUBLISHABLE_KEY, refused, sql } from "./support.ts";

Deno.test("visitante entra de verdade pelo Auth e já tem perfil", async () => {
  const response = await fetch(`${API_URL}/auth/v1/signup`, {
    method: "POST", headers: { apikey: PUBLISHABLE_KEY, "content-type": "application/json" },
    body: JSON.stringify({ data: { full_name: "Nome Real" } }),
  });
  const session = await response.json();
  assertEquals(response.status, 200, JSON.stringify(session));
  const me = new Client(session.user.id, session.access_token);
  const { body } = await me.rest("GET", "profiles?select=display_name,avatar,palette");
  assert(/^Jogador \d{5}$/.test(body[0].display_name), body[0].display_name);
  const stats = await me.stats();
  assertEquals([stats.level, stats.coins, stats.campaign_level, stats.match_rating], [1, 0, 1, 1000]);
  // O token emitido pelo Auth também serve para as funções.
  await refused(me.edge("submit-game"), "pedido_invalido");
});

Deno.test("rankings mostram só o combinado e a posição de quem pergunta", async () => {
  const [me, top] = await newPlayers(2);
  await sql`select private.grant_reward(${top.id}, 'jogo', 'x', 2000000000, 0)`;
  await sql`select private.grant_reward(${me.id}, 'jogo', 'x', 7, 0)`;
  await sql`update player_stats set survival_score = 5 where user_id = ${me.id}`;
  for (const board of ["geral", "semanal", "mensal"]) {
    const rows = await ok(me.rpc("leaderboard", { p_board: board, p_limit: 1 }));
    assertEquals(Object.keys(rows[0]).sort(), ["avatar", "display_name", "elapsed_ms", "level", "me", "place", "score"]);
    const mine = rows.find((r: Json) => r.me);
    assertEquals(mine.score, 7, board);
    assert(mine.place > 1, board);
  }
  assertEquals((await ok(me.rpc("leaderboard", { p_board: "infinito" }))).find((r: Json) => r.me).score, 5);
  // Semana passada: ninguém desta conta.
  assertEquals((await ok(me.rpc("leaderboard", { p_board: "semanal", p_day: "2026-01-05" }))).length, 0);
  await refused(me.rpc("leaderboard", { p_board: "geral; drop table profiles" }), "ranking_inexistente");
  await sql`delete from auth.users where id = ${top.id}`;
});

Deno.test("apagar a conta remove tudo e não prende o adversário", async () => {
  const [me, other] = await newPlayers(2);
  await sql`select private.grant_reward(${me.id}, 'jogo', 'x', 50, 50)`;
  const { id, code } = await ok(me.edge("match-create", { kind: "privada" }));
  await ok(other.rpc("join_match", { p_code: code }));
  for (const p of [me, other]) await ok(p.rpc("set_match_ready", { p_match: id, p_ready: true }));

  await refused(me.edge("delete-account"), "pedido_invalido");
  assertEquals(await ok(me.edge("delete-account", { confirm: "apagar" })), { deleted: true });

  for (const table of ["profiles", "player_stats", "reward_ledger", "period_scores"]) {
    const key = table === "profiles" ? "id" : "user_id";
    assertEquals((await sql`select 1 from ${sql(table)} where ${sql(key)} = ${me.id}`).length, 0, table);
  }
  assertEquals((await sql`select 1 from auth.users where id = ${me.id}`).length, 0);
  const left = await ok(other.rpc("match_state", { p_match: id }));
  assertEquals([left.status, left.players[0].name, left.players[1].result], ["encerrada", null, "vitoria"]);
  assertEquals((await ok(other.rpc("match_history")))[0].opponent_name, null);
  // O token antigo ainda não venceu, mas a conta não existe mais.
  await refused(me.edge("submit-game"), "login_necessario");
});
