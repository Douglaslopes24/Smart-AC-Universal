package com.wordhunter.engine.game

import com.wordhunter.engine.board.Board
import com.wordhunter.engine.board.BoardSpec
import com.wordhunter.engine.board.Cell
import com.wordhunter.engine.board.Placement

public enum class GameStatus { PLAYING, PAUSED, COMPLETED, TIME_UP, ABANDONED }

public data class FoundWord(
    val placement: Placement,
    /** Tempo de jogo, sem contar pausas, no momento em que a palavra foi achada. */
    val atMs: Long,
    val combo: Int,
    val hinted: Boolean,
    val points: Int,
)

/** Relógio da partida. Sem [limitMs], o tempo só conta para o bônus. */
public data class TimeRules(
    val limitMs: Long? = null,
    /** Tempo devolvido a cada palavra, usado no modo sobrevivência. */
    val bonusPerWordMs: Long = 0,
) {
    init {
        require(limitMs == null || limitMs > 0)
        require(bonusPerWordMs >= 0)
    }

    public companion object {
        public val UNLIMITED: TimeRules = TimeRules()
    }
}

/** Resposta a um traço do jogador na grade. */
public enum class SelectionOutcome { FOUND, ALREADY_FOUND, NOT_A_WORD, INVALID_LINE, IGNORED }

public data class SelectionResult(val state: GameState, val outcome: SelectionOutcome)

/**
 * Estado imutável de uma partida. Cada ação devolve um novo estado, o que permite salvar,
 * restaurar e refazer a partida no servidor. O tempo entra por [advance]; o motor nunca lê o
 * relógio do aparelho.
 */
public data class GameState(
    val board: Board,
    val spec: BoardSpec,
    val time: TimeRules = TimeRules.UNLIMITED,
    val status: GameStatus = GameStatus.PLAYING,
    val elapsedMs: Long = 0,
    val found: List<FoundWord> = emptyList(),
    /** Letras das palavras cuja primeira letra foi revelada. */
    val hinted: Set<String> = emptySet(),
    val mistakes: Int = 0,
    /** Um erro zera a sequência sem apagar o histórico de palavras. */
    val comboBroken: Boolean = false,
) {
    public val remainingWords: List<Placement>
        get() {
            val done = found.mapTo(HashSet()) { it.placement.word.letters }
            return board.placements.filter { it.word.letters !in done }
        }

    public val timeLeftMs: Long?
        get() = time.limitMs?.let { (it + found.size * time.bonusPerWordMs - elapsedMs).coerceAtLeast(0) }

    public val isOver: Boolean get() = status != GameStatus.PLAYING && status != GameStatus.PAUSED

    public val completionPoints: Int
        get() = if (status == GameStatus.COMPLETED) Scoring.completionPoints(spec, elapsedMs, hinted.size) else 0

    public val score: Int get() = found.sumOf { it.points } + completionPoints

    public val stars: Int
        get() = Scoring.stars(spec, status == GameStatus.COMPLETED, elapsedMs, hinted.size)

    /** Avança o relógio. Pausada ou encerrada, a partida não conta tempo. */
    public fun advance(deltaMs: Long): GameState {
        require(deltaMs >= 0) { "O tempo não volta: $deltaMs" }
        if (status != GameStatus.PLAYING) return this
        val left = timeLeftMs
        return if (left != null && deltaMs >= left) {
            copy(elapsedMs = elapsedMs + left, status = GameStatus.TIME_UP)
        } else {
            copy(elapsedMs = elapsedMs + deltaMs)
        }
    }

    public fun select(from: Cell, to: Cell): SelectionResult {
        if (status != GameStatus.PLAYING) return SelectionResult(this, SelectionOutcome.IGNORED)
        // Um toque simples não é um palpite, então não conta como erro.
        if (from == to || board.line(from, to) == null) return SelectionResult(this, SelectionOutcome.INVALID_LINE)
        val placement = board.placementBetween(from, to)
            ?: return SelectionResult(copy(mistakes = mistakes + 1, comboBroken = true), SelectionOutcome.NOT_A_WORD)
        if (found.any { it.placement == placement }) return SelectionResult(this, SelectionOutcome.ALREADY_FOUND)

        val previous = found.lastOrNull()
        val keepsCombo = previous != null && !comboBroken && elapsedMs - previous.atMs <= Scoring.COMBO_WINDOW_MS
        val combo = if (keepsCombo) previous.combo + 1 else 0
        val wasHinted = placement.word.letters in hinted
        val word = FoundWord(
            placement, elapsedMs, combo, wasHinted, Scoring.wordPoints(placement, spec, combo, wasHinted),
        )
        val next = copy(
            found = found + word,
            comboBroken = false,
            status = if (found.size + 1 == board.placements.size) GameStatus.COMPLETED else status,
        )
        return SelectionResult(next, SelectionOutcome.FOUND)
    }

    /** Próxima palavra a revelar, ou `null` quando todas as restantes já têm dica. */
    public fun nextHint(): Placement? =
        if (status == GameStatus.PLAYING) remainingWords.firstOrNull { it.word.letters !in hinted } else null

    /** Revela a primeira letra de uma palavra. Ela passa a valer metade dos pontos. */
    public fun hint(): GameState = nextHint()?.let { copy(hinted = hinted + it.word.letters) } ?: this

    public fun pause(): GameState = if (status == GameStatus.PLAYING) copy(status = GameStatus.PAUSED) else this

    public fun resume(): GameState = if (status == GameStatus.PAUSED) copy(status = GameStatus.PLAYING) else this

    public fun abandon(): GameState = if (isOver) this else copy(status = GameStatus.ABANDONED)
}
