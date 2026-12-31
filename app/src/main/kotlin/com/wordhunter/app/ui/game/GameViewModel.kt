package com.wordhunter.app.ui.game

import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.wordhunter.app.data.PlayerRepository
import com.wordhunter.app.session.DifficultyChoice
import com.wordhunter.app.session.GameMode
import com.wordhunter.app.session.Session
import com.wordhunter.app.session.SessionFactory
import com.wordhunter.engine.board.Cell
import com.wordhunter.engine.dictionary.ThemeSelection
import com.wordhunter.engine.game.GameState
import com.wordhunter.engine.game.GameStatus
import com.wordhunter.engine.game.SelectionOutcome
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** O que o jogador pediu para jogar. */
data class GameRequest(
    val mode: GameMode,
    val choice: DifficultyChoice? = null,
    val themes: ThemeSelection = ThemeSelection.All,
    /** Retoma a partida salva do modo, se houver. */
    val resume: Boolean = false,
)

/** Resposta à última jogada. O [serial] distingue duas respostas iguais seguidas. */
data class Feedback(val outcome: SelectionOutcome, val serial: Int)

data class GameUiState(
    val session: Session? = null,
    val feedback: Feedback? = null,
    /** Preenchido quando a partida foi registrada: é hora de ir para o resultado. */
    val finishedId: String? = null,
)

class GameViewModel(
    private val request: GameRequest,
    private val players: PlayerRepository,
    /** Função, e não valor, porque o primeiro acesso lê o dicionário do disco. */
    private val sessions: () -> SessionFactory,
    private val savedState: SavedStateHandle,
    private val elapsedRealtime: () -> Long,
    private val saveScope: CoroutineScope,
    private val worker: CoroutineDispatcher = Dispatchers.Default,
) : ViewModel() {
    private val _state = MutableStateFlow(GameUiState())
    val state: StateFlow<GameUiState> = _state.asStateFlow()

    private var lastTick = 0L

    init {
        viewModelScope.launch {
            val session = withContext(worker) { restore() ?: create() }
            savedState[SESSION_ID] = session.id
            save(session)
            show(session)
        }
    }

    /** Retoma a pedido do jogador ou porque o sistema encerrou o processo no meio da partida. */
    private suspend fun restore(): Session? {
        val interrupted = savedState.get<String>(SESSION_ID)
        if (!request.resume && interrupted == null) return null
        return players.savedSession(request.mode)?.takeIf { request.resume || it.id == interrupted }
    }

    private suspend fun create(): Session = when (request.mode) {
        GameMode.CAMPAIGN -> sessions().campaign(players.currentCampaignLevel())
        GameMode.CLASSIC -> sessions().classic(request.choice ?: DifficultyChoice.AUTO, request.themes, players.skill())
        GameMode.SURVIVAL -> sessions().survival(request.themes)
    }

    /** Chamado pela tela enquanto ela está visível. */
    fun tick() {
        val now = elapsedRealtime()
        val delta = (now - lastTick).coerceAtLeast(0)
        lastTick = now
        val session = _state.value.session ?: return
        if (session.game.status == GameStatus.PLAYING) apply(session.copy(game = session.game.advance(delta)), persist = false)
    }

    fun select(from: Cell, to: Cell) {
        tick()
        val session = _state.value.session ?: return
        val result = session.game.select(from, to)
        if (result.outcome == SelectionOutcome.IGNORED || result.outcome == SelectionOutcome.INVALID_LINE) return
        _state.update { it.copy(feedback = Feedback(result.outcome, (it.feedback?.serial ?: 0) + 1)) }
        apply(session.copy(game = result.state), persist = result.outcome == SelectionOutcome.FOUND)
    }

    fun hint() = change { it.hint() }

    fun pause() {
        tick()
        change { it.pause() }
    }

    fun resume() {
        lastTick = elapsedRealtime()
        change { it.resume() }
    }

    /** Encerra agora e mostra o resultado com o que foi feito até aqui. */
    fun endGame() = change { it.abandon() }

    fun restart() {
        val session = _state.value.session ?: return
        viewModelScope.launch {
            val fresh = withContext(worker) { sessions().restart(session) }
            savedState[SESSION_ID] = fresh.id
            save(fresh)
            show(fresh)
        }
    }

    private fun change(transform: (GameState) -> GameState) {
        val session = _state.value.session ?: return
        val next = transform(session.game)
        if (next != session.game) apply(session.copy(game = next), persist = true)
    }

    private fun apply(session: Session, persist: Boolean) {
        _state.update { it.copy(session = session) }
        when {
            session.isFinished -> finish(session)
            session.game.status == GameStatus.COMPLETED -> advanceSurvival(session)
            persist -> save(session)
        }
    }

    private fun advanceSurvival(session: Session) {
        viewModelScope.launch {
            val next = withContext(worker) { sessions().nextSurvivalBoard(session) }
            save(next)
            show(next)
        }
    }

    /**
     * Mostra um tabuleiro novo. Sempre depois de [save], para a gravação inicial nunca ficar atrás
     * de uma jogada. O relógio recomeça aqui: montar o tabuleiro não é tempo de jogo.
     */
    private fun show(session: Session) {
        lastTick = elapsedRealtime()
        _state.update { it.copy(session = session.copy(game = session.game.resume())) }
    }

    private fun save(session: Session) {
        write { players.save(session) }
    }

    /** UNDISPATCHED entra na fila do repositório já aqui, na thread principal, na ordem das jogadas. */
    private fun write(block: suspend () -> Unit): Job =
        saveScope.launch(start = CoroutineStart.UNDISPATCHED) { block() }

    private fun finish(session: Session) {
        val writing = write { players.finish(session) }
        viewModelScope.launch {
            writing.join()
            _state.update { it.copy(finishedId = session.id) }
        }
    }

    private companion object {
        const val SESSION_ID = "session_id"
    }
}
