/**
 * Recebe partidas jogadas sem internet: {games: [...]}, até 20 por vez.
 *
 * Os tabuleiros são montados de novo a partir do número da partida, nunca lidos do pedido. A
 * resposta traz uma linha por partida, na mesma ordem; uma recusada não atrapalha as outras.
 */
import { type Board, generateBoard, GENERATOR_VERSION } from "../_shared/engine/board.ts";
import { ApiError, rpc, serve } from "../_shared/http.ts";
import { isObject, type OfflineGame, parseGame, plansFor } from "../_shared/validation.ts";

const MAX_GAMES = 20;
/** Limita o processamento de um pedido; o que passar disso o aplicativo manda de novo. */
const MAX_BOARDS = 200;

serve(async (userId, body) => {
  if (!isObject(body) || !Array.isArray(body.games) || body.games.length === 0 || body.games.length > MAX_GAMES) {
    throw new ApiError(400, "pedido_invalido");
  }
  let boards = 0;
  const results: unknown[] = [];
  for (const raw of body.games) {
    const game = parseGame(raw);
    if (!game) {
      results.push({ id: isObject(raw) ? raw.id ?? null : null, status: "recusada", reason: "partida_invalida" });
      continue;
    }
    if (game.generator !== GENERATOR_VERSION) {
      // Aplicativo mais novo que o servidor: guarda até a atualização. Mais velho: não há como
      // montar o mesmo tabuleiro.
      const status = game.generator > GENERATOR_VERSION ? "adiada" : "recusada";
      results.push({ id: game.id, status, reason: "versao_incompativel" });
      continue;
    }
    boards += game.boards.length;
    results.push(
      boards > MAX_BOARDS
        ? { id: game.id, status: "adiada", reason: "pedido_grande_demais" }
        : await submit(userId, game),
    );
  }
  return { results };
});

async function submit(userId: string, game: OfflineGame): Promise<unknown> {
  const plans = plansFor(game);
  let boards: Board[];
  try {
    boards = plans.map(({ seed, spec, themes }) => generateBoard(seed, spec, themes));
  } catch (error) {
    // Não há como conferir: recusar libera a fila do aplicativo, que tentaria para sempre.
    console.error(game.mode, game.level, error);
    return { id: game.id, status: "recusada", reason: "tabuleiro_invalido" };
  }
  return await rpc("service_submit_game", {
    p_user: userId,
    p_game: {
      id: game.id, mode: game.mode, level: game.level, difficulty: game.difficulty,
      themes: plans[0].themes, finished_at: game.finishedAt,
    },
    p_boards: game.boards.map((played, i) => {
      const { spec, startMs, bonusPerWordMs } = plans[i];
      return {
        board: { ...boards[i], wordCount: spec.wordCount },
        events: played.events,
        elapsed_ms: played.elapsedMs,
        start_ms: startMs,
        bonus_ms: bonusPerWordMs,
      };
    }),
  });
}
