/** O gerador em TypeScript precisa produzir os mesmos tabuleiros que o motor em Kotlin. */
import { assertEquals } from "@std/assert";
import { type BoardSpec, generateBoard, GENERATOR_VERSION, signature } from "../functions/_shared/engine/board.ts";
import { canonicalThemes, normalize } from "../functions/_shared/engine/dictionary.ts";
import { campaignLevel, DIFFICULTIES, intensitySpec, survivalLevel } from "../functions/_shared/engine/levels.ts";
import { dictionaryModule } from "../ferramentas/gerar-dicionario.ts";

const CASES = JSON.parse(Deno.readTextFileSync(new URL("../../contract/boards.json", import.meta.url)));

function specFrom(text: string): BoardSpec {
  const [size, wordCount, minLength, maxLength, diagonal, reversedPercent, crossingPercent, decoyPercent] = text
    .split("-").map(Number);
  return { size, wordCount, minLength, maxLength, diagonal: diagonal === 1, reversedPercent, crossingPercent, decoyPercent };
}

Deno.test("gera os mesmos tabuleiros que o motor do aplicativo", () => {
  for (const c of CASES) {
    const board = generateBoard(c.seed, specFrom(c.spec), c.themes);
    assertEquals({ rows: board.rows.join("/"), words: board.words }, { rows: c.rows, words: c.words }, c.seed);
  }
});

Deno.test("níveis, escala e dificuldades iguais aos do aplicativo", () => {
  let checked = 0;
  for (const c of CASES) {
    if (c.campaign) {
      const plan = campaignLevel(c.campaign);
      assertEquals([plan.seed, signature(plan.spec), plan.themes], [c.seed, c.spec, c.themes]);
    } else if (c.survival) {
      const plan = survivalLevel("abc", c.survival, "todos");
      assertEquals(
        [plan.seed, signature(plan.spec), plan.startMs, plan.bonusPerWordMs],
        [c.seed, c.spec, c.limitMs, c.bonusMs],
      );
    } else if (c.intensity !== undefined) {
      assertEquals(signature(intensitySpec(c.intensity)), c.spec);
    } else {
      assertEquals(Object.values(DIFFICULTIES).map(signature).includes(c.spec), true);
    }
    checked++;
  }
  assertEquals(checked, CASES.length);
});

Deno.test("a versão do gerador é a do aplicativo", () => {
  const kotlin = Deno.readTextFileSync(
    new URL("../../engine/src/main/kotlin/com/wordhunter/engine/board/BoardGenerator.kt", import.meta.url),
  );
  assertEquals(kotlin.match(/const val VERSION: Int = (\d+)/)?.[1], String(GENERATOR_VERSION));
});

Deno.test("o dicionário das funções está em dia com o do motor", () => {
  const current = Deno.readTextFileSync(new URL("../functions/_shared/engine/dictionary.pt-BR.ts", import.meta.url));
  assertEquals(current, dictionaryModule(), "Rode `npm run dicionario` na pasta supabase");
});

Deno.test("temas e palavras são normalizados como no aplicativo", () => {
  assertEquals(canonicalThemes("musica+animais"), "animais+musica");
  assertEquals(canonicalThemes("todos"), "todos");
  assertEquals(canonicalThemes("animais+inexistente"), null);
  assertEquals(canonicalThemes("constructor"), null);
  assertEquals(canonicalThemes(""), null);
  assertEquals(normalize("Guarda-chuva d’água"), "GUARDACHUVADAGUA");
});
