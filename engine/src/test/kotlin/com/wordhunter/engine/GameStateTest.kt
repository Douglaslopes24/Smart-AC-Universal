package com.wordhunter.engine

import com.wordhunter.engine.board.Board
import com.wordhunter.engine.board.BoardSpec
import com.wordhunter.engine.board.Cell
import com.wordhunter.engine.board.Direction
import com.wordhunter.engine.board.Placement
import com.wordhunter.engine.dictionary.Word
import com.wordhunter.engine.game.GameState
import com.wordhunter.engine.game.GameStatus
import com.wordhunter.engine.game.Scoring
import com.wordhunter.engine.game.SelectionOutcome
import com.wordhunter.engine.game.TimeRules
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertSame

class GameStateTest {
    private val gato = Placement(Word.of("Gato"), Cell(0, 0), Direction.EAST)
    private val sapo = Placement(Word.of("Sapo"), Cell(5, 5), Direction.WEST)
    private val spec = BoardSpec(6, 2, 3..5, false, 0, 0, 0)
    private val board = Board("t", listOf("GATOXX", "XXXXXX", "XXXXXX", "XXXXXX", "XXXXXX", "XXOPAS"), listOf(gato, sapo))
    private val game = GameState(board, spec)

    @Test
    fun `acha a palavra nos dois sentidos`() {
        assertEquals(SelectionOutcome.FOUND, game.select(gato.start, gato.end).outcome)
        assertEquals(SelectionOutcome.FOUND, game.select(gato.end, gato.start).outcome)
    }

    @Test
    fun `so um pedaco da palavra nao vale e conta como erro`() {
        val result = game.select(Cell(0, 0), Cell(0, 2))
        assertEquals(SelectionOutcome.NOT_A_WORD, result.outcome)
        assertEquals(1, result.state.mistakes)
        assertEquals(0, result.state.score)
    }

    @Test
    fun `linha torta fora da grade ou toque simples nao contam como erro`() {
        for ((from, to) in listOf(Cell(0, 0) to Cell(1, 2), Cell(0, 0) to Cell(0, 9), Cell(1, 1) to Cell(1, 1))) {
            val result = game.select(from, to)
            assertEquals(SelectionOutcome.INVALID_LINE, result.outcome)
            assertSame(game, result.state)
        }
    }

    @Test
    fun `palavra repetida nao pontua de novo`() {
        val once = game.select(gato.start, gato.end).state
        val twice = once.select(gato.start, gato.end)
        assertEquals(SelectionOutcome.ALREADY_FOUND, twice.outcome)
        assertEquals(once.score, twice.state.score)
    }

    @Test
    fun `achar todas completa a partida e trava novas jogadas`() {
        val done = game.select(gato.start, gato.end).state.select(sapo.start, sapo.end).state
        assertEquals(GameStatus.COMPLETED, done.status)
        assertEquals(emptyList(), done.remainingWords)
        assertEquals(3, done.stars)
        assertEquals(SelectionOutcome.IGNORED, done.select(gato.start, gato.end).outcome)
        assertSame(done, done.advance(5_000))
    }

    @Test
    fun `pontuacao soma letras bonus de direcao sequencia e conclusao`() {
        val done = game.advance(1_000).select(gato.start, gato.end).state
            .advance(3_000).select(sapo.start, sapo.end).state
        // GATO: 4 letras = 40. SAPO: 40 com +25% (invertida) e +10% (sequência) = 54.
        assertEquals(listOf(40, 54), done.found.map { it.points })
        // Referência de 24 s, gastou 4 s: 20 s x 2 + 100 sem dicas.
        assertEquals(140, done.completionPoints)
        assertEquals(234, done.score)
    }

    @Test
    fun `sequencia se perde por demora ou por erro`() {
        val first = game.select(gato.start, gato.end).state
        assertEquals(1, first.advance(Scoring.COMBO_WINDOW_MS).select(sapo.start, sapo.end).state.found.last().combo)
        assertEquals(0, first.advance(Scoring.COMBO_WINDOW_MS + 1).select(sapo.start, sapo.end).state.found.last().combo)
        val afterMistake = first.select(Cell(1, 0), Cell(1, 3)).state
        assertEquals(0, afterMistake.select(sapo.start, sapo.end).state.found.last().combo)
    }

    @Test
    fun `dica vale metade dos pontos e tira o bonus`() {
        val hinted = game.hint()
        assertEquals(setOf("GATO"), hinted.hinted)
        assertEquals(20, hinted.select(gato.start, gato.end).state.score)
        val allHinted = hinted.hint()
        assertNull(allHinted.nextHint())
        assertSame(allHinted, allHinted.hint())
        val done = allHinted.select(gato.start, gato.end).state.select(sapo.start, sapo.end).state
        assertEquals(48, done.completionPoints)
        assertEquals(2, done.stars)
    }

    @Test
    fun `pausa congela o relogio e bloqueia a grade`() {
        val paused = game.advance(2_000).pause()
        assertEquals(2_000, paused.advance(60_000).elapsedMs)
        assertEquals(SelectionOutcome.IGNORED, paused.select(gato.start, gato.end).outcome)
        assertEquals(GameStatus.PLAYING, paused.resume().status)
    }

    @Test
    fun `tempo acaba exatamente no limite e palavra devolve tempo`() {
        val timed = game.copy(time = TimeRules(limitMs = 10_000, bonusPerWordMs = 5_000))
        assertEquals(1, timed.advance(9_999).timeLeftMs)
        val over = timed.advance(50_000)
        assertEquals(GameStatus.TIME_UP, over.status)
        assertEquals(10_000, over.elapsedMs)
        assertEquals(0, over.stars)
        assertEquals(6_000, timed.advance(9_000).select(gato.start, gato.end).state.timeLeftMs)
    }

    @Test
    fun `abandonar encerra sem bonus de conclusao`() {
        val left = game.select(gato.start, gato.end).state.abandon()
        assertEquals(GameStatus.ABANDONED, left.status)
        assertEquals(40, left.score)
        assertThrows<IllegalArgumentException> { game.advance(-1) }
    }

    @Test
    fun `traco torto se ajusta a direcao mais proxima e fica na grade`() {
        val from = Cell(2, 2)
        assertEquals(Cell(2, 5), board.snap(from, Cell(3, 5)))
        assertEquals(Cell(5, 5), board.snap(from, Cell(4, 5)))
        assertEquals(Cell(0, 2), board.snap(from, Cell(0, 2)))
        assertEquals(Cell(0, 4), board.snap(from, Cell(0, 5)))
        assertEquals(from, board.snap(from, from))
        for (r in 0..5) for (c in 0..5) for (tr in 0..5) for (tc in 0..5) {
            val end = board.snap(Cell(r, c), Cell(tr, tc))
            assertEquals(true, board.line(Cell(r, c), end) != null, "($r,$c) -> ($tr,$tc) = $end")
        }
    }
}
