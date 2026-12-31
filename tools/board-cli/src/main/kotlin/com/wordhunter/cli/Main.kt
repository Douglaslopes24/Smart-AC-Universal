package com.wordhunter.cli

import com.wordhunter.engine.board.Board
import com.wordhunter.engine.board.BoardGenerator
import com.wordhunter.engine.board.Difficulty
import com.wordhunter.engine.dictionary.LanguagePacks
import com.wordhunter.engine.dictionary.Theme
import com.wordhunter.engine.dictionary.ThemeSelection
import java.io.FileDescriptor
import java.io.FileOutputStream
import java.io.PrintStream
import kotlin.system.exitProcess

/**
 * Mostra no terminal o tabuleiro de uma seed, para investigar um relato de jogador.
 *
 *     ./gradlew -q :tools:board-cli:run --args="facil frutas minha-seed"
 *     ./gradlew -q :tools:board-cli:run --args="normal todos minha-seed --json"
 */
fun main(args: Array<String>) {
    val json = "--json" in args
    val (difficultyId, themeId, seed) = args.filter { it != "--json" }.takeIf { it.size == 3 } ?: usage()
    val difficulty = Difficulty.fromId(difficultyId) ?: usage()
    val themes = if (themeId == "todos") ThemeSelection.All else ThemeSelection.of(Theme.fromId(themeId) ?: usage())
    val board = BoardGenerator(LanguagePacks.load()).generate(seed, difficulty.spec, themes)
    // O terminal pode não estar em UTF-8, e as palavras têm acentos.
    val out = PrintStream(FileOutputStream(FileDescriptor.out), true, Charsets.UTF_8)
    out.println(if (json) toJson(board, difficultyId, themeId) else toText(board))
}

private fun toText(board: Board): String {
    val grid = board.rows.joinToString("\n") { it.toList().joinToString(" ") }
    val words = board.placements.joinToString("\n") {
        "${it.word.display}: linha ${it.start.row + 1}, coluna ${it.start.col + 1}, ${it.direction}"
    }
    return "$grid\n\n$words"
}

private fun toJson(board: Board, difficulty: String, theme: String): String {
    // O dicionário e a grade não têm aspas nem barras, mas a seed vem de fora.
    fun quote(text: String) = "\"" + text.replace("\\", "\\\\").replace("\"", "\\\"") + "\""
    val words = board.placements.joinToString(",") { p ->
        "{\"w\":${quote(p.word.display)},\"r\":${p.start.row},\"c\":${p.start.col}," +
            "\"dr\":${p.direction.dRow},\"dc\":${p.direction.dCol},\"n\":${p.word.length}}"
    }
    return "{\"difficulty\":${quote(difficulty)},\"theme\":${quote(theme)},\"seed\":${quote(board.seed)}," +
        "\"rows\":[${board.rows.joinToString(",", transform = ::quote)}],\"words\":[$words]}"
}

private fun usage(): Nothing {
    System.err.println("Uso: <facil|normal|dificil> <todos|${Theme.entries.joinToString("|") { it.id }}> <seed> [--json]")
    exitProcess(2)
}
