package com.wordhunter.app.ui.game

import androidx.activity.compose.BackHandler
import androidx.activity.compose.LocalActivity
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.min
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.repeatOnLifecycle
import com.wordhunter.app.R
import com.wordhunter.app.data.Settings
import com.wordhunter.app.session.GameMode
import com.wordhunter.app.session.Session
import com.wordhunter.app.ui.components.IconAction
import com.wordhunter.app.ui.components.PrimaryButton
import com.wordhunter.app.ui.components.SecondaryButton
import com.wordhunter.app.ui.components.Stat
import com.wordhunter.app.ui.formatDuration
import com.wordhunter.app.ui.formatNumber
import com.wordhunter.app.ui.label
import com.wordhunter.app.ui.theme.gameColors
import com.wordhunter.app.ui.themesLabel
import com.wordhunter.engine.board.Board
import com.wordhunter.engine.game.FoundWord
import com.wordhunter.engine.game.GameStatus
import com.wordhunter.engine.game.SelectionOutcome
import kotlinx.coroutines.delay

private const val TICK_MS = 100L

@Composable
fun GameScreen(viewModel: GameViewModel, settings: Settings, onFinished: (String) -> Unit, onExit: () -> Unit) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val session = state.session
    val currentOnFinished by rememberUpdatedState(onFinished)

    LaunchedEffect(state.finishedId) { state.finishedId?.let(currentOnFinished) }

    // O relógio só anda com a tela em primeiro plano; ao sair dela a partida pausa sozinha.
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    LaunchedEffect(viewModel, lifecycle) {
        lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) {
            while (true) {
                viewModel.tick()
                delay(TICK_MS)
            }
        }
    }
    val activity = LocalActivity.current
    LifecycleEventEffect(Lifecycle.Event.ON_PAUSE) {
        // Girar o aparelho recria a tela, mas o jogador não saiu dela.
        if (activity?.isChangingConfigurations != true) viewModel.pause()
    }
    BackHandler(enabled = session?.game?.status == GameStatus.PLAYING, onBack = viewModel::pause)

    val haptic = LocalHapticFeedback.current
    LaunchedEffect(state.feedback) {
        val outcome = state.feedback?.outcome ?: return@LaunchedEffect
        if (settings.haptics) {
            haptic.performHapticFeedback(
                if (outcome == SelectionOutcome.FOUND) HapticFeedbackType.Confirm else HapticFeedbackType.Reject,
            )
        }
    }

    if (session == null) {
        Box(Modifier.fillMaxSize(), Alignment.Center) { CircularProgressIndicator() }
        return
    }
    val paused = session.game.status == GameStatus.PAUSED
    Box(Modifier.fillMaxSize()) {
        // Pausado, o tabuleiro some: senão daria para procurar com o relógio parado.
        if (!paused) {
            GameContent(session, settings.showTimer, viewModel)
        }
        AnimatedVisibility(paused, enter = fadeIn(), exit = fadeOut()) {
            PausePanel(session, viewModel::resume, viewModel::restart, viewModel::endGame, onExit)
        }
    }
}

@Composable
private fun GameContent(session: Session, showTimer: Boolean, viewModel: GameViewModel) {
    BoxWithConstraints(Modifier.fillMaxSize().safeDrawingPadding().padding(horizontal = 12.dp, vertical = 8.dp), Alignment.Center) {
        val playing = session.game.status == GameStatus.PLAYING
        val board: @Composable (Modifier) -> Unit = { 
            session.game.run { BoardView(board, found, hinted, playing, viewModel::select, it) }
        }
        if (maxWidth > maxHeight) {
            val side = min(maxHeight, maxWidth * 0.6f)
            Row(Modifier.widthIn(max = side + 420.dp).fillMaxHeight(), Arrangement.spacedBy(20.dp), Alignment.CenterVertically) {
                board(Modifier.size(side))
                Column(Modifier.weight(1f).fillMaxHeight(), Arrangement.spacedBy(12.dp)) {
                    TopBar(session, playing, viewModel)
                    Stats(session, showTimer)
                    WordList(session.game.board, session.game.found, Modifier.weight(1f))
                }
            }
        } else {
            val side = min(maxWidth, maxHeight * 0.62f)
            Column(Modifier.widthIn(max = side).fillMaxHeight(), Arrangement.spacedBy(12.dp), Alignment.CenterHorizontally) {
                TopBar(session, playing, viewModel)
                Stats(session, showTimer)
                board(Modifier.size(side))
                WordList(session.game.board, session.game.found, Modifier.weight(1f))
            }
        }
    }
}

