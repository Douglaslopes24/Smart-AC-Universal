package com.wordhunter.app

import androidx.test.ext.junit.runners.AndroidJUnit4
import com.wordhunter.app.data.PlayerRepository
import com.wordhunter.app.data.SavedGame
import com.wordhunter.app.session.DifficultyChoice
import com.wordhunter.app.session.GameMode
import com.wordhunter.engine.dictionary.ThemeSelection
import com.wordhunter.engine.progress.PlayerSkill
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Test
import org.junit.runner.RunWith
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNotEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

@RunWith(AndroidJUnit4::class)
class PlayerRepositoryTest {
    private val database = memoryDatabase()
    private var clock = 1_000L
    private val players = PlayerRepository(database) { clock++ }
    private val factory = sessionFactory()

    @After
    fun close() = database.close()

    @Test
    fun `completar o nivel avanca a campanha uma unica vez`() = runBlocking {
        val done = factory.campaign(1).find()
        val record = players.finish(done)
        assertEquals(2, players.currentCampaignLevel())
        assertEquals(done.totals.score, record.score)
        assertTrue(record.completed)

        assertEquals(record, players.finish(done))
        assertEquals(2, players.currentCampaignLevel())
        assertEquals(1, players.stats.first().games)
    }

    @Test
    fun `rejogar um nivel antigo nao pula niveis`() = runBlocking {
        players.finish(factory.campaign(1).find())
        players.finish(factory.campaign(1).find())
        assertEquals(2, players.currentCampaignLevel())
    }

    @Test
    fun `partida aberta nao pode ser registrada`() = runBlocking<Unit> {
        assertFailsWith<IllegalArgumentException> { players.finish(factory.campaign(1).find(1)) }
    }

    @Test
    fun `so o modo automatico muda a habilidade`() = runBlocking {
        fun classic(choice: DifficultyChoice, skill: PlayerSkill) = factory.classic(choice, ThemeSelection.All, skill).find()
        players.finish(classic(DifficultyChoice.EASY, players.skill()))
        assertEquals(PlayerSkill(), players.skill())
        players.finish(classic(DifficultyChoice.AUTO, players.skill()))
        val after = players.skill()
        assertTrue(after.rating > PlayerSkill.INITIAL_RATING)
        assertEquals(1, after.recent.size)
    }

    @Test
    fun `partida em andamento e salva por modo e apagada ao terminar`() = runBlocking {
        val campaign = factory.campaign(1).find(1)
        val survival = factory.survival(ThemeSelection.All).find(1)
        players.save(campaign)
        players.save(survival)
        assertEquals(setOf(GameMode.CAMPAIGN, GameMode.SURVIVAL), players.savedModes.first())
        assertEquals(campaign.game.found, players.savedSession(GameMode.CAMPAIGN)?.game?.found)

        players.finish(campaign.find())
        assertNull(players.savedSession(GameMode.CAMPAIGN))
        assertEquals(survival.id, players.savedSession(GameMode.SURVIVAL)?.id)
    }

    @Test
    fun `registro ilegivel e descartado na abertura`() = runBlocking {
        database.players().saveGame(SavedGame(GameMode.CLASSIC.id, "{quebrado", 0))
        players.save(factory.campaign(1))
        players.checkSavedGames()
        assertEquals(setOf(GameMode.CAMPAIGN), players.savedModes.first())
    }

    @Test
    fun `recorde compara so o mesmo modo e a mesma dificuldade`() = runBlocking {
        val easy = players.finish(factory.classic(DifficultyChoice.EASY, ThemeSelection.All, PlayerSkill()).find())
        val hard = players.finish(factory.classic(DifficultyChoice.HARD, ThemeSelection.All, PlayerSkill()).find())
        assertNull(players.bestScoreBefore(hard))
        val second = players.finish(factory.classic(DifficultyChoice.EASY, ThemeSelection.All, PlayerSkill()).find(stepMs = 9_000))
        assertEquals(easy.score, players.bestScoreBefore(second))
        assertEquals(hard.score, players.bestScores.first()[GameMode.CLASSIC])
        assertEquals(listOf(second.id, hard.id, easy.id), players.history.first().map { it.id })
    }

    @Test
    fun `apagar progresso limpa tudo`() = runBlocking {
        players.finish(factory.campaign(1).find())
        players.save(factory.campaign(2))
        assertNotEquals(1, players.currentCampaignLevel())
        players.eraseEverything()
        assertEquals(1, players.currentCampaignLevel())
        assertEquals(0, players.stats.first().games)
        assertEquals(emptySet(), players.savedModes.first())
    }
}
