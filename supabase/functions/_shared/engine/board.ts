import { blockedSequences, fillerLetters, languageTag, type Word, wordsOf } from "./dictionary.ts";
import { SeededRandom } from "./random.ts";

/** Igual a `BoardGenerator.VERSION`. */
export const GENERATOR_VERSION = 1;
const MAX_ATTEMPTS = 200;
const MAX_REPAIRS = 40;

export interface BoardSpec {
  readonly size: number;
  readonly wordCount: number;
  readonly minLength: number;
  readonly maxLength: number;
  readonly diagonal: boolean;
  readonly reversedPercent: number;
  readonly crossingPercent: number;
  readonly decoyPercent: number;
}

/** [linha, coluna] de cada passo, na ordem do enum `Direction` do Kotlin. */
const DIRECTIONS: readonly (readonly [number, number])[] = [
  [0, 1], [1, 0], [1, 1], [-1, 1], [0, -1], [-1, 0], [-1, -1], [1, -1],
];
type Direction = readonly [number, number];

const isDiagonal = ([dRow, dCol]: Direction) => dRow !== 0 && dCol !== 0;
const isReversed = (d: Direction) => DIRECTIONS.indexOf(d) >= 4;

/** Palavra na grade, no formato que vai para o banco. */
export interface PlacedWord extends Word {
  readonly row: number;
  readonly col: number;
  readonly dRow: number;
  readonly dCol: number;
}

export interface Board {
  readonly size: number;
  readonly rows: readonly string[];
  readonly words: readonly PlacedWord[];
}

interface Placement {
  readonly word: Word;
  readonly row: number;
  readonly col: number;
  readonly direction: Direction;
}

export function signature(spec: BoardSpec): string {
  return [
    spec.size, spec.wordCount, spec.minLength, spec.maxLength, spec.diagonal ? 1 : 0,
    spec.reversedPercent, spec.crossingPercent, spec.decoyPercent,
  ].join("-");
}

/** Porta de `BoardGenerator.generate`: consome o sorteio exatamente na mesma ordem. */
export function generateBoard(seed: string, spec: BoardSpec, themesId: string): Board {
  const pool = wordsOf(themesId).filter((w) =>
    w.letters.length >= spec.minLength && w.letters.length <= spec.maxLength
  );
  if (pool.length < spec.wordCount) throw new Error(`Palavras insuficientes em '${themesId}'`);
  const random = new SeededRandom(`v${GENERATOR_VERSION}|${languageTag}|${themesId}|${signature(spec)}|${seed}`);
  for (let attempt = 0; attempt < MAX_ATTEMPTS; attempt++) {
    const words = selectWords(pool, spec.wordCount, random);
    if (!words) continue;
    const grid: string[][] = Array.from({ length: spec.size }, () => Array(spec.size).fill(""));
    const placements = placeAll(words, grid, spec, random);
    if (!placements) continue;
    const board = fill(grid, placements, spec, random);
    if (board) return board;
  }
  throw new Error(`Sem tabuleiro válido após ${MAX_ATTEMPTS} tentativas`);
}

function selectWords(pool: readonly Word[], count: number, random: SeededRandom): Word[] | null {
  const chosen: Word[] = [];
  for (const candidate of random.shuffled(pool)) {
    if (!chosen.some((w) => conflicts(w.letters, candidate.letters))) chosen.push(candidate);
    if (chosen.length === count) return chosen;
  }
  return null;
}

const reverse = (text: string) => [...text].reverse().join("");

function conflicts(a: string, b: string): boolean {
  const [long, short] = a.length >= b.length ? [a, b] : [b, a];
  return long.includes(short) || long.includes(reverse(short));
}

function placeAll(words: Word[], grid: string[][], spec: BoardSpec, random: SeededRandom): Placement[] | null {
  const placements: Placement[] = [];
  for (const word of words.toSorted((a, b) => b.letters.length - a.letters.length)) {
    const placement = findPlace(word, grid, spec, random);
    if (!placement) return null;
    cellsOf(placement).forEach(([row, col], i) => (grid[row][col] = word.letters[i]));
    placements.push(placement);
  }
  return placements;
}

