package com.wordhunter.app

import android.app.Application
import android.content.Context
import android.os.SystemClock
import androidx.datastore.preferences.preferencesDataStore
import androidx.room.Room
import com.wordhunter.app.data.PlayerRepository
import com.wordhunter.app.data.SettingsRepository
import com.wordhunter.app.data.WordHunterDatabase
import com.wordhunter.app.session.SessionFactory
import com.wordhunter.engine.board.BoardGenerator
import com.wordhunter.engine.dictionary.LanguagePacks
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob

private val Context.settingsStore by preferencesDataStore("settings")

/** Dependências do aplicativo, criadas uma vez por processo. */
class AppContainer(context: Context) {
    /** Sobrevive às telas: salvar a partida não pode ser cancelado porque o jogador saiu dela. */
    val appScope: CoroutineScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)

    private val database by lazy {
        Room.databaseBuilder(context, WordHunterDatabase::class.java, "wordhunter.db").build()
    }

    val players: PlayerRepository by lazy { PlayerRepository(database) }
    val settings: SettingsRepository = SettingsRepository(context.settingsStore)

    /** O primeiro acesso lê o dicionário, então deve acontecer fora da thread principal. */
    val sessions: SessionFactory by lazy { SessionFactory(BoardGenerator(LanguagePacks.load())) }

    /** Relógio que não muda com o ajuste de hora do aparelho. */
    val elapsedRealtime: () -> Long = SystemClock::elapsedRealtime
}

class WordHunterApp : Application() {
    lateinit var container: AppContainer
        private set

    override fun onCreate() {
        super.onCreate()
        container = AppContainer(this)
    }
}
