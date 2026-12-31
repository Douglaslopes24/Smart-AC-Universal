package com.wordhunter.app.ui.screens

import androidx.annotation.StringRes
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.lifecycle.ViewModel
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewModelScope
import com.wordhunter.app.AppContainer
import com.wordhunter.app.R
import com.wordhunter.app.ui.components.PrimaryButton
import com.wordhunter.app.ui.theme.Lexend
import com.wordhunter.app.ui.theme.gameColors
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** Abertura do jogo. O progresso só avança quando a tarefa anterior termina de verdade. */
class LoadingViewModel(private val container: AppContainer) : ViewModel() {
    enum class Step(@param:StringRes val label: Int) {
        SETTINGS(R.string.loading_settings),
        DICTIONARY(R.string.loading_dictionary),
        SAVED_GAMES(R.string.loading_check),
        READY(R.string.loading_ready),
    }

    data class State(val step: Step = Step.SETTINGS, val failed: Boolean = false) {
        val progress: Float get() = step.ordinal / (Step.entries.size - 1f)
    }

    private val _state = MutableStateFlow(State())
    val state = _state.asStateFlow()

    init {
        load()
    }

    fun load() {
        viewModelScope.launch {
            try {
                _state.value = State(Step.SETTINGS)
                container.settings.settings.first()
                _state.value = State(Step.DICTIONARY)
                withContext(Dispatchers.Default) { container.sessions }
                _state.value = State(Step.SAVED_GAMES)
                container.players.checkSavedGames()
                _state.value = State(Step.READY)
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                // Disco cheio ou banco corrompido: melhor avisar do que fechar sozinho.
                _state.value = _state.value.copy(failed = true)
            }
        }
    }
}

private val LOGO = listOf("KEAMOZ", "XWORDI", "HUNTER", "ASLUPB")

@Composable
fun SplashScreen(viewModel: LoadingViewModel, onReady: () -> Unit) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val shown by animateFloatAsState(state.progress, tween(LOGO_ANIMATION_MS), label = "progresso")
    LaunchedEffect(shown) { if (shown >= 1f) onReady() }

    Box(Modifier.fillMaxSize().safeDrawingPadding().padding(24.dp), Alignment.Center) {
        Column(
            Modifier.widthIn(max = 320.dp).verticalScroll(rememberScrollState()),
            Arrangement.spacedBy(28.dp),
            Alignment.CenterHorizontally,
        ) {
            Logo(shown, Modifier.widthIn(max = 280.dp).fillMaxWidth())
            if (state.failed) {
                Text(stringResource(R.string.loading_failed), textAlign = TextAlign.Center)
                PrimaryButton(stringResource(R.string.retry), viewModel::load)
            } else {
                LinearProgressIndicator(
                    progress = { shown },
                    modifier = Modifier.fillMaxWidth().height(8.dp),
                    trackColor = MaterialTheme.colorScheme.surfaceContainerHighest,
                    strokeCap = StrokeCap.Round,
                    drawStopIndicator = {},
                )
                Text(
                    stringResource(state.step.label),
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
    }
}

/** Marca do jogo: uma grade em que WORD e depois HUNTER são marcadas conforme [progress] avança. */
@Composable
fun Logo(progress: Float, modifier: Modifier = Modifier) {
    val name = stringResource(R.string.app_name)
    val measurer = rememberTextMeasurer(cacheSize = 32)
    val density = LocalDensity.current
    val colors = MaterialTheme.colorScheme
    val brand = MaterialTheme.gameColors.brand
    val onBrand = MaterialTheme.gameColors.onBrand
    val faded = remember(colors) { colors.onSurfaceVariant.copy(alpha = 0.45f) }
    Canvas(modifier.aspectRatio(6f / 4f).semantics { contentDescription = name }) {
        val cell = size.width / 6
        fun mark(row: Int, firstCol: Int, lastCol: Int, amount: Float, color: androidx.compose.ui.graphics.Color) {
            if (amount <= 0f) return
            val start = Offset((firstCol + 0.5f) * cell, (row + 0.5f) * cell)
            drawLine(color, start, start + Offset((lastCol - firstCol) * cell * amount, 0f), cell * 0.8f, StrokeCap.Round)
        }
        val word = (progress * 2).coerceIn(0f, 1f)
        val hunter = (progress * 2 - 1).coerceIn(0f, 1f)
        mark(1, 1, 4, word, brand)
        mark(2, 0, 5, hunter, colors.primary)
        val style = TextStyle(fontFamily = Lexend, fontWeight = FontWeight.Bold, fontSize = with(density) { (cell * 0.56f).toSp() })
        LOGO.forEachIndexed { row, letters ->
            letters.forEachIndexed { col, letter ->
                val color = when {
                    row == 1 && col in 1..4 && word >= (col - 1) / 3f && word > 0f -> onBrand
                    row == 2 && hunter >= col / 5f && hunter > 0f -> colors.onPrimary
                    else -> faded
                }
                val text = measurer.measure(letter.toString(), style)
                drawText(
                    text, color,
                    Offset((col + 0.5f) * cell - text.size.width / 2f, (row + 0.5f) * cell - text.size.height / 2f),
                )
            }
        }
    }
}

private const val LOGO_ANIMATION_MS = 450
