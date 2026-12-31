package com.wordhunter.engine.game

import com.wordhunter.engine.board.BoardSpec
import com.wordhunter.engine.board.Placement

/**
 * Pontuação só com números inteiros, para o servidor poder refazer a conta e chegar
 * exatamente ao mesmo valor.
 */
public object Scoring {
    /** Achar a próxima palavra dentro deste tempo mantém a sequência. */
    public const val COMBO_WINDOW_MS: Long = 10_000

    private const val POINTS_PER_LETTER = 10
    private const val DIAGONAL_BONUS = 25
    private const val REVERSED_BONUS = 25
    private const val COMBO_STEP = 10
    private const val MAX_COMBO_BONUS = 50
    private const val POINTS_PER_SECOND_LEFT = 2
    private const val NO_HELP_BONUS = 100

    /** 6x6 vale 100%, 9x9 vale 150%, 12x12 vale 200%. */
    public fun sizePercent(spec: BoardSpec): Int = 100 + (spec.size - 6) * 100 / 6

    /** Tempo de referência do tabuleiro: abaixo dele há bônus. */
    public fun parMs(spec: BoardSpec): Long = spec.wordCount * spec.size * 2_000L

    /** @param combo quantas palavras seguidas vieram antes desta dentro da janela. */
    public fun wordPoints(placement: Placement, spec: BoardSpec, combo: Int, hinted: Boolean): Int {
        var percent = 100
        if (placement.direction.isDiagonal) percent += DIAGONAL_BONUS
        if (placement.direction.isReversed) percent += REVERSED_BONUS
        percent += minOf(combo * COMBO_STEP, MAX_COMBO_BONUS)
        val points = placement.word.length * POINTS_PER_LETTER * percent / 100 * sizePercent(spec) / 100
        return if (hinted) points / 2 else points
    }

    /** Bônus por completar o tabuleiro: tempo que sobrou e, se for o caso, jogo sem dicas. */
    public fun completionPoints(spec: BoardSpec, elapsedMs: Long, hintsUsed: Int): Int {
        val secondsLeft = ((parMs(spec) - elapsedMs) / 1000).coerceAtLeast(0).toInt()
        val base = secondsLeft * POINTS_PER_SECOND_LEFT + if (hintsUsed == 0) NO_HELP_BONUS else 0
        return base * sizePercent(spec) / 100
    }

    /** De 0 (não completou) a 3 estrelas. */
    public fun stars(spec: BoardSpec, completed: Boolean, elapsedMs: Long, hintsUsed: Int): Int = when {
        !completed -> 0
        elapsedMs <= parMs(spec) && hintsUsed == 0 -> 3
        elapsedMs <= parMs(spec) * 2 && hintsUsed <= 2 -> 2
        else -> 1
    }
}
