/** Desafio diário: igual para todos, uma tentativa, relógio do servidor. */
import { assert, assertEquals } from "@std/assert";
import { assertBooksBalance, type Client, type Json, newPlayers, ok, refused, solve, sql } from "./support.ts";

const start = (player: Client) => ok(player.edge("daily-start"));

/** Faz de conta que o jogador começou há [seconds] segundos. */
const rewind = (player: Client, seconds: number) =>
  sql`update daily_attempts set started_at = clock_timestamp() - ${seconds} * interval '1 second'
    where user_id = ${player.id} and submitted_at is null`;

const answers = async (day: string): Promise<Json> =>
  (await sql`select board from private.daily_boards where day = ${day}`)[0].board.words;

const submit = (player: Client, day: string, events: Json, elapsed: number) =>
  player.rpc("submit_daily", { p_day: day, p_events: events, p_elapsed_ms: elapsed });

Deno.test("todos recebem o mesmo tabuleiro, mesmo abrindo juntos o primeiro do dia", async () => {
  const day = (await sql`select private.today()::text as day`)[0].day;
  await sql`delete from daily_attempts where day = ${day}`;
  await sql`delete from private.daily_boards where day = ${day}`;
  const replies = await Promise.all((await newPlayers(6)).map(start));
  for (const reply of replies) assertEquals(reply.board, replies[0].board);
  assertEquals([replies[0].day, replies[0].result, replies[0].board.size], [day, null, 9]);
  assertEquals(replies[0].board.words.length, 8);
});

Deno.test("a resposta não traz a posição das palavras nem a seed", async () => {
  const [me] = await newPlayers(1);
  const reply = await start(me);
  assertEquals(Object.keys(reply).sort(), ["board", "day", "difficulty", "elapsed_ms", "result"]);
  assertEquals(Object.keys(reply.board).sort(), ["rows", "size", "words"]);
  for (const word of reply.board.words) assertEquals(Object.keys(word).sort(), ["display", "letters"]);
});

Deno.test("resultado é recalculado, recompensado uma vez e não muda no reenvio", async () => {
  const [me] = await newPlayers(1);
  const { day } = await start(me);
  await rewind(me, 20);
  const events = solve(await answers(day));
  const results = await Promise.all(Array.from({ length: 5 }, () => ok(submit(me, day, events, 16_000))));
  assertEquals(results.filter((r) => r.repeated === false).length, 1);
  assertEquals(new Set(results.map((r) => r.score)).size, 1);
  const [r] = results;
  assertEquals([r.completed, r.stars, r.words_found, r.elapsed_ms], [true, 3, 8, 16_000]);
  assertEquals([r.xp, r.coins], [20 + Math.floor(r.score / 10), 25]);
  // Uma segunda tentativa, melhor, também não conta.
  assertEquals((await ok(submit(me, day, solve(await answers(day), 1000), 8_000))).score, r.score);
  assertEquals((await start(me)).result.score, r.score);
  await assertBooksBalance(me);
});

Deno.test("fechar o aplicativo não para o relógio", async () => {
  const [me] = await newPlayers(1);
  await start(me);
  await rewind(me, 90);
  const { elapsed_ms } = await start(me);
  assert(elapsed_ms >= 90_000 && elapsed_ms < 95_000, `${elapsed_ms}`);
});

Deno.test("tempo menor que o real não dá vantagem", async () => {
  const [honest, liar] = await newPlayers(2);
  const { day } = await start(honest);
  await start(liar);
  const words = await answers(day);
  await rewind(honest, 101);
  await rewind(liar, 101);
  const truth = await ok(submit(honest, day, solve(words, 12_500), 100_000));
  const lie = await ok(submit(liar, day, solve(words, 1_000), 8_000));
  assertEquals(truth.elapsed_ms, 100_000);
  assert(lie.elapsed_ms >= 86_000, `tempo aceito: ${lie.elapsed_ms}`);
});

Deno.test("recusa dica, tempo do futuro, ritmo de programa e dia não iniciado", async () => {
  const [me] = await newPlayers(1);
  const { day } = await start(me);
  const words = await answers(day);
  await refused(submit(me, day, solve(words, 2_000), 16_000), "tempo_invalido");
  await rewind(me, 30);
  await refused(submit(me, day, [[500, "h"], ...solve(words)], 16_000), "dica_nao_permitida");
  await refused(submit(me, day, solve(words, 100), 800), "ritmo_impossivel");
  await refused(submit(me, "2026-01-01", [], 1000), "desafio_nao_iniciado");
  await refused(submit(me, day, [[1, "zzz"]], 1000), "eventos_invalidos");
  // Nenhuma recusa gasta a tentativa.
  assertEquals((await ok(submit(me, day, solve(words), 16_000))).completed, true);
});

