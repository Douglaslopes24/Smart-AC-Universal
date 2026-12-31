package com.wordhunter.engine

import com.wordhunter.engine.board.Difficulty
import com.wordhunter.engine.dictionary.LanguagePacks
import com.wordhunter.engine.dictionary.Theme
import com.wordhunter.engine.dictionary.ThemeSelection
import com.wordhunter.engine.dictionary.Word
import com.wordhunter.engine.progress.Intensity
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows
import org.junit.jupiter.params.ParameterizedTest
import org.junit.jupiter.params.provider.EnumSource
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class DictionaryTest {
    private val pack = LanguagePacks.load()

    @Test
    fun `remove acentos espacos e hifens para a grade`() {
        assertEquals("MACA", Word.of("Maçã").letters)
        assertEquals("GUARDACHUVA", Word.of("Guarda-chuva").letters)
        assertEquals("TOYSTORY", Word.of(" Toy Story ").letters)
        assertEquals("Toy Story", Word.of(" Toy Story ").display)
    }

    @Test
    fun `recusa palavra que nao cabe no alfabeto`() {
        assertThrows<IllegalArgumentException> { Word.of("R2D2") }
        assertThrows<IllegalArgumentException> { Word.of("Pé") }
    }

    @ParameterizedTest
    @EnumSource(Theme::class)
    fun `tema nao repete palavras`(theme: Theme) {
        val repeated = pack.words(theme).groupBy { it.letters }.filterValues { it.size > 1 }.keys
        assertTrue(repeated.isEmpty(), "Repetidas em ${theme.id}: $repeated")
    }

    @ParameterizedTest
    @EnumSource(Theme::class)
    fun `tema tem folga de palavras em toda dificuldade`(theme: Theme) {
        val specs = Difficulty.entries.map { it.spec } + (0..1000 step 10).map(Intensity::spec)
        for (spec in specs) {
            val fitting = pack.words(theme).count { it.length in spec.wordLengths }
            assertTrue(
                fitting >= spec.wordCount * 3 / 2,
                "${theme.id}: só $fitting palavras de ${spec.wordLengths} letras para usar ${spec.wordCount}",
            )
        }
    }

    @Test
    fun `selecao tem a mesma identidade em qualquer ordem`() {
        val a = ThemeSelection.of(Theme.FRUITS, Theme.ANIMALS)
        val b = ThemeSelection.of(Theme.ANIMALS, Theme.FRUITS, Theme.ANIMALS)
        assertEquals(a, b)
        assertEquals("animais+frutas", a.id)
        assertEquals(pack.words(a), pack.words(b))
    }

    @Test
    fun `selecao vai e volta pelo identificador`() {
        for (s in listOf(ThemeSelection.All, ThemeSelection.of(Theme.MUSIC), ThemeSelection.of(Theme.HUMAN_BODY, Theme.GAMES))) {
            assertEquals(s, ThemeSelection.fromId(s.id))
        }
        assertEquals(null, ThemeSelection.fromId("animais+nada"))
        assertEquals(null, ThemeSelection.fromId(""))
    }

    @Test
    fun `todos os temas junta tudo sem repetir`() {
        val all = pack.words(ThemeSelection.All)
        assertEquals(all.size, all.distinctBy { it.letters }.size)
        assertTrue(Theme.entries.all { t -> pack.words(t).all { w -> all.any { it.letters == w.letters } } })
    }

    @Test
    fun `idioma inexistente falha com clareza`() {
        assertThrows<IllegalArgumentException> { LanguagePacks.load("xx-XX") }
    }
}