@Composable
private fun TopBar(session: Session, playing: Boolean, viewModel: GameViewModel) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        IconAction(R.drawable.ic_pause, stringResource(R.string.pause), viewModel::pause, enabled = playing)
        Column(Modifier.weight(1f), horizontalAlignment = Alignment.CenterHorizontally) {
            Text(title(session), style = MaterialTheme.typography.titleMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(
                themesLabel(session.themes),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
        IconAction(R.drawable.ic_hint, stringResource(R.string.hint), viewModel::hint, enabled = session.game.nextHint() != null)
    }
}

@Composable
private fun title(session: Session): String = when (session.mode) {
    GameMode.CAMPAIGN -> stringResource(R.string.campaign_level, session.level)
    GameMode.CLASSIC -> stringResource(session.choice?.label ?: R.string.classic)
    GameMode.SURVIVAL -> stringResource(R.string.board_number, session.level)
}

@Composable
private fun Stats(session: Session, showTimer: Boolean) {
    val game = session.game
    Row(Modifier.fillMaxWidth().padding(horizontal = 12.dp), Arrangement.SpaceBetween) {
        Stat(stringResource(R.string.score), formatNumber(session.totals.score))
        val left = game.timeLeftMs
        if (left != null) {
            // Arredonda para cima, para "0:00" só aparecer quando o tempo acaba mesmo.
            Stat(stringResource(R.string.time_left), formatDuration(left + 999))
        } else if (showTimer) {
            Stat(stringResource(R.string.time), formatDuration(game.elapsedMs))
        }
        Stat(
            stringResource(R.string.words),
            stringResource(R.string.words_progress, game.found.size, game.board.placements.size),
        )
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun WordList(board: Board, foundWords: List<FoundWord>, modifier: Modifier = Modifier) {
    val markers = MaterialTheme.gameColors.markers
    FlowRow(
        modifier.fillMaxWidth().verticalScroll(rememberScrollState()),
        Arrangement.spacedBy(6.dp, Alignment.CenterHorizontally),
        Arrangement.spacedBy(6.dp),
    ) {
        for (placement in board.placements) {
            val index = foundWords.indexOfFirst { it.placement == placement }
            val found = index >= 0
            val word = placement.word.display
            val description = if (found) stringResource(R.string.word_found_description, word) else word
            Text(
                word,
                Modifier
                    .background(if (found) markers[index % markers.size] else Color.Transparent, CircleShape)
                    .padding(horizontal = 10.dp, vertical = 4.dp)
                    .semantics {
                        contentDescription = description
                        if (found) liveRegion = LiveRegionMode.Polite
                    },
                style = MaterialTheme.typography.bodyLarge,
                textDecoration = if (found) TextDecoration.LineThrough else null,
                color = MaterialTheme.colorScheme.onSurface,
            )
        }
    }
}

@Composable
private fun PausePanel(session: Session, onResume: () -> Unit, onRestart: () -> Unit, onEnd: () -> Unit, onExit: () -> Unit) {
    Box(Modifier.fillMaxSize().safeDrawingPadding().padding(24.dp), Alignment.Center) {
        Column(
            Modifier.widthIn(max = 360.dp).verticalScroll(rememberScrollState()),
            Arrangement.spacedBy(12.dp),
            Alignment.CenterHorizontally,
        ) {
            Text(
                stringResource(R.string.paused),
                Modifier.semantics { heading() },
                style = MaterialTheme.typography.headlineMedium,
                textAlign = TextAlign.Center,
            )
            Text(
                title(session) + " · " + themesLabel(session.themes),
                Modifier.padding(bottom = 16.dp),
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                textAlign = TextAlign.Center,
            )
            PrimaryButton(stringResource(R.string.resume), onResume)
            SecondaryButton(stringResource(R.string.restart), onRestart)
            // Na campanha não há o que encerrar: o nível fica esperando.
            if (session.mode != GameMode.CAMPAIGN) SecondaryButton(stringResource(R.string.end_game), onEnd)
            SecondaryButton(stringResource(R.string.save_and_exit), onExit)
        }
    }
}
