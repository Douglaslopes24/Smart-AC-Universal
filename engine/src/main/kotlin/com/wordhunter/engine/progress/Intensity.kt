package com.wordhunter.engine.progress

import com.wordhunter.engine.board.BoardSpec

/**
 * Escala contínua de dificuldade, de 0 (6x6 simples) a 1000 (14x14 denso), usada pela
 * campanha, pelos modos infinitos e pelo modo Automático.
 */
public object Intensity {
    public const val MIN: Int = 0
    public const val MAX: Int = 1000

    private const val DIAGONALS_FROM = 200
    private const val REVERSED_FROM = 350

    public fun spec(intensity: Int): BoardSpec {
        val i = intensity.coerceIn(MIN, MAX)
        fun scale(from: Int, to: Int, start: Int = MIN): Int =
            if (i <= start) from else from + (to - from) * (i - start) / (MAX - start)
        return BoardSpec(
            size = scale(6, 14),
            wordCount = scale(5, 16),
            wordLengths = scale(3, 6)..scale(5, 10),
            allowDiagonal = i >= DIAGONALS_FROM,
            reversedPercent = scale(0, 50, REVERSED_FROM),
            crossingPercent = scale(20, 80),
            decoyPercent = scale(0, 60),
        )
    }
}
