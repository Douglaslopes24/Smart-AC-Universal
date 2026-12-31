package com.wordhunter.engine.dictionary

import java.text.Normalizer

/**
 * Palavra do dicionário.
 *
 * @property display forma mostrada ao jogador, com acentos e espaços ("Maçã", "Toy Story").
 * @property letters forma usada na grade, só de A a Z ("MACA", "TOYSTORY").
 */
public data class Word(val display: String, val letters: String) {
    init {
        require(letters.length >= MIN_LENGTH) { "Palavra curta demais: '$display'" }
        require(letters.all { it in 'A'..'Z' }) { "Letras fora de A-Z em '$display': '$letters'" }
    }

    public val length: Int get() = letters.length

    public companion object {
        public const val MIN_LENGTH: Int = 3

        private val combiningMarks = Regex("\\p{Mn}+")

        public fun of(display: String): Word = Word(display.trim(), normalize(display))

        /** Remove acentos, espaços, hífens e apóstrofos, e passa para maiúsculas. */
        public fun normalize(text: String): String =
            Normalizer.normalize(text, Normalizer.Form.NFD)
                .replace(combiningMarks, "")
                .filterNot { it.isWhitespace() || it == '-' || it == '\'' || it == '’' || it == '.' }
                .uppercase(java.util.Locale.ROOT)
    }
}
