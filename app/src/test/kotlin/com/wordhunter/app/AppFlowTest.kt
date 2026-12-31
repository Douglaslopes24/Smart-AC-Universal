package com.wordhunter.app

import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasSetTextAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isDisplayed
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.test.performTouchInput
import androidx.lifecycle.Lifecycle
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.github.takahirom.roborazzi.captureRoboImage
import com.wordhunter.app.session.GameMode
import com.wordhunter.app.session.SessionFactory
import com.wordhunter.app.ui.game.BOARD_TAG
import com.wordhunter.engine.board.Board
import com.wordhunter.engine.board.BoardGenerator
import com.wordhunter.engine.board.Cell
import com.wordhunter.engine.board.Placement
import com.wordhunter.engine.dictionary.LanguagePacks
import com.wordhunter.engine.game.GameStatus
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import org.robolectric.shadows.ShadowSystemClock
import java.time.Duration
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull

/** Usa o aplicativo de verdade, com banco, dicionário e navegação reais, tocando na tela. */
@RunWith(AndroidJUnit4::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(qualifiers = "w400dp-h860dp-xhdpi")
class AppFlowTest {
    @get:Rule
    val rule = createAndroidComposeRule<MainActivity>()

    private val container get() = (rule.activity.application as WordHunterApp).container
    private val factory = SessionFactory(BoardGenerator(LanguagePacks.load()))

    @Before
    fun openMenu() {
        runBlocking { container.settings.reset() }
        waitForText("Campanha")
    }

    private fun waitForText(text: String) =
        rule.waitUntil("aparecer \"$text\"", 15_000) { rule.onAllNodesWithText(text).fetchSemanticsNodes().isNotEmpty() }

    private fun waitForBoard() = rule.waitUntil("aparecer a grade", 15_000) { rule.onNodeWithTag(BOARD_TAG).isDisplayed() }

    private fun shot(name: String) = rule.onRoot().captureRoboImage("build/outputs/roborazzi/$name.png")

    private fun click(text: String) = rule.onNodeWithText(text).performScrollTo().performClick()

    private fun drag(board: Board, from: Cell, to: Cell) {
        rule.onNodeWithTag(BOARD_TAG).performTouchInput {
            val cell = width / board.size.toFloat()
            fun at(c: Cell) = Offset((c.col + 0.5f) * cell, (c.row + 0.5f) * cell)
            down(at(from))
            moveTo((at(from) + at(to)) / 2f)
            moveTo(at(to))
            up()
        }
        rule.waitForIdle()
    }

    private fun trace(board: Board, placement: Placement) = drag(board, placement.start, placement.end)

    private fun campaignBoard(level: Int) = factory.campaign(level).game.board

    @Test
    fun `joga um nivel da campanha do menu ao proximo nivel`() {
        shot("menu")
        click("Jogar")
        waitForBoard()
        val board = campaignBoard(1)
        // Um traço errado não encerra nem marca nada.
        drag(board, Cell(0, 0), Cell(0, 1))
        rule.onNodeWithText("0 de 5").assertIsDisplayed()

        board.placements.take(2).forEach { trace(board, it) }
        rule.onNodeWithText("2 de 5").assertIsDisplayed()
        shot("jogo")
        // As restantes por toque nas duas pontas, a segunda delas de trás para a frente.
        board.placements.drop(2).forEach { p ->
            drag(board, p.end, p.end)
            drag(board, p.start, p.start)
        }
        waitForText("Nível 1 completo")
        rule.mainClock.advanceTimeBy(1_000)
        shot("resultado")
        val record = runBlocking { container.players.history.first() }.single()
        assertEquals(5, record.wordsFound)
        assertEquals(1, record.mistakes)

        click("Próximo nível")
        waitForText("Nível 2")
        waitForBoard()
        assertEquals(2, runBlocking { container.players.currentCampaignLevel() })
    }

    @Test
    fun `pausar esconde a grade salva e o menu oferece continuar`() {
        click("Jogar")
        waitForBoard()
        val board = campaignBoard(1)
        trace(board, board.placements.first())
        rule.onNodeWithContentDescription("Pausar").performClick()
        waitForText("Jogo pausado")
        rule.onNodeWithTag(BOARD_TAG).assertDoesNotExist()
        rule.onNodeWithText("Encerrar partida").assertDoesNotExist()
        shot("pausa")
        click("Salvar e sair")
        waitForText("Continuar")
        click("Continuar")
        waitForBoard()
        rule.onNodeWithText("1 de 5").assertIsDisplayed()

        rule.onNodeWithContentDescription("Pausar").performClick()
        waitForText("Recomeçar")
        click("Recomeçar")
        waitForText("0 de 5")
    }

    @Test
    fun `sair do aplicativo pausa a partida sozinho`() {
        click("Jogar")
        waitForBoard()
        rule.activityRule.scenario.moveToState(Lifecycle.State.CREATED)
        rule.activityRule.scenario.moveToState(Lifecycle.State.RESUMED)
        waitForText("Jogo pausado")
        rule.waitUntil(5_000) {
            runBlocking { container.players.savedSession(GameMode.CAMPAIGN) }?.game?.status == GameStatus.PAUSED
        }
    }

    @Test
    fun `girar a tela mantem a partida`() {
        click("Jogar")
        waitForBoard()
        val board = campaignBoard(1)
        trace(board, board.placements.first())
        rule.activityRule.scenario.recreate()
        waitForText("1 de 5")
        rule.onNodeWithText("Jogo pausado").assertDoesNotExist()
        trace(board, board.placements.last())
        waitForText("2 de 5")
    }

    @Test
    fun `classico passa por dificuldade e temas e pode ser encerrado`() {
        click("Desafio infinito")
        waitForText("Clássico")
        shot("infinito")
        rule.onAllNodesWithText("Nova partida")[0].performScrollTo().performClick()
        waitForText("Dificuldade")
        shot("dificuldade")
        click("Normal")
        waitForText("Temas")
        // Desmarcar tudo bloqueia o começo.
        click("Todos os Temas")
        rule.onNodeWithText("Escolha ao menos um tema").assertIsNotEnabled()
        click("Animais")
        click("Frutas")
        shot("temas")
        rule.onNodeWithText("Começar").performClick()
        waitForBoard()
        rule.onNodeWithText("2 temas").assertIsDisplayed()

        rule.onNodeWithContentDescription("Dica", substring = true).performClick()
        rule.waitUntil(5_000) { runBlocking { container.players.savedSession(GameMode.CLASSIC) }?.game?.hinted?.size == 1 }
        val session = assertNotNull(runBlocking { container.players.savedSession(GameMode.CLASSIC) })
        val board = session.game.board
        board.placements.take(4).forEach { trace(board, it) }
        shot("jogo-normal")

        rule.onNodeWithContentDescription("Pausar").performClick()
        waitForText("Encerrar partida")
        click("Encerrar partida")
        waitForText("Partida encerrada")
        val record = runBlocking { container.players.history.first() }.single()
        assertEquals(4, record.wordsFound)
        assertEquals("animais+frutas", record.themes)
        assertNull(runBlocking { container.players.savedSession(GameMode.CLASSIC) })
        click("Próximo tabuleiro")
        waitForBoard()
    }

    @Test
    fun `sobrevivencia passa de tabuleiro e acaba quando o tempo zera`() {
        click("Desafio infinito")
        waitForText("Sobrevivência")
        rule.onAllNodesWithText("Nova partida")[1].performScrollTo().performClick()
        waitForText("Começar")
        rule.onNodeWithText("Começar").performClick()
        waitForBoard()
        waitForText("Tabuleiro 1")
        rule.waitUntil(5_000) { runBlocking { container.players.savedSession(GameMode.SURVIVAL) } != null }
        val board = assertNotNull(runBlocking { container.players.savedSession(GameMode.SURVIVAL) }).game.board
        board.placements.forEach { trace(board, it) }
        waitForText("Tabuleiro 2")
        rule.onNodeWithText("0 de 5").assertIsDisplayed()

        ShadowSystemClock.advanceBy(Duration.ofMinutes(10))
        rule.mainClock.advanceTimeBy(500)
        waitForText("O tempo acabou")
        val record = runBlocking { container.players.history.first() }.single()
        assertEquals(1, record.boards)
        assertEquals(5, record.wordsFound)
        click("Menu")
        waitForText("Campanha")
    }

    @Test
    fun `perfil e configuracoes guardam o que o jogador muda`() {
        rule.onNodeWithContentDescription("Perfil").performClick()
        waitForText("Suas partidas encerradas aparecem aqui.")
        rule.onNode(hasSetTextAction()).performTextInput("Ana")
        rule.waitUntil(5_000) { runBlocking { container.settings.settings.first() }.playerName == "Ana" }
        shot("perfil")
        rule.onNodeWithContentDescription("Voltar").performClick()

        waitForText("Campanha")
        rule.onNodeWithContentDescription("Configurações").performClick()
        waitForText("Aparência")
        click("Escura")
        click("Vibração")
        click("Mostrar o tempo")
        rule.waitUntil(5_000) {
            val s = runBlocking { container.settings.settings.first() }
            s.appearance.name == "DARK" && !s.haptics && !s.showTimer
        }
        rule.waitForIdle()
        shot("configuracoes-escuro")
        rule.onNodeWithContentDescription("Voltar").performClick()
        waitForText("Campanha")
    }

    @Test
    fun `apagar progresso pede confirmacao antes`() {
        runBlocking { container.players.finish(factory.campaign(1).find()) }
        waitForText("Nível 2")
        rule.onNodeWithContentDescription("Configurações").performClick()
        waitForText("Aparência")

        val button = hasText("Apagar progresso") and hasClickAction()
        rule.onNode(button).performScrollTo().performClick()
        rule.onNodeWithText("Cancelar").performClick()
        assertEquals(2, runBlocking { container.players.currentCampaignLevel() })

        rule.onNode(button).performScrollTo().performClick()
        rule.onNodeWithText("Apagar").performClick()
        rule.waitUntil(5_000) { runBlocking { container.players.currentCampaignLevel() } == 1 }
    }
}
