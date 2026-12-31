package com.wordhunter.app

import com.wordhunter.app.session.DifficultyChoice
import com.wordhunter.app.session.SessionCodec
import com.wordhunter.engine.board.Cell
import com.wordhunter.engine.dictionary.Theme
import com.wordhunter.engine.dictionary.ThemeSelection
import com.wordhunter.engine.game.GameStatus
import com.wordhunter.engine.progress.PlayerSkill
import org.junit.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class SessionTest {
    private val factory = sessionFactory()

    @Test
    fun `partida salva volta igual e pausada`() {
        val sessions = listOf(
            factory.campaign(37),
            factory.classic(DifficultyChoice.HARD, ThemeSelection.of(Theme.MUSIC, Theme.GAMES), PlayerSkill()),
            factory.nextSurvivalBoard(factory.survival(ThemeSelection.All).find()),
        )
        for (session in sessions) {
            val played = session.find(2).let { s ->
                s.copy(game = s.game.hint().select(Cell(0, 0), Cell(0, 1)).state.pause())
            }
            assertEquals(played, SessionCodec.decode(SessionCodec.encode(played)))
        }
    }

    @Test
    fun `texto corrompido ou adulterado e recusado`() {
        val good = SessionCodec.encode(factory.campaign(3))
        assertNotNull(SessionCodec.decode(good))
        val firstRow = factory.campaign(3).game.board.rows.first()
        for (bad in listOf(
            "", "{}", "lixo", good.dropLast(10),
            good.replace(firstRow, "X".repeat(firstRow.length)),
            good.replace("\"format\":1", "\"format\":99"),
            good.replace("\"mode\":\"campanha\"", "\"mode\":\"outro\""),
        )) assertNull(SessionCodec.decode(bad), "Aceitou: ${bad.take(80)}")
    }

    @Test
    fun `sobrevivencia encadeia tabuleiros somando pontos e levando o tempo`() {
        val first = factory.survival(ThemeSelection.All).find(stepMs = 2_000)
        assertEquals(GameStatus.COMPLETED, first.game.status)
        assertFalse(first.isFinished)
        val second = factory.nextSurvivalBoard(first)
        assertEquals(first.id, second.id)
        assertEquals(2, second.level)
        assertEquals(first.game.score, second.totals.score)
        assertEquals(1, second.totals.boards)
        assertEquals(first.game.timeLeftMs!! + 15_000, second.game.timeLeftMs)
        val over = second.copy(game = second.game.advance(10_000_000))
        assertTrue(over.isFinished)
        assertEquals(1, over.totals.boards)
    }

    @Test
    fun `recomecar mantem o tabuleiro exceto na sobrevivencia`() {
        val campaign = factory.campaign(4).find(2)
        val again = factory.restart(campaign)
        assertEquals(campaign.game.board, again.game.board)
        assertEquals(0, again.totals.score)
        assertEquals(0, again.game.elapsedMs)
        val survival = factory.survival(ThemeSelection.All)
        assertNotEquals(survival.game.board.rows, factory.restart(survival).game.board.rows)
    }
}
