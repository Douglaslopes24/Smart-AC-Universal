package com.wordhunter.app.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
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
import com.wordhunter.app.session.DifficultyChoice
import com.wordhunter.app.session.GameMode
import com.wordhunter.app.ui.components.IconAction
import com.wordhunter.app.ui.components.PrimaryButton
import com.wordhunter.app.ui.components.ScrollScreen
import com.wordhunter.app.ui.components.SecondaryButton
import com.wordhunter.app.ui.components.SoftCard
import com.wordhunter.app.ui.formatNumber
import com.wordhunter.app.ui.label
import com.wordhunter.app.ui.theme.gameColors
import com.wordhunter.engine.dictionary.Theme
import com.wordhunter.engine.dictionary.ThemeSelection

@Composable
fun MenuScreen(
    campaignLevel: Int,
    campaignSaved: Boolean,
    onCampaign: () -> Unit,
    onInfinite: () -> Unit,
    onProfile: () -> Unit,
    onSettings: () -> Unit,
) {
    val cards: @Composable () -> Unit = {
        SoftCard(color = MaterialTheme.gameColors.brand, contentColor = MaterialTheme.gameColors.onBrand, onClick = onCampaign) {
            Text(stringResource(R.string.campaign), style = MaterialTheme.typography.titleMedium)
            Text(stringResource(R.string.campaign_level, campaignLevel), style = MaterialTheme.typography.displaySmall)
            Text(stringResource(R.string.campaign_desc), style = MaterialTheme.typography.bodyMedium)
            Spacer(Modifier.height(16.dp))
            PrimaryButton(
                stringResource(if (campaignSaved) R.string.resume else R.string.play),
                onCampaign,
                colors = ButtonDefaults.buttonColors(MaterialTheme.gameColors.onBrand, MaterialTheme.gameColors.brand),
            )
        }
        SoftCard(onClick = onInfinite) {
            Text(stringResource(R.string.infinite), style = MaterialTheme.typography.titleLarge)
            Text(
                stringResource(R.string.infinite_desc),
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
    BoxWithConstraints(Modifier.fillMaxSize().safeDrawingPadding(), Alignment.TopCenter) {
        val wide = maxWidth > 600.dp
        Column(Modifier.widthIn(max = 1000.dp).fillMaxSize()) {
            Row(Modifier.fillMaxWidth().padding(8.dp), Arrangement.End) {
                IconAction(R.drawable.ic_person, stringResource(R.string.profile), onProfile)
                IconAction(R.drawable.ic_settings, stringResource(R.string.settings), onSettings)
            }
            if (wide) {
                Row(
                    Modifier.weight(1f).padding(horizontal = 32.dp),
                    Arrangement.spacedBy(48.dp),
                    Alignment.CenterVertically,
                ) {
                    Box(Modifier.weight(1f), Alignment.Center) { Logo(1f, Modifier.widthIn(max = 360.dp)) }
                    Column(
                        Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(bottom = 16.dp),
                        Arrangement.spacedBy(12.dp),
                    ) { cards() }
                }
            } else {
                Column(
                    Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal = 20.dp).padding(bottom = 20.dp),
                    Arrangement.spacedBy(12.dp),
                    Alignment.CenterHorizontally,
                ) {
                    Logo(1f, Modifier.widthIn(max = 260.dp))
                    Spacer(Modifier.height(20.dp))
                    cards()
                }
            }
        }
    }
}

@Composable
fun InfiniteScreen(
    saved: Set<GameMode>,
    best: Map<GameMode, Int>,
    onNew: (GameMode) -> Unit,
    onResume: (GameMode) -> Unit,
    onBack: () -> Unit,
) {
    ScrollScreen(stringResource(R.string.infinite), onBack) {
        for ((mode, description) in listOf(
            GameMode.CLASSIC to R.string.classic_desc,
            GameMode.SURVIVAL to R.string.survival_desc,
        )) {
            SoftCard {
                Text(stringResource(mode.label), style = MaterialTheme.typography.headlineSmall)
                Text(stringResource(description), style = MaterialTheme.typography.bodyMedium)
                Text(
                    best[mode]?.let { stringResource(R.string.best_score, formatNumber(it)) } ?: stringResource(R.string.none_yet),
                    Modifier.padding(top = 8.dp),
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                Spacer(Modifier.height(16.dp))
                if (mode in saved) {
                    PrimaryButton(stringResource(R.string.resume), { onResume(mode) })
                    Spacer(Modifier.height(8.dp))
                    SecondaryButton(stringResource(R.string.new_game), { onNew(mode) })
                    Text(
                        stringResource(R.string.new_game_replaces),
                        Modifier.padding(top = 8.dp),
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                } else {
                    PrimaryButton(stringResource(R.string.new_game), { onNew(mode) })
                }
            }
        }
    }
}

@Composable
fun DifficultyScreen(autoSize: Int?, onChoose: (DifficultyChoice) -> Unit, onBack: () -> Unit) {
    ScrollScreen(stringResource(R.string.choose_difficulty), onBack) {
        for (choice in DifficultyChoice.entries) {
            val description = when (choice) {
                DifficultyChoice.EASY -> stringResource(R.string.easy_desc)
                DifficultyChoice.NORMAL -> stringResource(R.string.normal_desc)
                DifficultyChoice.HARD -> stringResource(R.string.hard_desc)
                DifficultyChoice.AUTO -> autoSize?.let { stringResource(R.string.auto_desc, it) }.orEmpty()
            }
            SoftCard(onClick = { onChoose(choice) }) {
                Text(stringResource(choice.label), style = MaterialTheme.typography.titleLarge)
                Text(description, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ThemesScreen(initial: ThemeSelection, onStart: (ThemeSelection) -> Unit, onBack: () -> Unit) {
    var all by rememberSaveable { mutableStateOf(initial is ThemeSelection.All) }
    var chosen by rememberSaveable {
        mutableStateOf<List<String>>(if (initial is ThemeSelection.All) emptyList() else initial.themes.map { it.id })
    }
    val valid = all || chosen.isNotEmpty()

    ScrollScreen(
        stringResource(R.string.choose_themes),
        onBack,
        footer = {
            PrimaryButton(
                stringResource(if (valid) R.string.start else R.string.choose_one_theme),
                { onStart(if (all) ThemeSelection.All else ThemeSelection.Some(chosen.mapNotNull(Theme::fromId))) },
                enabled = valid,
            )
        },
    ) {
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            ThemeChip(stringResource(R.string.all_themes), all) {
                all = !all
                chosen = emptyList()
            }
            for (theme in Theme.entries) {
                ThemeChip(stringResource(theme.label), !all && theme.id in chosen) {
                    chosen = if (theme.id in chosen) chosen - theme.id else chosen + theme.id
                    all = false
                }
            }
        }
    }
}

@Composable
private fun ThemeChip(label: String, selected: Boolean, onClick: () -> Unit) {
    FilterChip(
        selected,
        onClick,
        { Text(label, Modifier.padding(horizontal = 4.dp), style = MaterialTheme.typography.bodyLarge) },
        Modifier.heightIn(min = 48.dp),
        shape = MaterialTheme.shapes.medium,
    )
}
