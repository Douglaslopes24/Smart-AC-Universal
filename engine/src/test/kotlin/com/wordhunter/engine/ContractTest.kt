package com.wordhunter.engine

import com.wordhunter.engine.board.Board
import com.wordhunter.engine.board.BoardGenerator
import com.wordhunter.engine.board.BoardSpec
import com.wordhunter.engine.board.Cell
import com.wordhunter.engine.board.Difficulty
import com.wordhunter.engine.dictionary.LanguagePacks
import com.wordhunter.engine.dictionary.Theme
import com.wordhunter.engine.dictionary.ThemeSelection
import com.wordhunter.engine.game.GameState
import com.wordhunter.engine.game.TimeRules
import com.wordhunter.engine.progress.InfiniteLevels
import com.wordhunter.engine.progress.Intensity
import com.wordhunter.engine.util.SeededRandom
import org.junit.jupiter.api.Test
import java.io.File
import kotlin.test.assertEquals

/**
 * O servidor repete a geração (TypeScript) e a pontuação (SQL). Os arquivos em `contract/` são o
 * gabarito dado por este motor, e os testes do servidor conferem com eles.
 *
 * Mudou uma regra de propósito? Regrave com `WORDHUNTER_CONTRACT=gravar ./gradlew :engine:test`
 * e ajuste o servidor até os testes dele passarem.
 */
class ContractTest {
    private val generator = BoardGenerator(LanguagePacks.load())

    @Test
    fun `tabuleiros iguais ao contrato`() = verify("boards.json", boardCases())

    @Test
    fun `partidas iguais ao contrato`() = verify("games.json", gameCases())

    private fun boardCases(): List<String> {
        val fixed = Difficulty.entries.flatMap { d ->
            Theme.entries.mapIndexed { i, theme -> boardCase("contrato-$i", d.spec, ThemeSelection.of(theme)) } +
                boardCase("todos-ção-😀", d.spec, ThemeSelection.All) +
                boardCase("dois", d.spec, ThemeSelection.of(Theme.MUSIC, Theme.ANIMALS))
        }
        val campaign = (1..60) + listOf(97, 100, 250, 1_000, 123_456)
        val survival = listOf(1, 2, 7, 15, 23, 40)
        return fixed +
            campaign.map { n -> InfiniteLevels.campaign(n).let { boardCase(it.seed, it.spec, it.themes, """"campaign":$n,""") } } +
            survival.map { n ->
                val plan = InfiniteLevels.survival("abc", n, ThemeSelection.All, 0)
                boardCase(plan.seed, plan.spec, plan.themes, """"survival":$n,"limitMs":${plan.time.limitMs},"bonusMs":${plan.time.bonusPerWordMs},""")
            } +
            (0..1000 step 50).map { boardCase("escala", Intensity.spec(it), ThemeSelection.All, """"intensity":$it,""") }
    }

    private fun boardCase(seed: String, spec: BoardSpec, themes: ThemeSelection, extra: String = ""): String {
        val board = generator.generate(seed, spec, themes)
        return """{$extra"seed":"$seed","themes":"${themes.id}","spec":"${spec.signature}","rows":"${board.rows.joinToString("/")}","words":${wordsJson(board)}}"""
    }

    private fun wordsJson(board: Board): String = board.placements.joinToString(",", "[", "]") { p ->
        """{"display":"${p.word.display}","letters":"${p.word.letters}","row":${p.start.row},"col":${p.start.col},"dRow":${p.direction.dRow},"dCol":${p.direction.dCol}}"""
    }

    /** Partidas sorteadas, com erros, dicas, traços inválidos, limite de tempo e desistência. */
    private fun gameCases(): List<String> = (0 until 240).map { n ->
        val random = SeededRandom("partida-$n")
        val spec = Intensity.spec(random.nextInt(1001))
        val limited = n % 3 == 0
        val time = if (limited) TimeRules(20_000L + random.nextInt(60_000), 1_000L + random.nextInt(8_000)) else TimeRules.UNLIMITED
        val board = generator.generate("partida-$n", spec, ThemeSelection.All)
        var game = GameState(board, spec, time)
        val events = mutableListOf<String>()
        val hintsAllowed = n % 4 != 1
        val order = random.shuffled(board.placements).toMutableList()
        fun cell() = Cell(random.nextInt(board.size), random.nextInt(board.size))
        while (!game.isOver) {
            game = game.advance(300L + random.nextInt(if (random.chance(25)) 25_000 else 6_000))
            if (game.isOver) break
            val roll = random.nextInt(100)
            val (from, to) = when {
                roll < 8 && hintsAllowed -> {
                    events += """[${game.elapsedMs},"h"]"""
                    game = game.hint()
                    continue
                }
                roll < 22 -> cell() to cell()
                roll < 26 && game.found.isNotEmpty() -> random.pick(game.found).placement.let { it.end to it.start }
                roll < 28 -> { game = game.abandon(); break }
                else -> order.removeAt(0).let { if (random.chance(50)) it.start to it.end else it.end to it.start }
            }
            events += """[${game.elapsedMs},"s",${from.row},${from.col},${to.row},${to.col}]"""
            val before = game
            game = game.select(from, to).state
            // Um traço ao acaso pode ter achado uma palavra de verdade.
            if (game.found.size > before.found.size) order.remove(game.found.last().placement)
        }
        val limits = if (limited) """"limitMs":${time.limitMs},"bonusMs":${time.bonusPerWordMs},""" else ""
        """{$limits"board":{"size":${spec.size},"wordCount":${spec.wordCount},"words":${wordsJson(board)}},"events":${events.joinToString(",", "[", "]")},"elapsedMs":${game.elapsedMs},"expected":{"status":"${game.status}","score":${game.score},"stars":${game.stars},"found":${game.found.size},"hints":${game.hinted.size},"mistakes":${game.mistakes},"timeLeftMs":${game.timeLeftMs}}}"""
    }

    private fun verify(name: String, cases: List<String>) {
        val text = cases.joinToString(",\n", "[\n", "\n]\n")
        val file = File("../contract/$name")
        if (System.getenv("WORDHUNTER_CONTRACT") == "gravar") file.writeText(text)
        assertEquals(file.readText(), text, "O motor não bate mais com contract/$name")
    }
}
