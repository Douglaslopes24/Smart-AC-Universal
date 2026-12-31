package com.wordhunter.app.data

import androidx.room.withTransaction
import com.wordhunter.app.session.DifficultyChoice
import com.wordhunter.app.session.GameMode
import com.wordhunter.app.session.Session
import com.wordhunter.app.session.SessionCodec
import com.wordhunter.engine.game.GameStatus
import com.wordhunter.engine.progress.AdaptiveDifficulty
import com.wordhunter.engine.progress.PlayerSkill
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

/**
 * Progresso, histórico e partidas em andamento guardados no aparelho.
 *
 * Tudo o que toca na partida em andamento passa por uma fila só, na ordem das chamadas. Sem ela,
 * duas gravações próximas poderiam trocar de lugar, ou "Continuar" poderia ler a partida antes
 * de "Salvar e sair" terminar, e a última palavra achada se perderia.
 */
class PlayerRepository(
    private val database: WordHunterDatabase,
    private val now: () -> Long = System::currentTimeMillis,
) {
    private val dao = database.players()

    /** Mutex do Kotlin atende em ordem de chegada. */
    private val queue = Mutex()

    val campaignLevel: Flow<Int> = dao.observeProgress().map { it?.campaignLevel ?: 1 }
    val stats: Flow<PlayerStats> = dao.stats()
    val history: Flow<List<GameRecord>> = dao.recentRecords(HISTORY_LIMIT)
    val bestScores: Flow<Map<GameMode, Int>> = dao.bestScores().map { rows ->
        rows.mapNotNull { row -> GameMode.fromId(row.mode)?.let { it to row.score } }.toMap()
    }
    val savedModes: Flow<Set<GameMode>> = dao.savedModes().map { it.mapNotNull(GameMode::fromId).toSet() }

    suspend fun currentCampaignLevel(): Int = progress().campaignLevel

    suspend fun skill(): PlayerSkill = progress().skill()

    suspend fun record(id: String): GameRecord? = dao.record(id)

    suspend fun bestScoreBefore(record: GameRecord): Int? =
        dao.bestScoreBefore(record.mode, record.difficulty, record.id)

    suspend fun save(session: Session) {
        if (session.game.isOver) return
        queue.withLock {
            val snapshot = withContext(Dispatchers.Default) { SessionCodec.encode(session) }
            dao.saveGame(SavedGame(session.mode.id, snapshot, now()))
        }
    }

    /** Partida em andamento do modo. Um registro ilegível é apagado em vez de travar o jogo. */
    suspend fun savedSession(mode: GameMode): Session? = queue.withLock {
        val saved = dao.savedGame(mode.id) ?: return null
        val session = withContext(Dispatchers.Default) { SessionCodec.decode(saved.snapshot) }
        if (session == null) dao.deleteSavedGame(mode.id)
        session
    }

    /** Usado na abertura: confere todas as partidas salvas e descarta as ilegíveis. */
    suspend fun checkSavedGames() {
        dao.savedGames().filter { SessionCodec.decode(it.snapshot) == null }.forEach { dao.deleteSavedGame(it.mode) }
    }

    /**
     * Registra a partida e atualiza o progresso em uma única transação. Chamar de novo com a
     * mesma partida não faz nada, então ela nunca conta em dobro.
     */
    suspend fun finish(session: Session): GameRecord {
        require(session.isFinished) { "A partida ainda não terminou" }
        val totals = session.totals
        val completed = session.game.status == GameStatus.COMPLETED
        val record = GameRecord(
            id = session.id,
            mode = session.mode.id,
            difficulty = session.choice?.id,
            themes = session.themes.id,
            level = session.level,
            boards = totals.boards,
            score = totals.score,
            wordsFound = totals.wordsFound,
            hints = totals.hints,
            mistakes = totals.mistakes,
            elapsedMs = totals.elapsedMs,
            stars = session.game.stars,
            completed = completed,
            finishedAt = now(),
        )
        return queue.withLock { register(session, record, completed) }
    }

    private suspend fun register(session: Session, record: GameRecord, completed: Boolean): GameRecord =
        database.withTransaction {
            if (dao.insertRecord(record) == -1L) {
                checkNotNull(dao.record(record.id))
            } else {
                dao.saveProgress(progress().after(session, completed))
                dao.deleteSavedGame(session.mode.id)
                record
            }
        }

    suspend fun eraseEverything() = queue.withLock {
        database.withTransaction {
            dao.deleteRecords()
            dao.deleteProgress()
            dao.deleteSavedGames()
        }
    }

    private fun PlayerProgress.after(session: Session, completed: Boolean): PlayerProgress = when {
        session.mode == GameMode.CAMPAIGN && completed && session.level == campaignLevel ->
            copy(campaignLevel = campaignLevel + 1)

        session.choice == DifficultyChoice.AUTO -> {
            val skill = AdaptiveDifficulty.update(skill(), session.game)
            copy(skillRating = skill.rating, skillRecent = skill.recent.joinToString(","))
        }

        else -> this
    }

    private suspend fun progress() = dao.progress() ?: PlayerProgress(skillRating = PlayerSkill.INITIAL_RATING)

    private fun PlayerProgress.skill() =
        PlayerSkill(skillRating, skillRecent.split(',').filter { it.isNotEmpty() }.map { it.toInt() })

    private companion object {
        const val HISTORY_LIMIT = 50
    }
}
