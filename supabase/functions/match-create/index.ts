/** Abre uma partida rápida ou uma sala privada. Corpo: {kind, difficulty?, themes?}. */
import { type BoardSpec, generateBoard } from "../_shared/engine/board.ts";
import { canonicalThemes } from "../_shared/engine/dictionary.ts";
import { DIFFICULTIES, QUICK_MATCH } from "../_shared/engine/levels.ts";
import { ApiError, rpc, serve } from "../_shared/http.ts";
import { isObject } from "../_shared/validation.ts";

function newBoard(spec: BoardSpec, themes: string) {
  return { ...generateBoard(`partida-${crypto.randomUUID()}`, spec, themes), wordCount: spec.wordCount };
}

serve(async (userId, body) => {
  if (!isObject(body)) throw new ApiError(400, "pedido_invalido");
  if (body.kind === "rapida") {
    return await rpc("service_quick_match", { p_user: userId, p_board: newBoard(QUICK_MATCH, "todos") });
  }
  if (body.kind !== "privada") throw new ApiError(400, "pedido_invalido");

  const difficulty = body.difficulty ?? "normal";
  const themes = typeof body.themes === "string" ? canonicalThemes(body.themes) : "todos";
  if (typeof difficulty !== "string" || !Object.hasOwn(DIFFICULTIES, difficulty) || !themes) {
    throw new ApiError(400, "pedido_invalido");
  }
  return await rpc("service_private_match", {
    p_user: userId,
    p_difficulty: difficulty,
    p_themes: themes,
    p_board: newBoard(DIFFICULTIES[difficulty], themes),
  });
});
