import { FILLER_WEIGHTS, BLOCKED, LANGUAGE, WORDS } from "./dictionary.pt-BR.ts";

/** Na ordem do enum `Theme` do Kotlin, que define o identificador das combinações. */
export const THEMES = [
  "animais", "frutas", "paises", "cidades", "tecnologia", "esportes", "filmes", "series", "natureza",
  "profissoes", "alimentos", "veiculos", "corpo-humano", "historia", "ciencia", "jogos", "musica", "objetos",
] as const;
export type Theme = (typeof THEMES)[number];

export interface Word {
  readonly display: string;
  readonly letters: string;
}

export const languageTag = LANGUAGE;
export const blockedSequences: readonly string[] = BLOCKED;
export const fillerLetters = FILLER_WEIGHTS.map(([letter, weight]) => letter.repeat(weight)).join("");

/** Remove acentos, espaços, hífens, apóstrofos e pontos, e passa para maiúsculas. */
export function normalize(text: string): string {
  return text.normalize("NFD").replace(/\p{Mn}+/gu, "").replace(/[\s\-'’.]/g, "").toUpperCase();
}

/** Forma canônica de uma seleção de temas, ou `null` se algum não existir. */
export function canonicalThemes(id: string): string | null {
  if (id === "todos") return id;
  const chosen = new Set(id.split("+"));
  const known = THEMES.filter((theme) => chosen.has(theme));
  return known.length === chosen.size ? known.join("+") : null;
}

const cache = new Map<string, readonly Word[]>();

/** Palavras da seleção sem repetição e em ordem canônica, porque a ordem alimenta o sorteio. */
export function wordsOf(themesId: string): readonly Word[] {
  const cached = cache.get(themesId);
  if (cached) return cached;
  const themes = themesId === "todos" ? THEMES : (themesId.split("+") as Theme[]);
  const unique = new Map<string, Word>();
  for (const theme of themes) {
    for (const display of WORDS[theme]) {
      const letters = normalize(display);
      if (!unique.has(letters)) unique.set(letters, { display, letters });
    }
  }
  const words = [...unique.values()].sort((a, b) => (a.letters < b.letters ? -1 : 1));
  // As combinações são muitas: guarda só os casos repetidos.
  if (themes.length === 1 || themesId === "todos") cache.set(themesId, words);
  return words;
}
