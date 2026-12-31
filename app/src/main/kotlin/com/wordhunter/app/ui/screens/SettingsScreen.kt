package com.wordhunter.app.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import com.wordhunter.app.BuildConfig
import com.wordhunter.app.R
import com.wordhunter.app.data.Appearance
import com.wordhunter.app.data.Settings
import com.wordhunter.app.ui.components.ScrollScreen
import com.wordhunter.app.ui.components.SecondaryButton

@Composable
fun SettingsScreen(
    settings: Settings,
    onAppearance: (Appearance) -> Unit,
    onHaptics: (Boolean) -> Unit,
    onShowTimer: (Boolean) -> Unit,
    onErase: () -> Unit,
    onBack: () -> Unit,
) {
    var confirming by rememberSaveable { mutableStateOf(false) }
    ScrollScreen(stringResource(R.string.settings), onBack) {
        Text(stringResource(R.string.appearance), style = MaterialTheme.typography.titleMedium)
        val options = listOf(
            Appearance.SYSTEM to R.string.appearance_system,
            Appearance.LIGHT to R.string.appearance_light,
            Appearance.DARK to R.string.appearance_dark,
        )
        SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
            options.forEachIndexed { i, (value, label) ->
                SegmentedButton(
                    settings.appearance == value,
                    { onAppearance(value) },
                    SegmentedButtonDefaults.itemShape(i, options.size),
                    Modifier.heightIn(min = 48.dp),
                    icon = {},
                ) { Text(stringResource(label), maxLines = 1) }
            }
        }
        Toggle(R.string.haptics, R.string.haptics_desc, settings.haptics, onHaptics)
        Toggle(R.string.show_timer, R.string.show_timer_desc, settings.showTimer, onShowTimer)
        Text(stringResource(R.string.erase), Modifier.padding(top = 16.dp), style = MaterialTheme.typography.titleMedium)
        Text(stringResource(R.string.erase_desc), color = MaterialTheme.colorScheme.onSurfaceVariant)
        SecondaryButton(stringResource(R.string.erase), { confirming = true })
        Text(
            stringResource(R.string.version, BuildConfig.VERSION_NAME),
            Modifier.padding(vertical = 16.dp),
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
    if (confirming) {
        AlertDialog(
            onDismissRequest = { confirming = false },
            confirmButton = {
                TextButton({ confirming = false; onErase() }) {
                    Text(stringResource(R.string.erase_action), color = MaterialTheme.colorScheme.error)
                }
            },
            dismissButton = { TextButton({ confirming = false }) { Text(stringResource(R.string.cancel)) } },
            text = { Text(stringResource(R.string.erase_confirm), style = MaterialTheme.typography.bodyLarge) },
        )
    }
}

@Composable
private fun Toggle(title: Int, description: Int, checked: Boolean, onChange: (Boolean) -> Unit) {
    Row(
        Modifier.fillMaxWidth().toggleable(checked, role = Role.Switch, onValueChange = onChange).padding(vertical = 8.dp),
        Arrangement.spacedBy(16.dp),
        Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text(stringResource(title), style = MaterialTheme.typography.titleMedium)
            Text(stringResource(description), style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Switch(checked, onCheckedChange = null)
    }
}
