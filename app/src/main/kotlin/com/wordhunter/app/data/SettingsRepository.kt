package com.wordhunter.app.data

import androidx.annotation.VisibleForTesting
import androidx.datastore.core.DataStore
import androidx.datastore.preferences.core.Preferences
import androidx.datastore.preferences.core.booleanPreferencesKey
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.stringPreferencesKey
import com.wordhunter.engine.dictionary.ThemeSelection
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map

enum class Appearance { SYSTEM, LIGHT, DARK }

data class Settings(
    val appearance: Appearance = Appearance.SYSTEM,
    val haptics: Boolean = true,
    val showTimer: Boolean = true,
    val playerName: String = "",
    /** Última escolha de temas, para já vir marcada na próxima partida. */
    val lastThemes: ThemeSelection = ThemeSelection.All,
)

class SettingsRepository(private val store: DataStore<Preferences>) {
    val settings: Flow<Settings> = store.data.map { p ->
        Settings(
            appearance = Appearance.entries.firstOrNull { it.name == p[APPEARANCE] } ?: Appearance.SYSTEM,
            haptics = p[HAPTICS] ?: true,
            showTimer = p[SHOW_TIMER] ?: true,
            playerName = p[PLAYER_NAME].orEmpty(),
            lastThemes = p[LAST_THEMES]?.let(ThemeSelection::fromId) ?: ThemeSelection.All,
        )
    }

    suspend fun setAppearance(value: Appearance) = set(APPEARANCE, value.name)
    suspend fun setHaptics(value: Boolean) = set(HAPTICS, value)
    suspend fun setShowTimer(value: Boolean) = set(SHOW_TIMER, value)
    suspend fun setPlayerName(value: String) = set(PLAYER_NAME, value.trim().take(MAX_NAME_LENGTH))
    suspend fun setLastThemes(value: ThemeSelection) = set(LAST_THEMES, value.id)

    @VisibleForTesting
    suspend fun reset() {
        store.edit { it.clear() }
    }

    private suspend fun <T> set(key: Preferences.Key<T>, value: T) {
        store.edit { it[key] = value }
    }

    companion object {
        const val MAX_NAME_LENGTH = 20
        private val APPEARANCE = stringPreferencesKey("appearance")
        private val HAPTICS = booleanPreferencesKey("haptics")
        private val SHOW_TIMER = booleanPreferencesKey("show_timer")
        private val PLAYER_NAME = stringPreferencesKey("player_name")
        private val LAST_THEMES = stringPreferencesKey("last_themes")
    }
}
