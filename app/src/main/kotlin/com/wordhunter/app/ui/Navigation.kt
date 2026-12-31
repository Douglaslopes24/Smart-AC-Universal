package com.wordhunter.app.ui

import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.runtime.rememberCoroutineScope
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.compose.dropUnlessResumed
import androidx.lifecycle.createSavedStateHandle
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.navigation.NavHostController
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import androidx.navigation.toRoute
import com.wordhunter.app.AppContainer
import com.wordhunter.app.data.GameRecord
import com.wordhunter.app.data.PlayerStats
import com.wordhunter.app.data.Settings
import com.wordhunter.app.session.DifficultyChoice
import com.wordhunter.app.session.GameMode
import com.wordhunter.app.ui.game.GameRequest
import com.wordhunter.app.ui.game.GameScreen
import com.wordhunter.app.ui.game.GameViewModel
import com.wordhunter.app.ui.screens.DifficultyScreen
import com.wordhunter.app.ui.screens.InfiniteScreen
import com.wordhunter.app.ui.screens.LoadingViewModel
import com.wordhunter.app.ui.screens.MenuScreen
import com.wordhunter.app.ui.screens.ProfileScreen
import com.wordhunter.app.ui.screens.ResultRoute
import com.wordhunter.app.ui.screens.SettingsScreen
import com.wordhunter.app.ui.screens.SplashScreen
import com.wordhunter.app.ui.screens.ThemesScreen
import com.wordhunter.engine.dictionary.ThemeSelection
import kotlinx.coroutines.launch
import kotlinx.serialization.Serializable

// Não podem ser private: a serialização lê estas classes por reflexão e o app fecharia ao abrir.
@Serializable internal object SplashRoute
@Serializable internal object MenuRoute
@Serializable internal object InfiniteRoute
@Serializable internal object DifficultyRoute
@Serializable internal object ProfileRoute
@Serializable internal object SettingsRoute

/** Os textos são os `id` estáveis dos enums; vazio quer dizer "não se aplica". */
@Serializable internal data class ThemesRoute(val mode: String, val choice: String = "")
@Serializable internal data class GameRoute(
    val mode: String,
    val choice: String = "",
    val themes: String = "todos",
    val resume: Boolean = false,
)
@Serializable internal data class ResultRouteArgs(val recordId: String)

internal fun GameRoute.toRequest() = GameRequest(
    mode = GameMode.fromId(mode) ?: GameMode.CAMPAIGN,
    choice = DifficultyChoice.fromId(choice),
    themes = ThemeSelection.fromId(themes) ?: ThemeSelection.All,
    resume = resume,
)

@Composable
fun WordHunterNavHost(container: AppContainer, settings: Settings, navController: NavHostController = rememberNavController()) {
    val players = container.players
    val scope = rememberCoroutineScope()

    fun backToMenu() = navController.navigate(MenuRoute) {
        popUpTo(navController.graph.id) { inclusive = true }
        launchSingleTop = true
    }

    fun play(route: GameRoute) = navController.navigate(route) { popUpTo<MenuRoute>() }

    fun again(record: GameRecord) =
        play(GameRoute(record.mode, record.difficulty.orEmpty(), record.themes))

    NavHost(
        navController,
        startDestination = SplashRoute,
        enterTransition = { fadeIn() + slideInHorizontally { it / 8 } },
        exitTransition = { fadeOut() },
        popEnterTransition = { fadeIn() },
        popExitTransition = { fadeOut() + slideOutHorizontally { it / 8 } },
    ) {
        composable<SplashRoute> {
            SplashScreen(viewModel { LoadingViewModel(container) }, onReady = ::backToMenu)
        }
        composable<MenuRoute> {
            val level by players.campaignLevel.collectAsStateWithLifecycle(1)
            val saved by players.savedModes.collectAsStateWithLifecycle(emptySet())
            MenuScreen(
                campaignLevel = level,
                campaignSaved = GameMode.CAMPAIGN in saved,
                onCampaign = dropUnlessResumed { play(GameRoute(GameMode.CAMPAIGN.id, resume = true)) },
                onInfinite = dropUnlessResumed { navController.navigate(InfiniteRoute) },
                onProfile = dropUnlessResumed { navController.navigate(ProfileRoute) },
                onSettings = dropUnlessResumed { navController.navigate(SettingsRoute) },
            )
        }
        composable<InfiniteRoute> {
            val saved by players.savedModes.collectAsStateWithLifecycle(emptySet())
            val best by players.bestScores.collectAsStateWithLifecycle(emptyMap())
            InfiniteScreen(
                saved,
                best,
                onNew = { mode ->
                    navController.navigate(if (mode == GameMode.CLASSIC) DifficultyRoute else ThemesRoute(mode.id)) {
                        launchSingleTop = true
                    }
                },
                onResume = { play(GameRoute(it.id, resume = true)) },
                onBack = dropUnlessResumed { navController.popBackStack() },
            )
        }
        composable<DifficultyRoute> {
            val size by produceState<Int?>(null) { value = players.skill().spec.size }
            DifficultyScreen(
                size,
                onChoose = { navController.navigate(ThemesRoute(GameMode.CLASSIC.id, it.id)) { launchSingleTop = true } },
                onBack = dropUnlessResumed { navController.popBackStack() },
            )
        }
        composable<ThemesRoute> { entry ->
            val route = entry.toRoute<ThemesRoute>()
            ThemesScreen(
                settings.lastThemes,
                onStart = { themes ->
                    scope.launch { container.settings.setLastThemes(themes) }
                    play(GameRoute(route.mode, route.choice, themes.id))
                },
                onBack = dropUnlessResumed { navController.popBackStack() },
            )
        }
        composable<GameRoute> { entry ->
            val request = entry.toRoute<GameRoute>().toRequest()
            val game = viewModel {
                GameViewModel(
                    request, players, { container.sessions }, createSavedStateHandle(),
                    container.elapsedRealtime, container.appScope,
                )
            }
            GameScreen(
                game,
                settings,
                onFinished = { id -> navController.navigate(ResultRouteArgs(id)) { popUpTo<MenuRoute>() } },
                onExit = ::backToMenu,
            )
        }
        composable<ResultRouteArgs> { entry ->
            ResultRoute(entry.toRoute<ResultRouteArgs>().recordId, players, ::again, ::backToMenu)
        }
        composable<ProfileRoute> {
            val stats by players.stats.collectAsStateWithLifecycle(PlayerStats(0, 0, 0))
            val best by players.bestScores.collectAsStateWithLifecycle(emptyMap())
            val history by players.history.collectAsStateWithLifecycle(emptyList())
            ProfileScreen(
                settings.playerName, stats, best, history,
                onName = { container.appScope.launch { container.settings.setPlayerName(it) } },
                onBack = dropUnlessResumed { navController.popBackStack() },
            )
        }
        composable<SettingsRoute> {
            val repository = container.settings
            SettingsScreen(
                settings,
                onAppearance = { scope.launch { repository.setAppearance(it) } },
                onHaptics = { scope.launch { repository.setHaptics(it) } },
                onShowTimer = { scope.launch { repository.setShowTimer(it) } },
                onErase = { container.appScope.launch { players.eraseEverything() } },
                onBack = dropUnlessResumed { navController.popBackStack() },
            )
        }
    }
}
