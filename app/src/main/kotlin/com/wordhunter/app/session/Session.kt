package com.wordhunter.app.session

import com.wordhunter.engine.board.BoardGenerator
import com.wordhunter.engine.board.BoardSpec
import com.wordhunter.engine.board.Difficulty
import com.wordhunter.engine.dictionary.ThemeSelection
import com.wordhunter.engine.game.GameState
import com.wordhunter.engine.game.GameStatus
import com.wordhunter.engine.progress.InfiniteLevels
import com.wordhunter.engine.progress.LevelPlan
import com.wordhunter.engine.progress.PlayerSkill
import java.util.UUID

/** O [id] vai para o banco: não mude depois do lançamento. */
enum class GameMode(val id: String) {
    CAMPAIGN("campanha"),
    CLASSIC("classico"),
    SURVIVAL("sobrevivencia"),
    ;

    companion object {
        fun fromId(id: String): GameMode? = entries.firstOrNull { it.id == id }
    }
}

enum class DifficultyChoice(val id: String) {
    EASY("facil"),
    NORMAL("normal"),
    HARD("dificil"),
    AUTO("automatico"),
    ;

    fun spec(skill: PlayerSkill): BoardSpec = when (this) {
        EASY -> Difficulty.EASY.spec
        NORMAL -> Difficulty.NORMAL.spec
        HARD -> Difficulty.HARD.spec
        AUTO -> skill.spec
    }

    companion object {
        fun fromId(id: String): DifficultyChoice? = entries.firstOrNull { it.id == id }
    }
}

/** Soma dos tabuleiros já vencidos na mesma partida; só a sobrevivência passa de um. */
data class RunTotals(
    val boards: Int = 0,
    val score: Int = 0,
    val wordsFound: Int = 0,
    val hints: Int = 0,
    val mistakes: Int = 0,
    val elapsedMs: Long = 0,
) {
    operator fun plus(game: GameState): RunTotals = RunTotals(
        boards = boards + if (game.status == GameStatus.COMPLETED) 1 else 0,
        score = score + game.score,
        wordsFound = wordsFound + game.found.size,
        hints = hints + game.hinted.size,
        mistakes = mistakes + game.mistakes,
        elapsedMs = elapsedMs + game.elapsedMs,
    )
}

/**
 * Uma partida do jogador, do início ao resultado.
 *
 * @property id identifica a partida no histórico e impede que ela seja registrada duas vezes.
 */
data class Session(
    val id: String,
    val mode: GameMode,
    val choice: DifficultyChoice?,
    val themes: ThemeSelection,
    val runSeed: String,
    val level: Int,
    val game: GameState,
    val previous: RunTotals = RunTotals(),
) {
    val totals: RunTotals get() = previous + game

    /** A partida acabou. Na sobrevivência, completar um tabuleiro só leva ao próximo. */
    val isFinished: Boolean
        get() = game.isOver && !(mode == GameMode.SURVIVAL && game.status == GameStatus.COMPLETED)
}

/** Monta partidas a partir das regras do motor. */
class SessionFactory(
    private val generator: BoardGenerator,
    private val newId: () -> String = { UUID.randomUUID().toString() },
) {
    fun campaign(level: Int): Session {
        val plan = InfiniteLevels.campaign(level)
        return Session(newId(), GameMode.CAMPAIGN, null, plan.themes, plan.seed, level, start(plan))
    }

    fun classic(choice: DifficultyChoice, themes: ThemeSelection, skill: PlayerSkill): Session {
        val id = newId()
        val plan = InfiniteLevels.classic(id, 1, choice.spec(skill), themes)
        return Session(id, GameMode.CLASSIC, choice, themes, id, 1, start(plan))
    }

    fun survival(themes: ThemeSelection): Session {
        val id = newId()
        val plan = InfiniteLevels.survival(id, 1, themes, carriedMs = 0)
        return Session(id, GameMode.SURVIVAL, null, themes, id, 1, start(plan))
    }

    /** Próximo tabuleiro da sobrevivência, levando o tempo que sobrou. */
    fun nextSurvivalBoard(session: Session): Session {
        require(session.mode == GameMode.SURVIVAL && session.game.status == GameStatus.COMPLETED)
        val level = session.level + 1
        val plan = InfiniteLevels.survival(session.runSeed, level, session.themes, session.game.timeLeftMs ?: 0)
        return session.copy(level = level, game = start(plan), previous = session.totals)
    }

    /** Recomeça: o mesmo tabuleiro na campanha e no clássico, uma partida nova na sobrevivência. */
    fun restart(session: Session): Session =
        if (session.mode == GameMode.SURVIVAL) {
            survival(session.themes)
        } else {
            session.copy(game = GameState(session.game.board, session.game.spec, session.game.time))
        }

    private fun start(plan: LevelPlan) = GameState(generator.generate(plan.seed, plan.spec, plan.themes), plan.spec, plan.time)
}
