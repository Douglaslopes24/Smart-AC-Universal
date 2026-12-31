package com.wordhunter.app.ui.theme

import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.wordhunter.app.R

val Lexend = FontFamily(
    Font(R.font.lexend_regular, FontWeight.Normal),
    Font(R.font.lexend_medium, FontWeight.Medium),
    Font(R.font.lexend_semibold, FontWeight.SemiBold),
    Font(R.font.lexend_bold, FontWeight.Bold),
)

/** Cores do jogo que não existem no Material: a marca e as canetas que marcam as palavras. */
@Immutable
data class GameColors(val brand: Color, val onBrand: Color, val markers: List<Color>)

private val LightGame = GameColors(
    brand = Color(0xFFFFD62E),
    onBrand = Color(0xFF1C1700),
    markers = listOf(0xFFFFB3CF, 0xFFA5E3FF, 0xFFC4F0A1, 0xFFFFCF9C, 0xFFD5C7FF, 0xFFFFE680).map { Color(it) },
)

private val DarkGame = GameColors(
    brand = Color(0xFFFFD62E),
    onBrand = Color(0xFF1C1700),
    markers = listOf(0xFF8C2C56, 0xFF1C5F80, 0xFF3F6B1C, 0xFF8A4D10, 0xFF54439A, 0xFF766200).map { Color(it) },
)

private val LocalGameColors = staticCompositionLocalOf { LightGame }

val MaterialTheme.gameColors: GameColors
    @Composable get() = LocalGameColors.current

private val LightScheme = lightColorScheme(
    primary = Color(0xFF2340E0),
    onPrimary = Color.White,
    primaryContainer = Color(0xFFE0E5FF),
    onPrimaryContainer = Color(0xFF0B1A6B),
    // Seleções (chips e botões segmentados) usam o azul da marca, não o roxo padrão.
    secondaryContainer = Color(0xFFE0E5FF),
    onSecondaryContainer = Color(0xFF0B1A6B),
    background = Color.White,
    onBackground = Color(0xFF1B1A14),
    surface = Color.White,
    onSurface = Color(0xFF1B1A14),
    onSurfaceVariant = Color(0xFF625F52),
    surfaceContainer = Color(0xFFF6F5F0),
    surfaceContainerHigh = Color(0xFFF6F5F0),
    surfaceContainerHighest = Color(0xFFEDEBE3),
    outline = Color(0xFF7A7767),
    outlineVariant = Color(0xFFE2DFD2),
    error = Color(0xFFB3261E),
)

private val DarkScheme = darkColorScheme(
    primary = Color(0xFFA9B8FF),
    onPrimary = Color(0xFF10153A),
    primaryContainer = Color(0xFF2B377F),
    onPrimaryContainer = Color(0xFFE0E5FF),
    secondaryContainer = Color(0xFF2B377F),
    onSecondaryContainer = Color(0xFFE0E5FF),
    background = Color(0xFF14130D),
    onBackground = Color(0xFFF4F1E4),
    surface = Color(0xFF14130D),
    onSurface = Color(0xFFF4F1E4),
    onSurfaceVariant = Color(0xFFB3AE9B),
    surfaceContainer = Color(0xFF211F17),
    surfaceContainerHigh = Color(0xFF29271D),
    surfaceContainerHighest = Color(0xFF343126),
    outline = Color(0xFF8E8A78),
    outlineVariant = Color(0xFF3A372C),
    error = Color(0xFFFFB4AB),
)

private val AppTypography = Typography().run {
    fun TextStyle.lexend(weight: FontWeight) = copy(fontFamily = Lexend, fontWeight = weight)
    copy(
        displaySmall = displaySmall.lexend(FontWeight.Bold).copy(letterSpacing = (-0.5).sp),
        headlineLarge = headlineLarge.lexend(FontWeight.Bold).copy(letterSpacing = (-0.3).sp),
        headlineMedium = headlineMedium.lexend(FontWeight.Bold),
        headlineSmall = headlineSmall.lexend(FontWeight.SemiBold),
        titleLarge = titleLarge.lexend(FontWeight.SemiBold),
        titleMedium = titleMedium.lexend(FontWeight.SemiBold).copy(letterSpacing = 0.sp),
        titleSmall = titleSmall.lexend(FontWeight.Medium),
        bodyLarge = bodyLarge.lexend(FontWeight.Normal).copy(letterSpacing = 0.sp),
        bodyMedium = bodyMedium.lexend(FontWeight.Normal).copy(letterSpacing = 0.sp),
        bodySmall = bodySmall.lexend(FontWeight.Normal).copy(letterSpacing = 0.sp),
        labelLarge = labelLarge.lexend(FontWeight.SemiBold).copy(fontSize = 16.sp, letterSpacing = 0.sp),
        labelMedium = labelMedium.lexend(FontWeight.Medium).copy(letterSpacing = 0.sp),
        labelSmall = labelSmall.lexend(FontWeight.Medium).copy(letterSpacing = 0.sp),
    )
}

private val AppShapes = Shapes(
    small = RoundedCornerShape(12.dp),
    medium = RoundedCornerShape(20.dp),
    large = RoundedCornerShape(28.dp),
    extraLarge = RoundedCornerShape(32.dp),
)

@Composable
fun WordHunterTheme(dark: Boolean, content: @Composable () -> Unit) {
    CompositionLocalProvider(LocalGameColors provides if (dark) DarkGame else LightGame) {
        MaterialTheme(
            colorScheme = if (dark) DarkScheme else LightScheme,
            typography = AppTypography,
            shapes = AppShapes,
            content = content,
        )
    }
}