function findPlace(word: Word, grid: string[][], spec: BoardSpec, random: SeededRandom): Placement | null {
  const wantReversed = random.chance(spec.reversedPercent);
  const allowed = DIRECTIONS.filter((d) =>
    (spec.diagonal || !isDiagonal(d)) && (spec.reversedPercent > 0 || !isReversed(d))
  );
  const shuffled = random.shuffled(allowed);
  const preferCrossing = random.chance(spec.crossingPercent);
  const ordered = [
    ...shuffled.filter((d) => isReversed(d) === wantReversed),
    ...shuffled.filter((d) => isReversed(d) !== wantReversed),
  ];
  for (const direction of ordered) {
    const options = optionsFor(word, direction, grid);
    if (options.length === 0) continue;
    const crossing = preferCrossing ? options.filter((o) => o.shared > 0) : [];
    return random.pick(crossing.length > 0 ? crossing : options).placement;
  }
  return null;
}

function optionsFor(word: Word, direction: Direction, grid: string[][]) {
  const [dRow, dCol] = direction;
  const size = grid.length;
  const last = word.letters.length - 1;
  const inside = (n: number) => n >= 0 && n < size;
  const result: { placement: Placement; shared: number }[] = [];
  for (let row = 0; row < size; row++) {
    for (let col = 0; col < size; col++) {
      if (!inside(row + dRow * last) || !inside(col + dCol * last)) continue;
      let shared = 0;
      let fits = true;
      for (let i = 0; i <= last && fits; i++) {
        const current = grid[row + dRow * i][col + dCol * i];
        if (current === word.letters[i]) shared++;
        else if (current !== "") fits = false;
      }
      if (fits && shared <= last) result.push({ placement: { word, row, col, direction }, shared });
    }
  }
  return result;
}

type Cell = readonly [number, number];

function cellsOf({ word, row, col, direction: [dRow, dCol] }: Placement): Cell[] {
  return Array.from(word.letters, (_, i) => [row + dRow * i, col + dCol * i] as const);
}

function fill(grid: string[][], placements: Placement[], spec: BoardSpec, random: SeededRandom): Board | null {
  const size = spec.size;
  const key = ([row, col]: Cell) => row * size + col;
  const wordCells = placements.map((p) => new Set(cellsOf(p).map(key)));
  const fixed = new Set(wordCells.flatMap((cells) => [...cells]));
  const decoys = placements.map((p) => p.word.letters).join("");
  const letter = () => {
    const source = random.chance(spec.decoyPercent) ? decoys : fillerLetters;
    return source[random.nextInt(source.length)];
  };
  for (const row of grid) for (let col = 0; col < size; col++) if (row[col] === "") row[col] = letter();

  // O embaralhamento consome o sorteio, então precisa vir antes dos reparos, como no Kotlin.
  const order = random.shuffled(placements.map((_, i) => i));
  for (let repair = 0; repair < MAX_REPAIRS; repair++) {
    const issues: Cell[][] = [];
    for (const i of order) {
      const expected = wordCells[i];
      for (const cells of occurrences(grid, placements[i].word.letters)) {
        if (!cells.every((c) => expected.has(key(c)))) issues.push(cells);
      }
    }
    for (const sequence of blockedSequences) {
      for (const cells of occurrences(grid, sequence)) {
        // Dentro de uma palavra do tema a sequência é legítima.
        if (!wordCells.some((word) => cells.every((c) => word.has(key(c))))) issues.push(cells);
      }
    }
    if (issues.length === 0) {
      return {
        size,
        rows: grid.map((row) => row.join("")),
        words: order.map((i) => {
          const { word, row, col, direction: [dRow, dCol] } = placements[i];
          return { display: word.display, letters: word.letters, row, col, dRow, dCol };
        }),
      };
    }
    for (const cells of issues) {
      const free = cells.filter((c) => !fixed.has(key(c)));
      if (free.length === 0) return null;
      const [row, col] = random.pick(free);
      grid[row][col] = letter();
    }
  }
  return null;
}

/** Todas as posições em que o texto pode ser lido, nas oito direções. */
function occurrences(grid: string[][], letters: string): Cell[][] {
  const size = grid.length;
  const last = letters.length - 1;
  const found: Cell[][] = [];
  for (let row = 0; row < size; row++) {
    for (let col = 0; col < size; col++) {
      if (grid[row][col] !== letters[0]) continue;
      for (const [dRow, dCol] of DIRECTIONS) {
        const endRow = row + dRow * last;
        const endCol = col + dCol * last;
        if (endRow < 0 || endRow >= size || endCol < 0 || endCol >= size) continue;
        let i = 1;
        while (i <= last && grid[row + dRow * i][col + dCol * i] === letters[i]) i++;
        if (i > last) found.push(Array.from(letters, (_, n) => [row + dRow * n, col + dCol * n] as const));
      }
    }
  }
  return found;
}
