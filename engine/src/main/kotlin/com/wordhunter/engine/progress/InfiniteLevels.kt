package com.wordhunter.engine.progress

import com.wordhunter.engine.board.BoardSpec
import com.wordhunter.engine.dictionary.Theme
import com.wordhunter.engine.dictionary.ThemeSelection
import com.wordhunter.engine.game.TimeRules
import com.wordhunter.engine.util.SeededRandom

/** Tudo o que é preciso para montar um nível. O mesmo número gera sempre o mesmo nível. */
public data class LevelPlan(
    val number: Int,
    val seed: String,
    val spec: BoardSpec,
    val themes: ThemeSelection,
    val time: TimeRules = TimeRules.UNLIMITED,
)

/** Níveis sem fim da campanha e dos modos infinitos, calculados a partir do número. */
public object InfiniteLevels {
    private const val MIXED_EVERY = 10
    private const val BREATHER_EVERY = 5

    /** Campanha: a dificuldade cresce rápido no início e se aproxima do máximo sem saltos. */
    public fun campaign(number: Int): LevelPlan {
        require(number >= 1)
        val themes = if (number % MIXED_EVERY == 0) ThemeSelection.All else ThemeSelection.of(campaignTheme(number))
        return LevelPlan(number, "campanha-$number", Intensity.spec(campaignIntensity(number)), themes)
    }

    public fun campaignIntensity(number: Int): Int {
        val climb = (Intensity.MAX.toLong() * (number - 1) / (number + 39)).toInt()
        // Um nível de respiro a cada cinco, um pouco mais leve que os vizinhos.
        return if (number % BREATHER_EVERY == 0) climb * 85 / 100 else climb
    }

    /** Percorre todos os temas antes de repetir, em uma ordem diferente a cada volta. */
    private fun campaignTheme(number: Int): Theme {
        val themed = number - 1 - number / MIXED_EVERY
        val cycle = themed / Theme.entries.size
        return SeededRandom("campanha-temas-$cycle").shuffled(Theme.entries)[themed % Theme.entries.size]
    }

    /**
     * Infinito clássico: o jogador escolhe os temas e a dificuldade; cada partida tem a própria
     * [runSeed], então duas partidas nunca repetem os tabuleiros.
     */
    public fun classic(runSeed: String, number: Int, spec: BoardSpec, themes: ThemeSelection): LevelPlan {
        require(number >= 1)
        return LevelPlan(number, "classico-$runSeed-$number", spec, themes)
    }

    /**
     * Infinito sobrevivência: a dificuldade sobe a cada tabuleiro e o relógio aperta.
     *
     * @param carriedMs tempo que sobrou do tabuleiro anterior.
     */
    public fun survival(runSeed: String, number: Int, themes: ThemeSelection, carriedMs: Long): LevelPlan {
        require(number >= 1 && carriedMs >= 0)
        val spec = Intensity.spec((number - 1) * 45)
        val bonusPerWord = (spec.size * 1_000L * (100 - minOf(number, 20) * 2) / 100)
        val start = if (number == 1) SURVIVAL_START_MS else SURVIVAL_BOARD_BONUS_MS
        return LevelPlan(
            number, "sobrevivencia-$runSeed-$number", spec, themes, TimeRules(carriedMs + start, bonusPerWord),
        )
    }

    private const val SURVIVAL_START_MS = 60_000L
    private const val SURVIVAL_BOARD_BONUS_MS = 15_000L
}
