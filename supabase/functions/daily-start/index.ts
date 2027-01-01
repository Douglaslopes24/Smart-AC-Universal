/** Entrega o desafio de hoje e liga o relógio do jogador. O primeiro do dia cria o tabuleiro. */
import { generateBoard } from "../_shared/engine/board.ts";
import { DIFFICULTIES } from "../_shared/engine/levels.ts";
import { rpc, serve } from "../_shared/http.ts";

interface DailyStart {
  needs_board?: boolean;
  day: string;
}

serve(async (userId) => {
  const daily = await rpc<DailyStart>("service_daily_start", { p_user: userId });
  if (!daily.needs_board) return daily;
  // Seed sorteada: se viesse da data, daria para calcular os próximos desafios com antecedência.
  const seed = `diario-${daily.day}-${crypto.randomUUID()}`;
  return await rpc<DailyStart>("service_daily_start", {
    p_user: userId,
    p_seed: seed,
    p_board: { ...generateBoard(seed, DIFFICULTIES.normal, "todos"), wordCount: DIFFICULTIES.normal.wordCount },
  });
});
