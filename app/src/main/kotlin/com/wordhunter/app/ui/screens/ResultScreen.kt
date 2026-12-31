package com.wordhunter.app.ui.screens

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.tween
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.wordhunter.app.R
import com.wordhunter.app.data.GameRecord
import com.wordhunter.app.data.PlayerRepository
import com.wordhunter.app.session.GameMode
import com.wordhunter.app.ui.components.PrimaryButton
import com.wordhunter.app.ui.components.SecondaryButton
import com.wordhunter.app.ui.components.SoftCard
import com.wordhunter.app.ui.components.Stat
import com.wordhunter.app.ui.formatDuration
import com.wordhunter.app.ui.formatNumber

data class GameResult(val record: GameRecord, val previousBest: Int?)

@Composable
fun ResultRoute(recordId: String, players: PlayerRepository, onAgain: (GameRecord) -> Unit, onMenu: () -> Unit) {
    val result by produceState<GameResult?>(null, recordId) {
        value = players.record(recordId)?.let { GameResult(it, players.bestScoreBefore(it)) }
        if (value == null) onMenu()
    }
    result?.let { ResultScreen(it, { onAgain(it.record) }, onMenu) }
}

@Composable
fun ResultScreen(result: GameResult, onAgain: () -> Unit, onMenu: () -> Unit) {
    val record = result.record
    val mode = GameMode.fromId(record.mode)
    val shownScore = remember(record.id) { Animatable(0f) }
    LaunchedEffect(record.id) { shownScore.animateTo(record.score.toFloat(), tween(700)) }

    Box(Modifier.fillMaxSize().safeDrawingPadding(), Alignment.Center) {
        Column(
            Modifier.widthIn(max = 480.dp).verticalScroll(rememberScrollState()).padding(24.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Text(
                when {
                    record.completed && mode == GameMode.CAMPAIGN -> stringResource(R.string.result_level_completed, record.level)
                    record.completed -> stringResource(R.string.result_completed)
                    mode == GameMode.SURVIVAL -> stringResource(R.string.result_time_up)
                    else -> stringResource(R.string.result_ended)
                },
                style = MaterialTheme.typography.headlineSmall,
                textAlign = TextAlign.Center,
            )
            if (mode != GameMode.SURVIVAL) Stars(record.stars)
            Spacer(Modifier.height(12.dp))
            Text(formatNumber(shownScore.value.toInt()), style = MaterialTheme.typography.displayLarge.copy(fontFamily = MaterialTheme.typography.displaySmall.fontFamily, fontWeight = MaterialTheme.typography.displaySmall.fontWeight))
            // Comparar pontos só faz sentido entre partidas do mesmo tipo; níveis da campanha variam.
            if (mode != GameMode.CAMPAIGN && result.previousBest != null) {
                val isBest = record.score > result.previousBest
                Text(
                    if (isBest) stringResource(R.string.result_new_best) else stringResource(R.string.result_best, formatNumber(result.previousBest)),
                    color = if (isBest) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
                    style = MaterialTheme.typography.titleMedium,
                )
            }
            Spacer(Modifier.height(24.dp))
            SoftCard {
                Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) {
                    if (mode == GameMode.SURVIVAL) Stat(stringResource(R.string.result_boards), record.boards.toString())
                    Stat(stringResource(R.string.words), record.wordsFound.toString())
                    Stat(stringResource(R.string.time), formatDuration(record.elapsedMs))
                    Stat(stringResource(R.string.result_hints), record.hints.toString())
                    if (mode != GameMode.SURVIVAL) Stat(stringResource(R.string.result_mistakes), record.mistakes.toString())
                }
            }
            Spacer(Modifier.height(24.dp))
            PrimaryButton(
                stringResource(
                    when (mode) {
                        GameMode.CAMPAIGN -> R.string.next_level
                        GameMode.CLASSIC -> R.string.next_board
                        else -> R.string.play_again
                    },
                ),
                onAgain,
            )
            Spacer(Modifier.height(12.dp))
            SecondaryButton(stringResource(R.string.menu), onMenu)
        }
    }
}

@Composable
private fun Stars(count: Int) {
    val description = stringResource(R.string.stars_description, count)
    Row(Modifier.padding(top = 16.dp).semantics { contentDescription = description }, Arrangement.spacedBy(4.dp)) {
        repeat(3) { i ->
            Icon(
                painterResource(R.drawable.ic_star),
                contentDescription = null,
                modifier = Modifier.size(48.dp),
                tint = if (i < count) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.outlineVariant,
            )
        }
    }
}
