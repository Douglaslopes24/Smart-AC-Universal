package com.wordhunter.engine.board

/** Regras de construção de um tabuleiro. */
public data class BoardSpec(
    val size: Int,
    val wordCount: Int,
    val wordLengths: IntRange,
    val allowDiagonal: Boolean,
    /** Chance, em %, de cada palavra ser escrita ao contrário. */
    val reversedPercent: Int,
    /** Chance, em %, de preferir uma posição que cruze outras palavras. */
    val crossingPercent: Int,
    /** Chance, em %, de preencher um espaço com letra das próprias palavras, para confundir. */
    val decoyPercent: Int,
) {
    init {
        require(size in 4..20) { "Tamanho fora do suportado: $size" }
        require(wordCount > 0)
        require(!wordLengths.isEmpty() && wordLengths.first >= 3 && wordLengths.last <= size) {
            "Palavras de $wordLengths letras não cabem em ${size}x$size"
        }
        require(reversedPercent in 0..100 && crossingPercent in 0..100 && decoyPercent in 0..100)
    }

    /**
     * Texto estável destas regras, usado na seed. Não use `toString()` no lugar: renomear uma
     * propriedade mudaria os tabuleiros.
     */
    public val signature: String
        get() = listOf(
            size, wordCount, wordLengths.first, wordLengths.last, if (allowDiagonal) 1 else 0,
            reversedPercent, crossingPercent, decoyPercent,
        ).joinToString("-")

    public val directions: List<Direction>
        get() = Direction.entries.filter { (allowDiagonal || !it.isDiagonal) && (reversedPercent > 0 || !it.isReversed) }
}

/** Dificuldades fixas. O modo Automático usa [com.wordhunter.engine.progress.AdaptiveDifficulty]. */
public enum class Difficulty(public val id: String, public val spec: BoardSpec) {
    EASY(
        "facil",
        BoardSpec(6, 5, 3..5, allowDiagonal = false, reversedPercent = 0, crossingPercent = 20, decoyPercent = 0),
    ),
    NORMAL(
        "normal",
        BoardSpec(9, 8, 4..7, allowDiagonal = true, reversedPercent = 15, crossingPercent = 40, decoyPercent = 25),
    ),
    HARD(
        "dificil",
        BoardSpec(12, 13, 6..10, allowDiagonal = true, reversedPercent = 50, crossingPercent = 80, decoyPercent = 60),
    ),
    ;

    public companion object {
        public fun fromId(id: String): Difficulty? = entries.firstOrNull { it.id == id }
    }
}
