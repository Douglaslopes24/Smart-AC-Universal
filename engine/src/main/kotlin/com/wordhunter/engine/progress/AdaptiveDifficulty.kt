package com.wordhunter.engine.progress

import com.wordhunter.engine.board.BoardSpec
import com.wordhunter.engine.game.GameState
import com.wordhunter.engine.game.GameStatus
import com.wordhunter.engine.game.Scoring

/**
 * Habilidade estimada do jogador no modo Automático.
 *
 * @property rating posição na escala de [Intensity].
 * @property recent últimos desempenhos (0 a 100), do mais antigo ao mais novo.
 */
public data class PlayerSkill(val rating: Int = INITIAL_RATING, val recent: List<Int> = emptyList()) {
    init {
        require(rating in Intensity.MIN..Intensity.MAX)
        require(recent.size <= AdaptiveDifficulty.WINDOW && recent.all { it in 0..100 })
    }

    public val spec: BoardSpec get() = Intensity.spec(rating)

    public companion object {
        public const val INITIAL_RATING: Int = 150
    }
}

/**
 * Modo Automático: mede o desempenho, faz a média das últimas partidas e move a dificuldade
 * aos poucos. [MAX_STEP] garante que a grade cresça no máximo uma linha por partida.
 */
public object AdaptiveDifficulty {
    public const val WINDOW: Int = 5
    public const val MAX_STEP: Int = 40

    /** Desempenho em que o jogo está desafiador sem frustrar: aqui a dificuldade não muda. */
    private const val TARGET = 70

    /** Nota de 0 a 100: palavras achadas valem 60 e rapidez 40; dicas e erros descontam. */
    public fun performance(game: GameState): Int {
        val total = game.board.placements.size
        val completion = 60 * game.found.size / total
        val speed = if (game.status == GameStatus.COMPLETED) {
            // Metade do tempo de referência ou menos vale a nota cheia.
            (40 * Scoring.parMs(game.spec) / (2 * game.elapsedMs.coerceAtLeast(1))).coerceAtMost(40).toInt()
        } else {
            0
        }
        val penalty = game.hinted.size * 8 + game.mistakes.coerceAtMost(10) * 2
        return (completion + speed - penalty).coerceIn(0, 100)
    }

    /**
     * Atualiza a habilidade ao fim de uma partida. Desistir logo no começo, sem achar nada, não
     * diz nada sobre a habilidade e é ignorado.
     */
    public fun update(skill: PlayerSkill, game: GameState): PlayerSkill {
        require(game.isOver) { "A partida ainda não terminou" }
        if (game.status == GameStatus.ABANDONED && game.found.isEmpty()) return skill
        val recent = (skill.recent + performance(game)).takeLast(WINDOW)
        // Partidas recentes pesam mais: 1, 2, 3...
        val weights = recent.indices.sumOf { it + 1 }
        val average = recent.foldIndexed(0) { i, sum, p -> sum + p * (i + 1) } / weights
        val step = ((average - TARGET) * 3 / 2).coerceIn(-MAX_STEP, MAX_STEP)
        return PlayerSkill((skill.rating + step).coerceIn(Intensity.MIN, Intensity.MAX), recent)
    }
}
