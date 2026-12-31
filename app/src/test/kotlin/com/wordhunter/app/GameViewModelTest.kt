package com.wordhunter.app

import androidx.lifecycle.SavedStateHandle
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.wordhunter.app.data.PlayerRepository
import com.wordhunter.app.session.GameMode
import com.wordhunter.app.ui.game.GameRequest
import com.wordhunter.app.ui.game.GameViewModel
import com.wordhunter.engine.game.GameStatus
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import kotlinx.coroutines.withTimeout
import org.junit.After
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import kotlin.test.assertEquals
import kotlin.test.assertNotEquals
import kotlin.test.assertNotNull

@OptIn(kotlinx.coroutines.ExperimentalCoroutinesApi::class)
@RunWith(AndroidJUnit4::class)
class GameViewModelTest {
    private val database = memoryDatabase()
    private val players = PlayerRepository(database)
    private val factory = sessionFactory()
    private var clock = 50_000L

    @Before
    fun setUp() = Dispatchers.setMain(UnconfinedTestDispatcher())

    @After
    fun tearDown() {
        Dispatchers.resetMain()
        database.close()
    }

    private fun open(handle: SavedStateHandle = SavedStateHandle(), request: GameRequest = GameRequest(GameMode.CAMPAIGN)) =
        GameViewModel(request, players, { factory }, handle, { clock }, CoroutineScope(Dispatchers.Default))

    private suspend fun GameViewModel.session() =
        withTimeout(10_000) { assertNotNull(state.first { it.session != null }.session) }

    private fun GameViewModel.findNext() {
        val target = state.value.session!!.game.remainingWords.first()
        select(target.start, target.end)
    }

    private suspend fun waitSaved(words: Int) = withTimeout(10_000) {
        while (players.savedSession(GameMode.CAMPAIGN)?.game?.found?.size != words) kotlinx.coroutines.delay(10)
    }

    @Test
    fun `relogio conta so o tempo jogado`() = runBlocking {
        val game = open()
        assertEquals(0, game.session().game.elapsedMs)
        clock += 3_000
        game.tick()
        game.pause()
        clock += 60_000
        game.tick()
        game.resume()
        clock += 2_000
        game.tick()
        assertEquals(5_000, game.session().game.elapsedMs)
    }

    @Test
    fun `partida volta depois de o sistema encerrar o aplicativo`() = runBlocking {
        val handle = SavedStateHandle()
        val before = open(handle)
        val id = before.session().id
        before.findNext()
        before.findNext()
        waitSaved(2)

        // Outro ViewModel com o mesmo estado salvo é o que o Android faz ao recriar o processo.
        val after = open(handle)
        assertEquals(id, after.session().id)
        assertEquals(2, after.session().game.found.size)
        assertEquals(GameStatus.PLAYING, after.session().game.status)
    }

    @Test
    fun `sair e continuar rapido nunca perde palavras`() = runBlocking {
        repeat(100) {
            val game = open()
            val id = game.session().id
            repeat(4) { game.findNext() }
            game.pause()
            // Sem esperar: "Continuar" logo depois de sair tem de encontrar as quatro palavras.
            val reopened = open(request = GameRequest(GameMode.CAMPAIGN, resume = true)).session()
            assertEquals(id, reopened.id)
            assertEquals(4, reopened.game.found.size)
        }
    }

    @Test
    fun `nova partida nao retoma a antiga sem o jogador pedir`() = runBlocking {
        val first = open()
        first.session()
        first.findNext()
        waitSaved(1)
        assertNotEquals(first.session().id, open().session().id)
    }

    @Test
    fun `ultima palavra registra a partida uma vez`() = runBlocking {
        val game = open()
        repeat(game.session().game.board.placements.size) { game.findNext() }
        val id = withTimeout(10_000) { game.state.first { it.finishedId != null }.finishedId!! }
        assertEquals(true, assertNotNull(players.record(id)).completed)
        game.pause()
        game.endGame()
        assertEquals(1, players.stats.first().games)
        assertEquals(emptySet(), players.savedModes.first())
    }
}