Deno.test("desistir vale pelas palavras achadas", async () => {
  const [me] = await newPlayers(1);
  const { day } = await start(me);
  await rewind(me, 30);
  const r = await ok(submit(me, day, solve((await answers(day)).slice(0, 3)), 29_000));
  assertEquals([r.completed, r.stars, r.words_found, r.coins], [false, 0, 3, 10]);
  assert(r.score > 0);
});

Deno.test("sequência cresce em dias seguidos e zera depois de uma falta", async () => {
  const [steady, lapsed] = await newPlayers(2);
  const { day } = await start(steady);
  await start(lapsed);
  await sql`update player_stats set daily_streak = 6, daily_best_streak = 6, daily_last_day = ${day}::date - 1 where user_id = ${steady.id}`;
  await sql`update player_stats set daily_streak = 9, daily_best_streak = 9, daily_last_day = ${day}::date - 2 where user_id = ${lapsed.id}`;
  await rewind(steady, 20);
  await rewind(lapsed, 20);
  const events = solve(await answers(day));
  const kept = await ok(submit(steady, day, events, 16_000));
  assertEquals([kept.streak, kept.coins], [7, 20 + 35]);
  assertEquals(kept.achievements.map((a: Json) => `${a.id}:${a.medal}`), ["constancia:bronze", "constancia:prata"]);
  assertEquals((await ok(submit(lapsed, day, events, 16_000))).streak, 1);
  const stats = await lapsed.stats();
  assertEquals([stats.daily_streak, stats.daily_best_streak], [1, 9]);
});

Deno.test("quem começou ontem tem meia hora de tolerância, não mais", async () => {
  const [me, late] = await newPlayers(2);
  // Um dia qualquer do passado, para não mexer com o desafio de hoje.
  const day = "2026-02-0" + (1 + Math.floor(Math.random() * 9));
  const { board } = await start(me);
  const words = await answers((await sql`select private.today()::text as day`)[0].day);
  await sql`insert into private.daily_boards (day, seed, board)
    values (${day}, 'teste', ${sql.json({ ...board, wordCount: 8, words })}) on conflict do nothing`;
  const saved = (await sql`select board from private.daily_boards where day = ${day}`)[0].board.words;
  await sql`insert into daily_attempts (day, user_id, started_at) values
    (${day}, ${me.id}, clock_timestamp() - interval '29 minutes'),
    (${day}, ${late.id}, clock_timestamp() - interval '31 minutes')`;
  assertEquals((await ok(submit(me, day, solve(saved), 16_000))).completed, true);
  await refused(submit(late, day, solve(saved), 16_000), "desafio_encerrado");
});

Deno.test("ranking do dia ordena por pontos e depois por tempo", async () => {
  const [fast, slow, half, hidden, away] = await newPlayers(5);
  const { day } = await start(fast);
  await Promise.all([slow, half, hidden].map(start));
  const words = await answers(day);
  for (const player of [fast, slow, half, hidden]) await rewind(player, 200);
  // Zera o dia: outros testes também pontuam nele.
  await sql`update daily_attempts set submitted_at = null where day = ${day}`;
  await ok(submit(fast, day, solve(words, 1_500), 199_000));
  await ok(submit(slow, day, solve(words, 11_000), 199_000));
  await ok(submit(half, day, solve(words.slice(0, 2)), 199_000));
  await ok(submit(hidden, day, solve(words, 1_400), 199_000));
  await sql`update profiles set ranking_hidden = true where id = ${hidden.id}`;
  await sql`update daily_attempts set score = 900, elapsed_ms = 50000 where user_id = ${fast.id}`;
  await sql`update daily_attempts set score = 900, elapsed_ms = 60000 where user_id = ${slow.id}`;
  const board = await ok(half.rpc("leaderboard", { p_board: "diario" }));
  assertEquals(board.map((r: Json) => [r.place, r.me, r.score > 0]), [[1, false, true], [2, false, true], [3, true, true]]);
  assertEquals(board.map((r: Json) => r.elapsed_ms), [50_000, 60_000, 199_000]);
  // Com limite 1, a própria linha continua vindo, com a posição certa.
  const short = await ok(half.rpc("leaderboard", { p_board: "diario", p_limit: 1 }));
  assertEquals(short.map((r: Json) => [r.place, r.me]), [[1, false], [3, true]]);
  assertEquals((await ok(away.rpc("leaderboard", { p_board: "diario" }))).some((r: Json) => r.me), false);
});
