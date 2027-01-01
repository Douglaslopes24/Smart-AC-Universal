/** Confere o formato do que o aplicativo envia. Quem confere o conteúdo da partida é o banco. */
import type { BoardSpec } from "./engine/board.ts";
import { canonicalThemes } from "./engine/dictionary.ts";
import { campaignLevel, classicLevel, DIFFICULTIES, intensitySpec, survivalLevel } from "./engine/levels.ts";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const MAX_LEVEL = 100_000;
const MAX_SURVIVAL_BOARDS = 100;
const MAX_EVENTS = 2_000;
const MAX_TIME_MS = 24 * 60 * 60 * 1000;

export type JsonObject = Record<string, unknown>;

export function isObject(value: unknown): value is JsonObject {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

const isInt = (value: unknown, min: number, max: number): value is number =>
  Number.isInteger(value) && (value as number) >= min && (value as number) <= max;

export interface PlayedBoard {
  readonly events: unknown[];
  readonly elapsedMs: number;
}

export interface OfflineGame {
  readonly id: string;
  /** `BoardGenerator.VERSION` do aplicativo que gerou os tabuleiros. */
  readonly generator: number;
  readonly mode: "campanha" | "classico" | "sobrevivencia";
  /** Nível da campanha; 1 nos outros modos. */
  readonly level: number;
  readonly difficulty: string | null;
  /** Habilidade no momento da partida; só na dificuldade automática. */
  readonly rating: number;
  readonly themes: string;
  readonly finishedAt: string;
  readonly boards: readonly PlayedBoard[];
}

/** Formato: {id, generator, mode, level?, difficulty?, rating?, themes?, finished_at, boards: [{events, elapsed_ms}]}. */
export function parseGame(raw: unknown): OfflineGame | null {
  if (!isObject(raw) || typeof raw.id !== "string" || !UUID.test(raw.id)) return null;
  if (!isInt(raw.generator, 1, 1_000_000)) return null;
  if (raw.mode !== "campanha" && raw.mode !== "classico" && raw.mode !== "sobrevivencia") return null;

  const finished = typeof raw.finished_at === "string" ? Date.parse(raw.finished_at) : NaN;
  if (Number.isNaN(finished) || finished < Date.UTC(2026, 0, 1)) return null;

  const maxBoards = raw.mode === "sobrevivencia" ? MAX_SURVIVAL_BOARDS : 1;
  if (!Array.isArray(raw.boards) || raw.boards.length < 1 || raw.boards.length > maxBoards) return null;
  const boards: PlayedBoard[] = [];
  for (const board of raw.boards) {
    if (!isObject(board) || !isInt(board.elapsed_ms, 0, MAX_TIME_MS)) return null;
    if (!Array.isArray(board.events) || board.events.length > MAX_EVENTS) return null;
    boards.push({ events: board.events, elapsedMs: board.elapsed_ms });
  }

  let level = 1;
  let difficulty: string | null = null;
  let rating = 0;
  let themes: string | null = "todos";
  if (raw.mode === "campanha") {
    if (!isInt(raw.level, 1, MAX_LEVEL)) return null;
    level = raw.level;
  } else {
    themes = typeof raw.themes === "string" ? canonicalThemes(raw.themes) : null;
    if (!themes) return null;
  }
  if (raw.mode === "classico") {
    if (typeof raw.difficulty !== "string") return null;
    if (raw.difficulty === "automatico") {
      if (!isInt(raw.rating, 0, 1000)) return null;
      rating = raw.rating;
    } else if (!Object.hasOwn(DIFFICULTIES, raw.difficulty)) return null;
    difficulty = raw.difficulty;
  }
  return {
    id: raw.id, generator: raw.generator, mode: raw.mode, level, difficulty, rating, themes, boards,
    finishedAt: new Date(finished).toISOString(),
  };
}

export interface BoardPlan {
  readonly seed: string;
  readonly spec: BoardSpec;
  readonly themes: string;
  readonly startMs: number | null;
  readonly bonusPerWordMs: number;
}

/** As mesmas seeds e regras que o aplicativo usou (`SessionFactory` e `InfiniteLevels`). */
export function plansFor(game: OfflineGame): BoardPlan[] {
  switch (game.mode) {
    case "campanha":
      return [{ ...campaignLevel(game.level), startMs: null, bonusPerWordMs: 0 }];
    case "classico": {
      const spec = game.difficulty === "automatico" ? intensitySpec(game.rating) : DIFFICULTIES[game.difficulty!];
      return [{ ...classicLevel(game.id, 1, spec, game.themes), startMs: null, bonusPerWordMs: 0 }];
    }
    case "sobrevivencia":
      return game.boards.map((_, i) => survivalLevel(game.id, i + 1, game.themes));
  }
}
