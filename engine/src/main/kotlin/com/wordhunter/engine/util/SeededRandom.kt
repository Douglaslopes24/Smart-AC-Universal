package com.wordhunter.engine.util

/**
 * Gerador pseudoaleatório determinístico (sfc32 semeado por FNV-1a + splitmix32).
 *
 * `kotlin.random.Random` não garante a mesma sequência entre versões da biblioteca, e o
 * desafio diário exige o mesmo tabuleiro em todos os aparelhos e no servidor. Aqui só há
 * operações de 32 bits, reproduzíveis em qualquer linguagem. Mudar este arquivo muda todos
 * os tabuleiros já publicados: veja [com.wordhunter.engine.board.BoardGenerator.VERSION].
 */
public class SeededRandom(seed: String) {
    private var a: Int
    private var b: Int
    private var c: Int
    private var counter: Int = 1

    init {
        var state = fnv1a(seed)
        fun next(): Int {
            state += 0x9E3779B9.toInt()
            var z = state
            z = (z xor (z ushr 16)) * 0x21F0AAAD
            z = (z xor (z ushr 15)) * 0x735A2D97
            return z xor (z ushr 15)
        }
        a = next()
        b = next()
        c = next()
        repeat(WARM_UP_ROUNDS) { nextBits() }
    }

    public fun nextBits(): Int {
        val result = a + b + counter
        counter++
        a = b xor (b ushr 9)
        b = c + (c shl 3)
        c = ((c shl 21) or (c ushr 11)) + result
        return result
    }

    /** Inteiro uniforme em `0 until bound`, sem viés de módulo. */
    public fun nextInt(bound: Int): Int {
        require(bound > 0) { "bound deve ser positivo: $bound" }
        val unsignedBound = bound.toUInt()
        val threshold = (0u - unsignedBound) % unsignedBound
        while (true) {
            val bits = nextBits().toUInt()
            if (bits >= threshold) return (bits % unsignedBound).toInt()
        }
    }

    public fun chance(percent: Int): Boolean = nextInt(100) < percent

    public fun <T> pick(items: List<T>): T = items[nextInt(items.size)]

    public fun <T> shuffled(items: List<T>): List<T> {
        val result = items.toMutableList()
        for (i in result.lastIndex downTo 1) {
            val j = nextInt(i + 1)
            val tmp = result[i]
            result[i] = result[j]
            result[j] = tmp
        }
        return result
    }

    private companion object {
        const val WARM_UP_ROUNDS = 12

        fun fnv1a(text: String): Int {
            var hash = 0x811C9DC5.toInt()
            for (byte in text.encodeToByteArray()) {
                hash = (hash xor (byte.toInt() and 0xFF)) * 0x01000193
            }
            return hash
        }
    }
}
