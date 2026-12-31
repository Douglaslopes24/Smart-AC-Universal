package com.wordhunter.app

import androidx.compose.ui.test.getBoundsInRoot
import androidx.compose.ui.test.isDisplayed
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.height
import androidx.compose.ui.unit.width
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.github.takahirom.roborazzi.captureRoboImage
import com.wordhunter.app.session.GameMode
import com.wordhunter.app.session.SessionFactory
import com.wordhunter.app.ui.game.BOARD_TAG
import com.wordhunter.engine.board.BoardGenerator
import com.wordhunter.engine.dictionary.LanguagePacks
import kotlinx.coroutines.runBlocking
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import kotlin.test.assertTrue

/** Abre um nível avançado, com grade 14x14 e 16 palavras, em telas de vários formatos. */
@RunWith(AndroidJUnit4::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
class AdaptiveLayoutTest {
    @get:Rule
    val rule = createAndroidComposeRule<MainActivity>()

    private val container get() = (rule.activity.application as WordHunterApp).container

    @Before
    fun saveHardLevel() {
        runBlocking {
            container.settings.reset()
            container.players.save(SessionFactory(BoardGenerator(LanguagePacks.load())).campaign(5_001).find(5))
        }
        rule.waitUntil(15_000) { rule.onAllNodesWithText("Continuar").fetchSemanticsNodes().isNotEmpty() }
    }

    private fun check(name: String, wide: Boolean, minCell: Float) {
        rule.onRoot().captureRoboImage("build/outputs/roborazzi/$name-menu.png")
        rule.onNodeWithText("Continuar").performScrollTo().performClick()
        rule.waitUntil(15_000) { rule.onNodeWithTag(BOARD_TAG).isDisplayed() }
        rule.onRoot().captureRoboImage("build/outputs/roborazzi/$name-jogo.png")

        val screen = rule.onRoot().getBoundsInRoot()
        val board = rule.onNodeWithTag(BOARD_TAG).getBoundsInRoot()
        assertTrue(board.left >= 0.dp && board.right <= screen.right && board.bottom <= screen.bottom, "Grade cortada: $board")
        assertTrue((board.width - board.height).value in -1f..1f, "Grade não é quadrada: $board")
        assertTrue(board.width.value / 14 >= minCell, "Letras pequenas demais: ${board.width.value / 14} dp")

        // Os controles ficam ao lado da grade na paisagem e acima dela no retrato.
        val pause = rule.onNodeWithContentDescription("Pausar").getBoundsInRoot()
        assertTrue(if (wide) pause.left >= board.right else pause.bottom <= board.top, "Controles sobre a grade: $pause")
        rule.onNodeWithContentDescription("Pausar").performClick()
        rule.waitUntil(5_000) { rule.onAllNodesWithText("Salvar e sair").fetchSemanticsNodes().isNotEmpty() }
        rule.onNodeWithText("Salvar e sair").performScrollTo().performClick()
        rule.waitUntil(5_000) { runBlocking { container.players.savedSession(GameMode.CAMPAIGN) } != null }
    }

    @Test
    @Config(qualifiers = "w320dp-h568dp-xhdpi")
    fun `celular pequeno em retrato`() = check("celular-pequeno", wide = false, minCell = 20f)

    @Test
    @Config(qualifiers = "w800dp-h360dp-land-xhdpi")
    fun `celular em paisagem`() = check("celular-paisagem", wide = true, minCell = 22f)

    @Test
    @Config(qualifiers = "w800dp-h1280dp-xhdpi")
    fun `tablet em retrato`() = check("tablet-retrato", wide = false, minCell = 40f)

    @Test
    @Config(qualifiers = "w1280dp-h800dp-land-xhdpi")
    fun `tablet em paisagem`() = check("tablet-paisagem", wide = true, minCell = 40f)
}
