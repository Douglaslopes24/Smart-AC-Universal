package com.wordhunter.app.ui.game

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.drag
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import com.wordhunter.app.R
import com.wordhunter.app.ui.theme.Lexend
import com.wordhunter.app.ui.theme.gameColors
import com.wordhunter.engine.board.Board
import com.wordhunter.engine.board.Cell
import com.wordhunter.engine.game.FoundWord

const val BOARD_TAG = "board"

private const val CAPSULE = 0.78f

/**
 * Grade do jogo. O jogador arrasta do começo ao fim da palavra ou toca nas duas pontas.
 *
 * Recebe só o que desenha, e não a partida inteira, para não redesenhar a cada batida do relógio.
 *
 * @param onSelect recebe as duas pontas, já ajustadas a uma linha reta dentro da grade.
 */
@Composable
fun BoardView(
    board: Board,
    found: List<FoundWord>,
    hinted: Set<String>,
    enabled: Boolean,
    onSelect: (Cell, Cell) -> Unit,
    modifier: Modifier = Modifier,
) {
    val description = stringResource(R.string.board_description, board.size)
    BoxWithConstraints(modifier.aspectRatio(1f).semantics { contentDescription = description }.testTag(BOARD_TAG)) {
        val cellSize = constraints.maxWidth / board.size.toFloat()
        var from by remember(board) { mutableStateOf<Cell?>(null) }
        var to by remember(board) { mutableStateOf<Cell?>(null) }
        val currentOnSelect by rememberUpdatedState(onSelect)

        // A última palavra marcada cresce de uma ponta à outra.
        val growth = remember(board) { Animatable(1f) }
        LaunchedEffect(board, found.size) {
            if (found.isNotEmpty()) {
                growth.snapTo(0f)
                growth.animateTo(1f, tween(220))
            }
        }

        val measurer = rememberTextMeasurer(cacheSize = 0)
        val textColor = MaterialTheme.colorScheme.onSurface
        val density = LocalDensity.current
        val letters = remember(measurer, cellSize, textColor, density) {
            val style = TextStyle(
                color = textColor,
                fontFamily = Lexend,
                fontWeight = FontWeight.SemiBold,
                fontSize = with(density) { (cellSize * 0.56f).toSp() },
            )
            ('A'..'Z').associateWith { measurer.measure(it.toString(), style) }
        }
        val markers = MaterialTheme.gameColors.markers
        val accent = MaterialTheme.colorScheme.primary

        val input = Modifier.pointerInput(board, enabled, cellSize) {
            from = null
            to = null
            if (!enabled) return@pointerInput
            fun cellAt(position: Offset) = Cell(
                (position.y / cellSize).toInt().coerceIn(0, board.size - 1),
                (position.x / cellSize).toInt().coerceIn(0, board.size - 1),
            )
            awaitEachGesture {
                val down = awaitFirstDown()
                down.consume()
                val pressed = cellAt(down.position)
                val firstTap = from
                var dragged = false
                if (firstTap == null) from = pressed
                to = board.snap(from ?: pressed, pressed)
                val finished = drag(down.id) { change ->
                    change.consume()
                    val cell = cellAt(change.position)
                    if (cell != pressed) dragged = true
                    if (dragged) {
                        // Arrastar vale mais que o primeiro toque pendente.
                        from = pressed
                        to = board.snap(pressed, cell)
                    }
                }
                val start = from
                val end = to
                if (finished && !dragged && firstTap == null) {
                    to = null // Primeiro toque: espera o segundo.
                } else {
                    from = null
                    to = null
                    if (finished && start != null && end != null && start != end) currentOnSelect(start, end)
                }
            }
        }

        Canvas(Modifier.fillMaxSize().then(input)) {
            found.forEachIndexed { i, word ->
                val scale = if (i == found.lastIndex) growth.value else 1f
                capsule(word.placement.start, word.placement.end, cellSize, markers[i % markers.size], scale)
            }
            from?.let { capsule(it, to ?: it, cellSize, accent.copy(alpha = 0.28f)) }
            for (hint in board.placements) {
                if (hint.word.letters in hinted && found.none { it.placement == hint }) {
                    drawCircle(accent, cellSize * 0.4f, hint.start.center(cellSize), style = Stroke(cellSize * 0.07f))
                }
            }
            for (row in 0 until board.size) for (col in 0 until board.size) {
                val letter = letters.getValue(board.rows[row][col])
                val center = Cell(row, col).center(cellSize)
                drawText(letter, topLeft = Offset(center.x - letter.size.width / 2f, center.y - letter.size.height / 2f))
            }
        }
    }
}

private fun Cell.center(cellSize: Float) = Offset((col + 0.5f) * cellSize, (row + 0.5f) * cellSize)

private fun DrawScope.capsule(from: Cell, to: Cell, cellSize: Float, color: Color, scale: Float = 1f) {
    val start = from.center(cellSize)
    val end = to.center(cellSize)
    drawLine(color, start, start + (end - start) * scale, cellSize * CAPSULE, StrokeCap.Round)
}
