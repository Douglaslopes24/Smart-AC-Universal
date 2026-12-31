package com.wordhunter.app

import androidx.compose.material3.Surface
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onRoot
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.github.takahirom.roborazzi.captureRoboImage
import com.wordhunter.app.ui.screens.LoadingViewModel
import com.wordhunter.app.ui.screens.SplashScreen
import com.wordhunter.app.ui.theme.WordHunterTheme
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import kotlin.test.assertEquals
import kotlin.test.assertFalse

@RunWith(AndroidJUnit4::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(qualifiers = "w400dp-h860dp-xhdpi")
class SplashScreenTest {
    @get:Rule
    val rule = createComposeRule()

    @Test
    fun `abertura termina so depois de carregar tudo`() {
        val loading = LoadingViewModel(ApplicationProvider.getApplicationContext<WordHunterApp>().container)
        var ready = false
        rule.mainClock.autoAdvance = false
        rule.setContent {
            WordHunterTheme(dark = false) { Surface { SplashScreen(loading, onReady = { ready = true }) } }
        }
        rule.waitUntil(15_000) {
            org.robolectric.shadows.ShadowLooper.idleMainLooper()
            loading.state.value.step == LoadingViewModel.Step.READY
        }
        assertFalse(ready)
        rule.mainClock.advanceTimeBy(200)
        rule.onNodeWithContentDescription("Word Hunter").assertExists()
        rule.onRoot().captureRoboImage("build/outputs/roborazzi/abertura.png")
        rule.mainClock.advanceTimeBy(1_000)
        assertEquals(true, ready)
        assertFalse(loading.state.value.failed)
    }
}
