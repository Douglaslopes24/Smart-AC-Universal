package com.wordhunter.app.ui

import androidx.annotation.StringRes
import androidx.compose.runtime.Composable
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import com.wordhunter.app.R
import com.wordhunter.app.session.DifficultyChoice
import com.wordhunter.app.session.GameMode
import com.wordhunter.engine.dictionary.Theme
import com.wordhunter.engine.dictionary.ThemeSelection
import java.text.NumberFormat
import java.util.Locale

@get:StringRes
val Theme.label: Int
    get() = when (this) {
        Theme.ANIMALS -> R.string.theme_animals
        Theme.FRUITS -> R.string.theme_fruits
        Theme.COUNTRIES -> R.string.theme_countries
        Theme.CITIES -> R.string.theme_cities
        Theme.TECHNOLOGY -> R.string.theme_technology
        Theme.SPORTS -> R.string.theme_sports
        Theme.MOVIES -> R.string.theme_movies
        Theme.SERIES -> R.string.theme_series
        Theme.NATURE -> R.string.theme_nature
        Theme.PROFESSIONS -> R.string.theme_professions
        Theme.FOOD -> R.string.theme_food
        Theme.VEHICLES -> R.string.theme_vehicles
        Theme.HUMAN_BODY -> R.string.theme_human_body
        Theme.HISTORY -> R.string.theme_history
        Theme.SCIENCE -> R.string.theme_science
        Theme.GAMES -> R.string.theme_games
        Theme.MUSIC -> R.string.theme_music
        Theme.OBJECTS -> R.string.theme_objects
    }

@get:StringRes
val GameMode.label: Int
    get() = when (this) {
        GameMode.CAMPAIGN -> R.string.campaign
        GameMode.CLASSIC -> R.string.classic
        GameMode.SURVIVAL -> R.string.survival
    }

@get:StringRes
val DifficultyChoice.label: Int
    get() = when (this) {
        DifficultyChoice.EASY -> R.string.easy
        DifficultyChoice.NORMAL -> R.string.normal
        DifficultyChoice.HARD -> R.string.hard
        DifficultyChoice.AUTO -> R.string.auto
    }

@Composable
fun themesLabel(selection: ThemeSelection): String = when {
    selection is ThemeSelection.All -> stringResource(R.string.all_themes)
    selection.themes.size == 1 -> stringResource(selection.themes.single().label)
    else -> pluralStringResource(R.plurals.themes_chosen, selection.themes.size, selection.themes.size)
}

fun formatNumber(value: Int): String = NumberFormat.getIntegerInstance(Locale.forLanguageTag("pt-BR")).format(value)

/** "1:05" ou "2:03:09". */
fun formatDuration(ms: Long): String {
    val seconds = ms / 1000
    val (h, m, s) = Triple(seconds / 3600, seconds / 60 % 60, seconds % 60)
    return if (h > 0) "%d:%02d:%02d".format(Locale.ROOT, h, m, s) else "%d:%02d".format(Locale.ROOT, m, s)
}
