package com.wordhunter.engine

import com.wordhunter.engine.util.SeededRandom
import org.junit.jupiter.api.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotEquals
import kotlin.test.assertTrue

class SeededRandomTest {
    private fun sequence(seed: String) = SeededRandom(seed).let { r -> List(50) { r.nextBits() } }

    @Test
    fun `mesma seed gera a mesma sequencia`() {
        assertEquals(sequence("abc"), sequence("abc"))
        assertNotEquals(sequence("abc"), sequence("abd"))
    }

    @Test
    fun `sorteio limitado e uniforme`() {
        val random = SeededRandom("uniforme")
        val counts = IntArray(6)
        repeat(60_000) { counts[random.nextInt(6)]++ }
        counts.forEach { assertTrue(it in 9_500..10_500, "Distribuição torta: ${counts.toList()}") }
    }

    @Test
    fun `embaralhar preserva os itens`() {
        val items = (1..100).toList()
        val shuffled = SeededRandom("x").shuffled(items)
        assertNotEquals(items, shuffled)
        assertEquals(items, shuffled.sorted())
    }
}
