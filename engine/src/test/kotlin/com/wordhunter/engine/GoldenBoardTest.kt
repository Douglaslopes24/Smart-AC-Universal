package com.wordhunter.engine

import com.wordhunter.engine.board.BoardGenerator
import com.wordhunter.engine.board.Difficulty
import com.wordhunter.engine.dictionary.LanguagePacks
import com.wordhunter.engine.dictionary.Theme
import com.wordhunter.engine.dictionary.ThemeSelection
import org.junit.jupiter.api.Test
import kotlin.test.assertEquals

/**
 * Tabuleiro gravado. Se este teste quebrar, o algoritmo ou o dicionário mudou e as seeds
 * antigas passaram a gerar outras grades. Depois do lançamento, isso exige aumentar
 * [BoardGenerator.VERSION] e atualizar o aplicativo e o servidor juntos.
 */
class GoldenBoardTest {
    @Test
    fun `seed conhecida continua gerando a mesma grade`() {
        val board = BoardGenerator(LanguagePacks.load())
            .generate("ouro", Difficulty.EASY.spec, ThemeSelection.of(Theme.FRUITS))
        assertEquals(GOLDEN, board.rows)
    }

    private companion object {
        val GOLDEN = listOf("CACAUI", "OMACAS", "EPOCVA", "CAQUIE", "OUVAIA", "MANGAE")
    }
}
