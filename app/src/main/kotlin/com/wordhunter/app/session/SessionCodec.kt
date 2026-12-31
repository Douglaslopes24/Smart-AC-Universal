package com.wordhunter.app.session

import com.wordhunter.engine.board.Board
import com.wordhunter.engine.board.BoardSpec
import com.wordhunter.engine.board.BoardValidator
import com.wordhunter.engine.board.Cell
import com.wordhunter.engine.board.Direction
import com.wordhunter.engine.board.Placement
import com.wordhunter.engine.dictionary.ThemeSelection
import com.wordhunter.engine.dictionary.Word
import com.wordhunter.engine.game.FoundWord
import com.wordhunter.engine.game.GameState
import com.wordhunter.engine.game.GameStatus
import com.wordhunter.engine.game.TimeRules
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

/**
 * Converte a partida em andamento para texto e de volta.
 *
 * A grade vai inteira, não só a seed: assim uma atualização do dicionário não estraga a
 * partida que o jogador deixou pela metade.
 */
object SessionCodec {
    private const val FORMAT = 1
    private val json = Json { ignoreUnknownKeys = true }

    fun encode(session: Session): String = json.encodeToString(SessionDto.serializer(), session.toDto())

    /** Devolve `null` se o texto estiver corrompido, for de outro formato ou descrever uma grade inválida. */
    fun decode(text: String): Session? = try {
        json.decodeFromString(SessionDto.serializer(), text).takeIf { it.format == FORMAT }?.toSession()
    } catch (_: IllegalArgumentException) {
        // Inclui SerializationException e as validações do motor.
        null
    } catch (_: NoSuchElementException) {
        null
    }

    @Serializable
    private data class SessionDto(
        val format: Int,
        val id: String,
        val mode: String,
        val choice: String?,
        val themes: String,
        val runSeed: String,
        val level: Int,
        val previous: TotalsDto,
        val boardSeed: String,
        val rows: List<String>,
        val words: List<PlacementDto>,
        val spec: List<Int>,
        val limitMs: Long?,
        val bonusPerWordMs: Long,
        val elapsedMs: Long,
        val found: List<FoundDto>,
        val hinted: List<String>,
        val mistakes: Int,
        val comboBroken: Boolean,
    )

    @Serializable
    private data class TotalsDto(
        val boards: Int, val score: Int, val words: Int, val hints: Int, val mistakes: Int, val elapsedMs: Long,
    )

    @Serializable
    private data class PlacementDto(val word: String, val row: Int, val col: Int, val direction: String)

    @Serializable
    private data class FoundDto(val index: Int, val atMs: Long, val combo: Int, val hinted: Boolean, val points: Int)

    private fun Session.toDto() = SessionDto(
        format = FORMAT,
        id = id,
        mode = mode.id,
        choice = choice?.id,
        themes = themes.id,
        runSeed = runSeed,
        level = level,
        previous = previous.run { TotalsDto(boards, score, wordsFound, hints, mistakes, elapsedMs) },
        boardSeed = game.board.seed,
        rows = game.board.rows,
        words = game.board.placements.map { PlacementDto(it.word.display, it.start.row, it.start.col, it.direction.name) },
        spec = game.spec.run {
            listOf(
                size, wordCount, wordLengths.first, wordLengths.last, if (allowDiagonal) 1 else 0,
                reversedPercent, crossingPercent, decoyPercent,
            )
        },
        limitMs = game.time.limitMs,
        bonusPerWordMs = game.time.bonusPerWordMs,
        elapsedMs = game.elapsedMs,
        found = game.found.map { f ->
            FoundDto(game.board.placements.indexOf(f.placement), f.atMs, f.combo, f.hinted, f.points)
        },
        hinted = game.hinted.toList(),
        mistakes = game.mistakes,
        comboBroken = game.comboBroken,
    )

    private fun SessionDto.toSession(): Session {
        val placements = words.map { Placement(Word.of(it.word), Cell(it.row, it.col), Direction.valueOf(it.direction)) }
        val board = Board(boardSeed, rows, placements)
        require(placements.isNotEmpty() && BoardValidator.validate(board).isEmpty()) { "Tabuleiro salvo inválido" }
        require(spec.size == 8 && spec[0] == board.size) { "Regras salvas inválidas" }
        require(found.all { it.index in placements.indices } && found.distinctBy { it.index }.size == found.size)
        require(found.size < placements.size && elapsedMs >= 0) { "Partida salva já encerrada" }
        return Session(
            id = id,
            mode = requireNotNull(GameMode.fromId(mode)),
            choice = choice?.let { requireNotNull(DifficultyChoice.fromId(it)) },
            themes = requireNotNull(ThemeSelection.fromId(themes)),
            runSeed = runSeed,
            level = level,
            previous = previous.run { RunTotals(boards, score, words, hints, mistakes, elapsedMs) },
            game = GameState(
                board = board,
                spec = BoardSpec(spec[0], spec[1], spec[2]..spec[3], spec[4] == 1, spec[5], spec[6], spec[7]),
                time = TimeRules(limitMs, bonusPerWordMs),
                // Sempre volta pausada: o relógio só anda quando o jogador vê a grade.
                status = GameStatus.PAUSED,
                elapsedMs = elapsedMs,
                found = found.map { FoundWord(placements[it.index], it.atMs, it.combo, it.hinted, it.points) },
                hinted = hinted.toSet(),
                mistakes = mistakes,
                comboBroken = comboBroken,
            ),
        )
    }
}
