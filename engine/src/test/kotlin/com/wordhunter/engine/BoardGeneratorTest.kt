package com.wordhunter.engine

import com.wordhunter.engine.board.Board
import com.wordhunter.engine.board.BoardGenerationException
import com.wordhunter.engine.board.BoardGenerator
import com.wordhunter.engine.board.BoardIssue
import com.wordhunter.engine.board.BoardSpec
import com.wordhunter.engine.board.BoardValidator
import com.wordhunter.engine.board.Cell
import com.wordhunter.engine.board.Difficulty
import com.wordhunter.engine.board.Direction
import com.wordhunter.engine.board.Placement
import com.wordhunter.engine.dictionary.LanguagePacks
import com.wordhunter.engine.dictionary.Theme
import com.wordhunter.engine.dictionary.ThemeSelection
import com.wordhunter.engine.dictionary.Word
import com.wordhunter.engine.progress.InfiniteLevels
import com.wordhunter.engine.progress.Intensity
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows
import org.junit.jupiter.params.ParameterizedTest
import org.junit.jupiter.params.provider.EnumSource
import java.util.stream.IntStream
import kotlin.test.assertEquals
import kotlin.test.assertIs
import kotlin.test.assertNotEquals
import kotlin.test.assertTrue

class BoardGeneratorTest {
    private val pack = LanguagePacks.load()
    private val generator = BoardGenerator(pack)

    private fun assertPlayable(board: Board, spec: BoardSpec) {
        assertEquals(emptyList(), BoardValidator.validate(board, pack.blockedSequences), "seed ${board.seed}")
        assertEquals(spec.size, board.size)
        assertEquals(spec.wordCount, board.placements.size)
        assertEquals(spec.wordCount, board.words.distinct().size)
        assertTrue(board.words.all { it.length in spec.wordLengths })
        assertTrue(board.placements.all { it.direction in spec.directions })
        // Achável de verdade: ler as células entre as pontas devolve a palavra.
        for (p in board.placements) {
            val traced = board.line(p.start, p.end)!!.map { board[it] }.joinToString("")
            assertEquals(p.word.letters, traced)
            assertEquals(p, board.placementBetween(p.start, p.end))
            assertEquals(p, board.placementBetween(p.end, p.start))
        }
    }

    @ParameterizedTest
    @EnumSource(Difficulty::class)
    fun `todo tema gera tabuleiros validos em cada dificuldade`(difficulty: Difficulty) {
        val selections = Theme.entries.map { ThemeSelection.of(it) } + ThemeSelection.All
        val jobs = selections.flatMap { s -> (1..40).map { s to it } }
        IntStream.range(0, jobs.size).parallel().forEach { i ->
            val (themes, n) = jobs[i]
            assertPlayable(generator.generate("teste-$n", difficulty.spec, themes), difficulty.spec)
        }
    }

    @Test
    fun `primeiros 1000 niveis da campanha existem e sao validos`() {
        IntStream.rangeClosed(1, 1000).parallel().forEach { n ->
            val level = InfiniteLevels.campaign(n)
            assertPlayable(generator.generate(level.seed, level.spec, level.themes), level.spec)
        }
    }

    @Test
    fun `intensidade maxima funciona em todos os temas`() {
        val spec = Intensity.spec(Intensity.MAX)
        Theme.entries.parallelStream().forEach { theme ->
            repeat(15) { assertPlayable(generator.generate("max-$it", spec, ThemeSelection.of(theme)), spec) }
        }
    }

    @Test
    fun `mesma seed gera o mesmo tabuleiro e seeds diferentes nao`() {
        val themes = ThemeSelection.of(Theme.ANIMALS)
        fun board(seed: String) = BoardGenerator(LanguagePacks.load()).generate(seed, Difficulty.HARD.spec, themes)
        assertEquals(board("diaria"), board("diaria"))
        assertNotEquals(board("diaria").rows, board("outra").rows)
    }

    @Test
    fun `normal tem invertidas ocasionais e dificil tem muitas`() {
        fun reversedPercent(d: Difficulty): Int {
            val placements = (1..150).flatMap { generator.generate("inv-$it", d.spec, ThemeSelection.All).placements }
            return placements.count { it.direction.isReversed } * 100 / placements.size
        }
        assertEquals(0, reversedPercent(Difficulty.EASY))
        assertTrue(reversedPercent(Difficulty.NORMAL) in 8..25)
        assertTrue(reversedPercent(Difficulty.HARD) in 40..60)
    }

    @Test
    fun `dificil usa as oito direcoes`() {
        val used = (1..60).flatMap { generator.generate("dir-$it", Difficulty.HARD.spec, ThemeSelection.All).placements }
            .groupingBy { it.direction }.eachCount()
        assertEquals(Direction.entries.toSet(), used.keys)
        assertTrue(used.values.min() * 4 > used.values.max(), "Direções desequilibradas: $used")
    }

    @Test
    fun `tema sem palavras suficientes falha em vez de gerar tabuleiro incompleto`() {
        val impossible = BoardSpec(20, 60, 18..20, true, 50, 50, 0)
        assertThrows<BoardGenerationException> { generator.generate("x", impossible, ThemeSelection.of(Theme.FRUITS)) }
    }

    @Test
    fun `validador acusa palavra fora do lugar e palavra repetida`() {
        val word = Word.of("Gato")
        val placed = Placement(word, Cell(0, 0), Direction.EAST)
        val good = Board("t", listOf("GATO", "XXXX", "XXXX", "XXXX"), listOf(placed))
        assertEquals(emptyList(), BoardValidator.validate(good))

        val twice = good.copy(rows = listOf("GATO", "XXXX", "XXXX", "OTAG"))
        assertIs<BoardIssue.Ambiguous>(BoardValidator.validate(twice).single())

        val wrong = good.copy(rows = listOf("GATX", "XXXX", "XXXX", "XXXX"))
        assertIs<BoardIssue.Misplaced>(BoardValidator.validate(wrong).single())

        val outside = good.copy(placements = listOf(placed.copy(start = Cell(0, 2))))
        assertIs<BoardIssue.Misplaced>(BoardValidator.validate(outside).single())

        assertIs<BoardIssue.Blocked>(BoardValidator.validate(good.copy(rows = listOf("GATO", "XRXX", "XUXX", "XIXX")), listOf("IUR")).single())
    }
}
