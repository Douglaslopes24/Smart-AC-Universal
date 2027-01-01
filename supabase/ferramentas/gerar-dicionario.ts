/**
 * Converte os dicionários do motor (a fonte única) para o módulo usado pelas funções.
 * Rode com `npm run dicionario` sempre que mudar um arquivo de palavras.
 */
import { type Theme, THEMES } from "../functions/_shared/engine/dictionary.ts";

const SOURCE = new URL("../../engine/src/main/resources/dictionary/pt-BR/", import.meta.url);
const TARGET = new URL("../functions/_shared/engine/dictionary.pt-BR.ts", import.meta.url);

function lines(file: string): string[] {
  return Deno.readTextFileSync(new URL(file, SOURCE)).split(/\r?\n/)
    .map((line) => line.split("#")[0].trim()).filter((line) => line !== "");
}

export function dictionaryModule(): string {
  const words = THEMES.map((theme) => {
    const all = lines(`${theme}.txt`).flatMap((l) => l.split(",")).map((w) => w.trim()).filter((w) => w !== "");
    return `  ${JSON.stringify(theme)}: ${JSON.stringify(all.join(","))}.split(","),`;
  });
  const weights = lines("_letras.txt").map((l) => l.split(/\s+/)).map(([letter, n]) => [letter, Number(n)]);
  return [
    "// Gerado por `npm run dicionario` a partir de engine/src/main/resources/dictionary. Não edite.",
    'import type { Theme } from "./dictionary.ts";',
    "",
    'export const LANGUAGE = "pt-BR";',
    `export const FILLER_WEIGHTS: readonly (readonly [string, number])[] = ${JSON.stringify(weights)};`,
    `export const BLOCKED: readonly string[] = ${JSON.stringify(lines("_bloqueadas.txt"))};`,
    "export const WORDS: Readonly<Record<Theme, readonly string[]>> = {",
    ...words,
    "};",
    "",
  ].join("\n");
}

if (import.meta.main) {
  Deno.writeTextFileSync(TARGET, dictionaryModule());
  const total = THEMES.reduce((sum: number, theme: Theme) => sum + lines(`${theme}.txt`).join(",").split(",").length, 0);
  console.log(`Dicionário gerado com ${total} palavras.`);
}
