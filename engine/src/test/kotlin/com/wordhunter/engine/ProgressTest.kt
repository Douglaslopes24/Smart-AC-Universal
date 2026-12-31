package com.wordhunter.engine

import com.wordhunter.engine.board.BoardGenerator
import com.wordhunter.engine.dictionary.LanguagePacks
import com.wordhunter.engine.dictionary.Theme
import com.wordhunter.engine.dictionary.ThemeSelection
import com.wordhunter.engine.game.GameState
import com.wordhunter.engine.game.Scoring
import com.wordhunter.engine.progress.AdaptiveDifficulty
import com.wordhunter.engine.progress.InfiniteLevels
import com.wordhunter.engine.progress.Intensity
import com.wordhunter.engine.progress.PlayerSkill
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows
import kotlin.math.abs
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class ProgressTest {
    private val generator = BoardGenerator(LanguagePacks.load())

    /** Joga um tabuleiro de verdade, achando [found]% das palavras em [parPercent]% do tempo de referência. */
    private fun play(skill: PlayerSkill, round: Int, found: Int, parPercent: Int): GameState {
        var game = GameState(generator.generate("auto-$round", skill.spec, ThemeSelection.All), skill.spec)
        game = game.advance(Scoring.parMs(skill.spec) * parPercent / 100)
        val target = game.board.placements.size * found / 100
        for (p in game.board.placements.take(target)) game = game.select(p.start, p.end).state
        return if (game.isOver) game else game.abandon()
    }

    private fun evolve(start: PlayerSkill, rounds: Int, found: Int, parPercent: Int): List<PlayerSkill> =
        (1..rounds).runningFold(start) { skill, n -> AdaptiveDifficulty.update(skill, play(skill, n, found, parPercent)) }

    @Test
    fun `quem joga bem sobe e quem joga mal desce`() {
        assertEquals(Intensity.MAX, evolve(PlayerSkill(), 30, found = 100, parPercent = 40).last().rating)
        assertEquals(Intensity.MIN, evolve(PlayerSkill(600), 30, found = 40, parPercent = 200).last().rating)
    }

    @Test
    fun `dificuldade automatica nunca da saltos`() {
        val up = evolve(PlayerSkill(0), 30, found = 100, parPercent = 30)
        val down = evolve(PlayerSkill(1000), 30, found = 20, parPercent = 300)
        for ((a, b) in up.zipWithNext() + down.zipWithNext()) {
            assertTrue(abs(a.rating - b.rating) <= AdaptiveDifficulty.MAX_STEP)
            assertTrue(abs(a.spec.size - b.spec.size) <= 1)
            assertTrue(abs(a.spec.wordCount - b.spec.wordCount) <= 1)
        }
    }

    @Test
    fun `uma partida ruim nao derruba quem vem bem`() {
        val good = evolve(PlayerSkill(400), 5, found = 100, parPercent = 60).last()
        val slip = AdaptiveDifficulty.update(good, play(good, 99, found = 60, parPercent = 200))
        assertTrue(good.rating - slip.rating < AdaptiveDifficulty.MAX_STEP / 2, "${good.rating} -> ${slip.rating}")
    }

    @Test
    fun `desistir sem jogar nao muda a habilidade e partida aberta e recusada`() {
        val skill = PlayerSkill(500)
        assertEquals(skill, AdaptiveDifficulty.update(skill, play(skill, 1, found = 0, parPercent = 5)))
        val open = GameState(generator.generate("a", skill.spec, ThemeSelection.All), skill.spec)
        assertThrows<IllegalArgumentException> { AdaptiveDifficulty.update(skill, open) }
    }

    @Test
    fun `campanha comeca facil e cresce sem saltos`() {
        assertEquals(0, InfiniteLevels.campaignIntensity(1))
        val normal = (1..500).filter { it % 5 != 0 }.map(InfiniteLevels::campaignIntensity)
        assertTrue(normal.zipWithNext().all { (a, b) -> b >= a && b - a <= 50 })
        assertTrue(InfiniteLevels.campaignIntensity(Int.MAX_VALUE - 40) <= Intensity.MAX)
    }

    @Test
    fun `campanha visita todos os temas antes de repetir`() {
        val themed = (1..200).filter { it % 10 != 0 }.map { InfiniteLevels.campaign(it).themes.themes.single() }
        themed.chunked(Theme.entries.size).filter { it.size == Theme.entries.size }
            .forEach { assertEquals(Theme.entries.toSet(), it.toSet()) }
        assertEquals(ThemeSelection.All, InfiniteLevels.campaign(10).themes)
    }

    @Test
    fun `sobrevivencia carrega o tempo que sobrou e aperta`() {
        val first = InfiniteLevels.survival("r", 1, ThemeSelection.All, carriedMs = 0)
        val second = InfiniteLevels.survival("r", 2, ThemeSelection.All, carriedMs = 12_000)
        assertEquals(60_000, first.time.limitMs)
        assertEquals(27_000, second.time.limitMs)
        val late = InfiniteLevels.survival("r", 40, ThemeSelection.All, carriedMs = 0)
        assertTrue(late.time.bonusPerWordMs / late.spec.size < first.time.bonusPerWordMs / first.spec.size)
    }
}
