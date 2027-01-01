/**
 * Porta de `SeededRandom.kt`: a mesma seed dá a mesma sequência no aplicativo e aqui.
 * Não mude sem mudar o Kotlin junto; `contract/boards.json` confere os dois.
 */
export class SeededRandom {
  #a: number;
  #b: number;
  #c: number;
  #counter = 1;

  constructor(seed: string) {
    let state = fnv1a(seed);
    const next = () => {
      state = (state + 0x9e3779b9) | 0;
      let z = state;
      z = Math.imul(z ^ (z >>> 16), 0x21f0aaad);
      z = Math.imul(z ^ (z >>> 15), 0x735a2d97);
      return z ^ (z >>> 15);
    };
    this.#a = next();
    this.#b = next();
    this.#c = next();
    for (let i = 0; i < 12; i++) this.nextBits();
  }

  /** Próximos 32 bits, como inteiro sem sinal. */
  nextBits(): number {
    const result = (this.#a + this.#b + this.#counter) | 0;
    this.#counter = (this.#counter + 1) | 0;
    this.#a = this.#b ^ (this.#b >>> 9);
    this.#b = (this.#c + (this.#c << 3)) | 0;
    this.#c = (((this.#c << 21) | (this.#c >>> 11)) + result) | 0;
    return result >>> 0;
  }

  /** Inteiro uniforme em `0 until bound`, sem viés de módulo. */
  nextInt(bound: number): number {
    if (!(bound > 0)) throw new RangeError(`bound deve ser positivo: ${bound}`);
    const threshold = (2 ** 32 - bound) % bound;
    while (true) {
      const bits = this.nextBits();
      if (bits >= threshold) return bits % bound;
    }
  }

  chance(percent: number): boolean {
    return this.nextInt(100) < percent;
  }

  pick<T>(items: readonly T[]): T {
    return items[this.nextInt(items.length)];
  }

  shuffled<T>(items: readonly T[]): T[] {
    const result = [...items];
    for (let i = result.length - 1; i > 0; i--) {
      const j = this.nextInt(i + 1);
      [result[i], result[j]] = [result[j], result[i]];
    }
    return result;
  }
}

function fnv1a(text: string): number {
  let hash = 0x811c9dc5 | 0;
  for (const byte of new TextEncoder().encode(text)) hash = Math.imul(hash ^ byte, 0x01000193);
  return hash;
}
