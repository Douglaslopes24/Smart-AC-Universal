package com.wordhunter.app.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.wordhunter.app.R
import com.wordhunter.app.data.GameRecord
import com.wordhunter.app.data.PlayerStats
import com.wordhunter.app.data.SettingsRepository
import com.wordhunter.app.session.DifficultyChoice
import com.wordhunter.app.session.GameMode
import com.wordhunter.app.ui.components.ScrollScreen
import com.wordhunter.app.ui.components.SoftCard
import com.wordhunter.app.ui.components.Stat
import com.wordhunter.app.ui.formatDuration
import com.wordhunter.app.ui.formatNumber
import com.wordhunter.app.ui.label
import java.text.DateFormat
import java.util.Date

@Composable
fun ProfileScreen(
    name: String,
    stats: PlayerStats,
    best: Map<GameMode, Int>,
    history: List<GameRecord>,
    onName: (String) -> Unit,
    onBack: () -> Unit,
) {
    ScrollScreen(stringResource(R.string.profile), onBack) {
        // O texto digitado fica aqui: ler de volta do disco a cada letra moveria o cursor.
        var typed by rememberSaveable { mutableStateOf(name) }
        OutlinedTextField(
            typed,
            { if (it.length <= SettingsRepository.MAX_NAME_LENGTH) { typed = it; onName(it) } },
            Modifier.fillMaxWidth(),
            label = { Text(stringResource(R.string.player_name)) },
            singleLine = true,
            shape = MaterialTheme.shapes.small,
        )
        SoftCard {
            Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) {
                Stat(stringResource(R.string.stat_games), formatNumber(stats.games))
                Stat(stringResource(R.string.stat_words), formatNumber(stats.words))
                Stat(stringResource(R.string.stat_time), formatDuration(stats.timeMs))
            }
        }
        if (best.isNotEmpty()) {
            Section(R.string.records)
            for (mode in GameMode.entries) best[mode]?.let { Line(stringResource(mode.label), formatNumber(it)) }
        }
        Section(R.string.history)
        if (history.isEmpty()) {
            Text(stringResource(R.string.history_empty), color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        val dates = DateFormat.getDateTimeInstance(DateFormat.SHORT, DateFormat.SHORT)
        for (record in history) {
            val mode = GameMode.fromId(record.mode) ?: continue
            val detail = when (mode) {
                GameMode.CAMPAIGN -> stringResource(R.string.campaign_level, record.level)
                GameMode.CLASSIC -> record.difficulty?.let(DifficultyChoice::fromId)?.let { stringResource(it.label) }
                GameMode.SURVIVAL -> null
            }
            Line(
                listOfNotNull(stringResource(mode.label), detail).joinToString(" · "),
                stringResource(R.string.points, formatNumber(record.score)),
                dates.format(Date(record.finishedAt)),
            )
        }
    }
}

@Composable
private fun Section(title: Int) =
    Text(stringResource(title), Modifier.padding(top = 12.dp), style = MaterialTheme.typography.titleMedium)

@Composable
private fun Line(title: String, value: String, detail: String? = null) {
    Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(12.dp), Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(title)
            if (detail != null) {
                Text(detail, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        Text(value, style = MaterialTheme.typography.titleSmall)
    }
}
