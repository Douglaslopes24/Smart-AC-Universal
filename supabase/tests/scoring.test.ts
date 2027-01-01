/** O banco precisa dar os mesmos pontos que o aplicativo, e recusar sequências impossíveis. */
import { assertEquals } from "@std/assert";
import { type Json, sql } from "./support.ts";

const GAMES: Json[] = JSON.parse(Deno.readTextFileSync(new URL("../../contract/games.json", import.meta.url)));
const STATUS: Record<string, string> = { COMPLETED: "completa", TIME_UP: "tempo", ABANDONED: "parcial" };

const replay = (game: Json, events = game.events, elapsed = game.elapsedMs) =>
  sql`select * from private.replay_board(
    ${sql.json(game.board)}, ${sql.json(events)}, ${elapsed}, ${game.limitMs ?? null}, ${game.bonusMs ?? 0})`;

async function invalid(game: Json, events: Json, elapsed?: number | null): Promise<void> {
  let message = "aceitou";
  try {
    await replay(game, events, elapsed === undefined ? game.elapsedMs : elapsed);
  } catch (error) {
    message = (error as Error).message;
  }
  assertEquals(message, "eventos_invalidos", JSON.stringify(events).slice(0, 120));
}

Deno.test("pontua 240 partidas exatamente como o motor do aplicativo", async () => {
  const seen = new Set<string>();
  for (const game of GAMES) {
    const [r] = await replay(game);
    const e = game.expected;
    seen.add(e.status);
    assertEquals(
      [r.status, r.score, r.stars, r.found, r.hints, r.mistakes, Number(r.elapsed_ms)],
      [STATUS[e.status], e.score, e.stars, e.found, e.hints, e.mistakes, game.elapsedMs],
    );
    assertEquals(r.time_left_ms === null ? null : Number(r.time_left_ms), e.timeLeftMs);
  }
  assertEquals(seen.size, 3, "o contrato precisa cobrir partidas completas, sem tempo e abandonadas");
});

Deno.test("recusa sequências que não podem ter acontecido", async () => {
  const game = GAMES.find((g) => g.expected.status === "COMPLETED" && !g.limitMs && g.events.length > 4);
  const [first, second, ...rest] = game.events;
  await invalid(game, [second, first, ...rest]); // o tempo voltou
  await invalid(game, [[-5, ...first.slice(1)], second, ...rest]);
  await invalid(game, [...game.events, [game.elapsedMs + 1000, "h"]]); // depois do fim
  await invalid(game, [[100, "x"]]);
  await invalid(game, [[100, "s", 0, 0]]);
  await invalid(game, [[100.5, "s", 0, 0, 0, 1]]);
  await invalid(game, [["1; drop table", "s", 0, 0, 0, 1]]);
  await invalid(game, [[1e30, "h"]]);
  await invalid(game, [[null, "h"]]);
  await invalid(game, [{}]);
  await invalid(game, [[]]);
  await invalid(game, ["texto"]);
  await invalid(game, { 0: [100, "h"] });
  await invalid(game, null);
  await invalid(game, Array(2001).fill([100, "h"]));
  await invalid(game, [[5000, "h"]], 4000); // terminou antes do último lance
  await invalid(game, [[5000, "h"]], null);
});

Deno.test("recusa lances depois que o tempo da sobrevivência acabou", async () => {
  const game = GAMES.find((g) => g.expected.status === "TIME_UP");
  await invalid(game, [...game.events, [game.elapsedMs, "h"]], game.elapsedMs + 1);
});

Deno.test("percebe ritmo de programa, não de pessoa", async () => {
  const check = async (found: number, fastest: number | null, last: number) =>
    (await sql`select private.humanly_possible(
      row(null,0,0,0,${found}::int,0,0,0,0,${fastest}::bigint,${last}::bigint)::private.replay_result) as ok`)[0].ok;
  assertEquals(await check(5, 249, 20_000), false);
  assertEquals(await check(5, 300, 2_000), false);
  assertEquals(await check(5, 300, 2_500), true);
  assertEquals(await check(0, null, 0), true);
});
