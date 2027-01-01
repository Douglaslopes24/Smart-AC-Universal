/** Partidas offline: o servidor refaz tudo e só acredita no que consegue repetir. */
import { assert, assertEquals } from "@std/assert";
import { generateBoard, GENERATOR_VERSION } from "../functions/_shared/engine/board.ts";
import { type OfflineGame, plansFor } from "../functions/_shared/validation.ts";
import { assertBooksBalance, type Client, type Json, newPlayers, ok, refused, solve, sql } from "./support.ts";

/** Monta uma partida como o aplicativo a jogaria, achando todas as palavras. */
function played(mode: OfflineGame["mode"], options: Json = {}, gapMs = 2000): Json {
  const id = crypto.randomUUID();
  const game = { level: 1, difficulty: mode === "classico" ? "facil" : null, rating: 0, themes: "animais", boardCount: 1, ...options };
  const plans = plansFor({ id, generator: GENERATOR_VERSION, mode, ...game, finishedAt: "", boards: Array(game.boardCount).fill({ events: [], elapsedMs: 0 }) });
  return {
    id, generator: GENERATOR_VERSION, mode, level: game.level, difficulty: game.difficulty, rating: game.rating, themes: game.themes,
    finished_at: new Date().toISOString(),
    boards: plans.map((p) => {
      const events = solve(generateBoard(p.seed, p.spec, p.themes).words, gapMs);
      return { events, elapsed_ms: events.at(-1)![0] };
    }),
  };
}

const send = async (player: Client, ...games: Json[]) => (await ok(player.edge("submit-game", { games }))).results;

Deno.test("aceita partidas de todos os modos e guarda o histórico", async () => {
  const [me] = await newPlayers(1);
  const games = [
    played("campanha", { level: 3 }),
    played("classico", { difficulty: "dificil", themes: "animais+musica" }),
    played("classico", { difficulty: "automatico", rating: 437, themes: "todos" }),
    played("sobrevivencia", { boardCount: 4, themes: "todos" }, 1000),
  ];
  // Na sobrevivência o último tabuleiro acaba por tempo.
  const last = games[3].boards[3];
  last.events = last.events.slice(0, 2);
  last.elapsed_ms = 3_600_000;
  const results = await send(me, ...games);
  assertEquals(results.map((r: Json) => [r.id, r.status]), games.map((g) => [g.id, "aceita"]));
  assertEquals(results.map((r: Json) => r.stars), [3, 3, 3, 0]);

  const { body } = await me.rest("GET", "game_results?select=id,mode,boards,completed,themes,xp&order=mode");
  assertEquals(body.length, 4);
  const survival = body.find((g: Json) => g.mode === "sobrevivencia");
  assertEquals([survival.boards, survival.completed], [3, false]);
  const stats = await me.stats();
  assertEquals([stats.games_played, stats.campaign_level, stats.survival_boards], [4, 4, 3]);
  assertEquals(stats.survival_score, results[3].score);
  assertEquals(stats.xp, results.reduce((sum: number, r: Json) => sum + r.xp, 0));
  await assertBooksBalance(me);
});

Deno.test("reenviar a mesma partida, inclusive ao mesmo tempo, conta uma vez", async () => {
  const [me, other] = await newPlayers(2);
  const game = played("classico");
  const replies = await Promise.all(Array.from({ length: 6 }, () => send(me, game)));
  assertEquals(replies.flat().map((r: Json) => r.status).sort(), ["aceita", ...Array(5).fill("repetida")]);
  assertEquals(new Set(replies.flat().map((r: Json) => r.score)).size, 1);
  assertEquals((await me.stats()).games_played, 1);
  // O código de outra pessoa não revela nem bloqueia nada.
  assertEquals((await send(other, game))[0].status, "aceita");
  await assertBooksBalance(me, other);
});

