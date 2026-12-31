package com.wordhunter.app.data

import androidx.room.ColumnInfo
import androidx.room.Dao
import androidx.room.Database
import androidx.room.Entity
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.PrimaryKey
import androidx.room.Query
import androidx.room.RoomDatabase
import androidx.room.Upsert
import kotlinx.coroutines.flow.Flow

/** Partida encerrada. */
@Entity(tableName = "game_records")
data class GameRecord(
    @PrimaryKey val id: String,
    val mode: String,
    val difficulty: String?,
    val themes: String,
    val level: Int,
    val boards: Int,
    val score: Int,
    @ColumnInfo(name = "words_found") val wordsFound: Int,
    val hints: Int,
    val mistakes: Int,
    @ColumnInfo(name = "elapsed_ms") val elapsedMs: Long,
    val stars: Int,
    val completed: Boolean,
    @ColumnInfo(name = "finished_at") val finishedAt: Long,
)

/** Linha única com o progresso do jogador neste aparelho. */
@Entity(tableName = "player_progress")
data class PlayerProgress(
    @PrimaryKey val id: Int = 1,
    /** Próximo nível a jogar na campanha. */
    @ColumnInfo(name = "campaign_level") val campaignLevel: Int = 1,
    @ColumnInfo(name = "skill_rating") val skillRating: Int,
    /** Últimos desempenhos, separados por vírgula. */
    @ColumnInfo(name = "skill_recent") val skillRecent: String = "",
)

/** Partida em andamento, uma por modo. */
@Entity(tableName = "saved_games")
data class SavedGame(
    @PrimaryKey val mode: String,
    val snapshot: String,
    @ColumnInfo(name = "updated_at") val updatedAt: Long,
)

data class PlayerStats(val games: Int, val words: Int, @ColumnInfo(name = "time_ms") val timeMs: Long)

data class BestScore(val mode: String, val score: Int)

@Dao
interface PlayerDao {
    /** Devolve -1 se a partida já estava registrada. */
    @Insert(onConflict = OnConflictStrategy.IGNORE)
    suspend fun insertRecord(record: GameRecord): Long

    @Query("SELECT * FROM game_records WHERE id = :id")
    suspend fun record(id: String): GameRecord?

    @Query("SELECT * FROM game_records ORDER BY finished_at DESC LIMIT :limit")
    fun recentRecords(limit: Int): Flow<List<GameRecord>>

    @Query("SELECT MAX(score) FROM game_records WHERE mode = :mode AND difficulty IS :difficulty AND id != :exceptId")
    suspend fun bestScoreBefore(mode: String, difficulty: String?, exceptId: String): Int?

    @Query("SELECT mode, MAX(score) AS score FROM game_records GROUP BY mode")
    fun bestScores(): Flow<List<BestScore>>

    @Query(
        "SELECT COUNT(*) AS games, COALESCE(SUM(words_found), 0) AS words, " +
            "COALESCE(SUM(elapsed_ms), 0) AS time_ms FROM game_records",
    )
    fun stats(): Flow<PlayerStats>

    @Query("SELECT * FROM player_progress WHERE id = 1")
    suspend fun progress(): PlayerProgress?

    @Query("SELECT * FROM player_progress WHERE id = 1")
    fun observeProgress(): Flow<PlayerProgress?>

    @Upsert
    suspend fun saveProgress(progress: PlayerProgress)

    @Upsert
    suspend fun saveGame(game: SavedGame)

    @Query("SELECT * FROM saved_games WHERE mode = :mode")
    suspend fun savedGame(mode: String): SavedGame?

    @Query("SELECT * FROM saved_games")
    suspend fun savedGames(): List<SavedGame>

    @Query("SELECT mode FROM saved_games")
    fun savedModes(): Flow<List<String>>

    @Query("DELETE FROM saved_games WHERE mode = :mode")
    suspend fun deleteSavedGame(mode: String)

    @Query("DELETE FROM game_records")
    suspend fun deleteRecords()

    @Query("DELETE FROM player_progress")
    suspend fun deleteProgress()

    @Query("DELETE FROM saved_games")
    suspend fun deleteSavedGames()
}

@Database(entities = [GameRecord::class, PlayerProgress::class, SavedGame::class], version = 1)
abstract class WordHunterDatabase : RoomDatabase() {
    abstract fun players(): PlayerDao
}
