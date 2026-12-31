package com.wordhunter.engine.board

/** Problema encontrado em um tabuleiro. */
public sealed interface BoardIssue {
    /** A grade não é quadrada ou tem caracteres fora de A-Z. */
    public data class MalformedGrid(val detail: String) : BoardIssue

    /** A palavra sai da grade ou as letras não batem com a posição registrada. */
    public data class Misplaced(val placement: Placement) : BoardIssue

    /** A palavra também aparece em outro lugar, então o jogador poderia marcá-la "errado". */
    public data class Ambiguous(val word: String, val cells: List<Cell>) : BoardIssue

    /** Uma sequência bloqueada se formou na grade. */
    public data class Blocked(val sequence: String, val cells: List<Cell>) : BoardIssue
}

/**
 * Confere um tabuleiro de forma independente do gerador: lê a grade letra por letra, sem
 * confiar no que o gerador diz ter feito.
 */
public object BoardValidator {
    public fun validate(board: Board, blockedSequences: List<String> = emptyList()): List<BoardIssue> {
        val size = board.size
        if (size == 0 || board.rows.any { row -> row.length != size || row.any { it !in 'A'..'Z' } }) {
            return listOf(BoardIssue.MalformedGrid("esperado ${size}x$size só com letras de A a Z"))
        }
        val issues = mutableListOf<BoardIssue>()
        for (placement in board.placements) {
            val fits = placement.cells.all { it in board }
            if (!fits || String(CharArray(placement.word.length) { board[placement.cells[it]] }) != placement.word.letters) {
                issues += BoardIssue.Misplaced(placement)
                continue
            }
            val expected = placement.cells.toSet()
            occurrences(board, placement.word.letters)
                .filter { it.toSet() != expected }
                .forEach { issues += BoardIssue.Ambiguous(placement.word.letters, it) }
        }
        for (sequence in blockedSequences) {
            val inside = { cells: List<Cell> ->
                // Dentro de uma palavra do tema a sequência é legítima.
                board.placements.any { it.cells.containsAll(cells) }
            }
            occurrences(board, sequence).filterNot(inside).forEach { issues += BoardIssue.Blocked(sequence, it) }
        }
        return issues
    }

    /** Todas as posições em que [letters] pode ser lida, nas oito direções. */
    public fun occurrences(board: Board, letters: String): List<List<Cell>> {
        val found = mutableListOf<List<Cell>>()
        val last = letters.length - 1
        for (row in 0 until board.size) for (col in 0 until board.size) {
            if (board.rows[row][col] != letters[0]) continue
            for (d in Direction.entries) {
                if (Cell(row + d.dRow * last, col + d.dCol * last) !in board) continue
                if ((1..last).all { board.rows[row + d.dRow * it][col + d.dCol * it] == letters[it] }) {
                    found += List(letters.length) { Cell(row + d.dRow * it, col + d.dCol * it) }
                }
            }
        }
        return found
    }
}
