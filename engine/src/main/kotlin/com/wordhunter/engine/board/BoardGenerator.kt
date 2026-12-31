package com.wordhunter.engine.board

import com.wordhunter.engine.dictionary.LanguagePack
import com.wordhunter.engine.dictionary.ThemeSelection
import com.wordhunter.engine.dictionary.Word
import com.wordhunter.engine.util.SeededRandom

public class BoardGenerationException(message: String) : IllegalStateException(message)

/**
 * Gera tabuleiros reproduzíveis: mesma seed, mesmas regras e mesmo dicionário produzem sempre
 * a mesma grade. Todo tabuleiro devolvido passou pelo [BoardValidator].
 */
public class BoardGenerator(private val language: LanguagePack) {

    public fun generate(seed: String, spec: BoardSpec, themes: ThemeSelection): Board {
        val pool = language.words(themes).filter { it.length in spec.wordLengths }
        if (pool.size < spec.wordCount) {
            throw BoardGenerationException("'${themes.id}' tem ${pool.size} palavras para um tabuleiro de ${spec.wordCount}")
        }
        val random = SeededRandom("v$VERSION|${language.languageTag}|${themes.id}|${spec.signature}|$seed")
        repeat(MAX_ATTEMPTS) {
            val words = selectWords(pool, spec.wordCount, random) ?: return@repeat
            val grid = Grid(spec.size)
            val placements = placeAll(words, grid, spec, random) ?: return@repeat
            fill(seed, grid, placements, spec, random)?.let { return it }
        }
        throw BoardGenerationException("Sem tabuleiro válido após $MAX_ATTEMPTS tentativas ($spec, '${themes.id}', '$seed')")
    }

    /**
     * Sorteia palavras em que nenhuma contém outra, de frente ou de trás para a frente:
     * com "ANA" e "BANANA" juntas, marcar "ANA" dentro de "BANANA" seria ambíguo.
     */
    private fun selectWords(pool: List<Word>, count: Int, random: SeededRandom): List<Word>? {
        val chosen = mutableListOf<Word>()
        for (candidate in random.shuffled(pool)) {
            if (chosen.none { conflicts(it.letters, candidate.letters) }) chosen += candidate
            if (chosen.size == count) return chosen
        }
        return null
    }

    private fun conflicts(a: String, b: String): Boolean {
        val (long, short) = if (a.length >= b.length) a to b else b to a
        return short in long || short.reversed() in long
    }

    /** As maiores primeiro, porque são as que têm menos lugares possíveis. */
    private fun placeAll(words: List<Word>, grid: Grid, spec: BoardSpec, random: SeededRandom): List<Placement>? =
        words.sortedByDescending { it.length }.map { word ->
            val placement = findPlace(word, grid, spec, random) ?: return null
            grid.write(placement)
            placement
        }

    private fun findPlace(word: Word, grid: Grid, spec: BoardSpec, random: SeededRandom): Placement? {
        val wantReversed = random.chance(spec.reversedPercent)
        val (preferred, others) = random.shuffled(spec.directions).partition { it.isReversed == wantReversed }
        val preferCrossing = random.chance(spec.crossingPercent)
        // A direção é sorteada antes da posição: senão as diagonais, que têm menos lugares
        // possíveis, quase nunca apareceriam.
        for (direction in preferred + others) {
            val options = grid.options(word, direction)
            if (options.isEmpty()) continue
            val crossing = if (preferCrossing) options.filter { it.second > 0 } else emptyList()
            return random.pick(crossing.ifEmpty { options }).first
        }
        return null
    }

    private fun fill(
        seed: String,
        grid: Grid,
        placements: List<Placement>,
        spec: BoardSpec,
        random: SeededRandom,
    ): Board? {
        val fixed = placements.flatMapTo(HashSet()) { it.cells }
        val decoys = placements.joinToString("") { it.word.letters }
        fun letter(): Char {
            val source = if (random.chance(spec.decoyPercent)) decoys else language.fillerLetters
            return source[random.nextInt(source.length)]
        }
        for (row in 0 until spec.size) for (col in 0 until spec.size) {
            if (grid.letters[row][col] == EMPTY) grid.letters[row][col] = letter()
        }
        val shuffledPlacements = random.shuffled(placements)
        repeat(MAX_REPAIRS) {
            val board = Board(seed, grid.letters.map { String(it) }, shuffledPlacements)
            val issues = BoardValidator.validate(board, language.blockedSequences)
            if (issues.isEmpty()) return board
            for (issue in issues) {
                val cells = when (issue) {
                    is BoardIssue.Ambiguous -> issue.cells
                    is BoardIssue.Blocked -> issue.cells
                    is BoardIssue.Misplaced, is BoardIssue.MalformedGrid -> error("Falha interna do gerador: $issue")
                }
                // Formado só por letras de palavras: não há o que trocar, recomeça do zero.
                val free = cells.filter { it !in fixed }.ifEmpty { return null }
                val cell = random.pick(free)
                grid.letters[cell.row][cell.col] = letter()
            }
        }
        return null
    }

    private class Grid(val size: Int) {
        val letters: Array<CharArray> = Array(size) { CharArray(size) { EMPTY } }

        fun write(placement: Placement) {
            placement.cells.forEachIndexed { i, cell -> letters[cell.row][cell.col] = placement.word.letters[i] }
        }

        /** Posições válidas nesta direção, cada uma com o número de letras aproveitadas. */
        fun options(word: Word, d: Direction): List<Pair<Placement, Int>> {
            val last = word.length - 1
            val result = mutableListOf<Pair<Placement, Int>>()
            for (row in 0 until size) for (col in 0 until size) {
                if (row + d.dRow * last !in 0 until size || col + d.dCol * last !in 0 until size) continue
                var shared = 0
                var fits = true
                for (i in 0..last) {
                    val current = letters[row + d.dRow * i][col + d.dCol * i]
                    if (current == word.letters[i]) shared++ else if (current != EMPTY) {
                        fits = false
                        break
                    }
                }
                if (fits && shared < word.length) result += Placement(word, Cell(row, col), d) to shared
            }
            return result
        }
    }

    public companion object {
        /**
         * Entra em toda seed. Aumente ao mudar o algoritmo ou o dicionário depois do
         * lançamento, para que aplicativo e servidor saibam que os tabuleiros mudaram.
         */
        public const val VERSION: Int = 1

        private const val MAX_ATTEMPTS = 200
        private const val MAX_REPAIRS = 40
        private const val EMPTY = '\u0000'
    }
}