Deno.test("ignora placar informado e recusa partidas impossíveis sem travar as outras", async () => {
  const [me] = await newPlayers(1);
  const honest = { ...played("classico"), score: 999_999, xp: 999_999 };
  const robot = played("classico", {}, 50);
  const twoBoards = played("classico");
  twoBoards.boards.push(twoBoards.boards[0]);
  const unfinishedChain = played("sobrevivencia", { boardCount: 2, themes: "todos" });
  unfinishedChain.boards[0].events.pop();
  const overtime = played("sobrevivencia", { themes: "todos" }, 40_000);
  const results = await send(
    me, robot, twoBoards, unfinishedChain, overtime, { ...played("classico"), themes: "inexistente" },
    { ...played("classico"), id: "x" }, null, { ...played("campanha"), level: 0 },
    { ...played("classico"), difficulty: "constructor" }, { ...played("classico"), finished_at: "ontem" }, honest,
  );
  assertEquals(results.map((r: Json) => r.reason ?? r.status), [
    "ritmo_impossivel", "partida_invalida", "tabuleiros_invalidos", "eventos_invalidos", "partida_invalida",
    "partida_invalida", "partida_invalida", "partida_invalida", "partida_invalida", "partida_invalida", "aceita",
  ]);
  assert(results.at(-1).score < 2_000);
  assertEquals((await me.stats()).games_played, 1);
});

Deno.test("partida de outra versão do gerador espera ou é recusada, sem contar", async () => {
  const [me] = await newPlayers(1);
  const newer = { ...played("classico"), generator: GENERATOR_VERSION + 1 };
  const missing = { ...played("classico"), generator: undefined };
  assertEquals((await send(me, newer, missing)).map((r: Json) => [r.status, r.reason]), [
    ["adiada", "versao_incompativel"], ["recusada", "partida_invalida"],
  ]);
  assertEquals((await me.stats()).games_played, 0);
});

Deno.test("palavras de outro tabuleiro viram erros, não pontos", async () => {
  const [me] = await newPlayers(1);
  const game = { ...played("classico"), id: crypto.randomUUID() };
  const [result] = await send(me, game);
  assert(result.status === "aceita" || result.status === "recusada");
  const row = (await me.rest("GET", "game_results")).body[0];
  assert(!row || row.words_found < game.boards[0].events.length);
});

Deno.test("cada nível da campanha paga uma vez", async () => {
  const [me] = await newPlayers(1);
  const partial = played("campanha", { level: 2 });
  partial.boards[0].events.pop();
  partial.boards[0].elapsed_ms += 5000;
  const [incomplete, first, again] = [
    (await send(me, partial))[0],
    (await send(me, played("campanha", { level: 2 })))[0],
    (await send(me, played("campanha", { level: 2 }, 1000)))[0],
  ];
  assertEquals([incomplete.xp, incomplete.coins], [0, 0]);
  assert(first.xp > 0 && first.coins === 3);
  assertEquals([again.status, again.xp, again.coins], ["aceita", 0, 0]);
  assertEquals((await me.stats()).campaign_level, 3);
  await assertBooksBalance(me);
});

Deno.test("teto diário de XP e de partidas", async () => {
  const [me] = await newPlayers(1);
  await sql`select private.grant_reward(${me.id}, 'jogo', 'enchimento', 9990, 299)`;
  const [capped] = await send(me, played("classico", { difficulty: "dificil", themes: "todos" }));
  assertEquals([capped.status, capped.xp, capped.coins], ["aceita", 10, 1]);
  await sql`insert into game_results select ${me.id}, gen_random_uuid(), 'classico', 'facil', 'todos', 1, 1, 0, 0, 0, 0, 0, 0, true, now(), now(), 0, 0
    from generate_series(1, 299)`;
  const [postponed] = await send(me, played("classico"));
  assertEquals([postponed.status, postponed.reason], ["adiada", "limite_diario"]);
  await assertBooksBalance(me);
});

Deno.test("pedidos malformados são recusados por inteiro", async () => {
  const [me] = await newPlayers(1);
  for (const body of [{}, { games: [] }, { games: "x" }, { games: Array(21).fill({}) }, []]) {
    await refused(me.edge("submit-game", body), "pedido_invalido");
  }
  await refused(me.edge("submit-game", { games: ["a".repeat(600_000)] }), "pedido_grande_demais");
});

Deno.test("sobrevivência longa cabe em um pedido", async () => {
  const [me] = await newPlayers(1);
  const game = played("sobrevivencia", { boardCount: 30, themes: "todos" }, 900);
  const started = performance.now();
  const [result] = await send(me, game);
  assertEquals(result.status, "aceita");
  assertEquals((await me.stats()).survival_boards, 30);
  assert(performance.now() - started < 5_000);
});
