import type { BoardSpec } from "./board.ts";
import { THEMES } from "./dictionary.ts";
import { SeededRandom } from "./random.ts";

const spec = (
  size: number, wordCount: number, minLength: number, maxLength: number, diagonal: boolean,
  reversedPercent: number, crossingPercent: number, decoyPercent: number,
): BoardSpec => ({
  size, wordCount, minLength, maxLength, diagonal, reversedPercent, crossingPercent, decoyPercent,
});

/** Dificuldades fixas, iguais a `Difficulty` no Kotlin. */
export const DIFFICULTIES: Readonly<Record<string, BoardSpec>> = {
  facil: spec(6, 5, 3, 5, false, 0, 20, 0),
  normal: spec(9, 8, 4, 7, true, 15, 40, 25),
  dificil: spec(12, 13, 6, 10, true, 50, 80, 60),
};

/** Partida rápida: grade média, com palavras de sobra para dois jogadores disputarem. */
export const QUICK_MATCH: BoardSpec = spec(10, 12, 4, 8, true, 15, 40, 25);

/** Escala contínua de dificuldade, de 0 a 1000 (`Intensity.kt`). */
export function intensitySpec(intensity: number): BoardSpec {
  const i = Math.min(Math.max(intensity, 0), 1000);
  const scale = (from: number, to: number, start = 0) =>
    i <= start ? from : from + Math.trunc(((to - from) * (i - start)) / (1000 - start));
  return spec(
    scale(6, 14), scale(5, 16), scale(3, 6), scale(5, 10), i >= 200,
    scale(0, 50, 350), scale(20, 80), scale(0, 60),
  );
}

export interface LevelPlan {
  readonly seed: string;
  readonly spec: BoardSpec;
  readonly themes: string;
}

export function campaignLevel(number: number): LevelPlan {
  const climb = Math.trunc((1000 * (number - 1)) / (number + 39));
  const intensity = number % 5 === 0 ? Math.trunc((climb * 85) / 100) : climb;
  return {
    seed: `campanha-${number}`,
    spec: intensitySpec(intensity),
    themes: number % 10 === 0 ? "todos" : campaignTheme(number),
  };
}

function campaignTheme(number: number): string {
  const themed = number - 1 - Math.trunc(number / 10);
  const cycle = Math.trunc(themed / THEMES.length);
  return new SeededRandom(`campanha-temas-${cycle}`).shuffled(THEMES)[themed % THEMES.length];
}

export function classicLevel(runSeed: string, number: number, boardSpec: BoardSpec, themes: string): LevelPlan {
  return { seed: `classico-${runSeed}-${number}`, spec: boardSpec, themes };
}

export interface SurvivalLevel extends LevelPlan {
  /** Tempo somado ao que sobrou do tabuleiro anterior. */
  readonly startMs: number;
  readonly bonusPerWordMs: number;
}

export function survivalLevel(runSeed: string, number: number, themes: string): SurvivalLevel {
  const boardSpec = intensitySpec((number - 1) * 45);
  return {
    seed: `sobrevivencia-${runSeed}-${number}`,
    spec: boardSpec,
    themes,
    startMs: number === 1 ? 60_000 : 15_000,
    bonusPerWordMs: Math.trunc((boardSpec.size * 1000 * (100 - Math.min(number, 20) * 2)) / 100),
  };
}
