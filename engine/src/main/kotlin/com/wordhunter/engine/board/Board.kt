package com.wordhunter.engine.board

import com.wordhunter.engine.dictionary.Word

public data class Cell(val row: Int, val col: Int)

/** As oito direções. As "invertidas" são as que se leem para a esquerda ou para cima. */
public enum class Direction(public val dRow: Int, public val dCol: Int) {
    EAST(0, 1),
    SOUTH(1, 0),
    SOUTH_EAST(1, 1),
    NORTH_EAST(-1, 1),
    WEST(0, -1),
    NORTH(-1, 0),
    NORTH_WEST(-1, -1),
    SOUTH_WEST(1, -1),
    ;

    public val isDiagonal: Boolean get() = dRow != 0 && dCol != 0
    public val isReversed: Boolean get() = this == WEST || this == NORTH || this == NORTH_WEST || this == SOUTH_WEST
}

public data class Placement(val word: Word, val start: Cell, val direction: Direction) {
    public val cells: List<Cell>
        get() = List(word.length) { i -> Cell(start.row + direction.dRow * i, start.col + direction.dCol * i) }

    public val end: Cell get() = cells.last()
}

/** Tabuleiro pronto. [rows] guarda uma linha da grade por texto. */
public data class Board(
    val seed: String,
    val rows: List<String>,
    val placements: List<Placement>,
) {
    public val size: Int get() = rows.size

    public val words: List<Word> get() = placements.map { it.word }

    public operator fun get(cell: Cell): Char = rows[cell.row][cell.col]

    public operator fun contains(cell: Cell): Boolean = cell.row in 0 until size && cell.col in 0 until size

    /**
     * Células entre dois toques, incluindo as pontas, ou `null` se não formam uma linha reta
     * horizontal, vertical ou diagonal dentro da grade.
     */
    public fun line(from: Cell, to: Cell): List<Cell>? {
        if (from !in this || to !in this) return null
        val dRow = to.row - from.row
        val dCol = to.col - from.col
        val steps = maxOf(kotlin.math.abs(dRow), kotlin.math.abs(dCol))
        val straight = dRow == 0 || dCol == 0 || kotlin.math.abs(dRow) == kotlin.math.abs(dCol)
        if (!straight) return null
        return List(steps + 1) { i -> Cell(from.row + dRow.compareTo(0) * i, from.col + dCol.compareTo(0) * i) }
    }

    /**
     * Ponta do traço quando o dedo está em [target]: aproxima da direção reta mais próxima e
     * recua até caber na grade, para o jogador não precisar de precisão nas diagonais.
     */
    public fun snap(from: Cell, target: Cell): Cell {
        val dRow = target.row - from.row
        val dCol = target.col - from.col
        val absRow = kotlin.math.abs(dRow)
        val absCol = kotlin.math.abs(dCol)
        // 5/12 é a tangente de 22,6 graus, o meio do caminho entre a reta e a diagonal.
        val stepRow = if (absRow * 12 < absCol * 5) 0 else dRow.compareTo(0)
        val stepCol = if (absCol * 12 < absRow * 5) 0 else dCol.compareTo(0)
        var length = maxOf(absRow, absCol)
        while (length > 0 && Cell(from.row + stepRow * length, from.col + stepCol * length) !in this) length--
        return Cell(from.row + stepRow * length, from.col + stepCol * length)
    }

    /** Palavra traçada entre os dois toques, em qualquer sentido. */
    public fun placementBetween(from: Cell, to: Cell): Placement? =
        placements.firstOrNull { p -> (p.start == from && p.end == to) || (p.start == to && p.end == from) }
}
