package com.gabriel.jarvis

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class MemoryFactsPolicyTest {
    @Test
    fun normalizesWhitespaceAndDeduplicatesIgnoringCase() {
        assertEquals(
            listOf("prefiro respostas curtas"),
            MemoryFactsPolicy.normalize(listOf("  prefiro   respostas curtas  ", "PREFIRO respostas curtas"))
        )
    }

    @Test
    fun keepsOnlyTheMostRecentOneHundredFacts() {
        val result = MemoryFactsPolicy.normalize((1..105).map { "fato $it" })
        assertEquals(100, result.size)
        assertEquals("fato 6", result.first())
        assertEquals("fato 105", result.last())
    }

    @Test
    fun truncatesFactsToFiveHundredCharacters() {
        val result = MemoryFactsPolicy.normalize(listOf("x".repeat(540)))
        assertEquals(500, result.single().length)
    }

    @Test
    fun ignoresBlankFacts() {
        assertTrue(MemoryFactsPolicy.normalize(listOf("", "   ", "\n\t")).isEmpty())
    }

    @Test
    fun appendAddsNewFactWithoutDuplicatingExistingFact() {
        assertEquals(
            listOf("uso português", "PREFIRO VOZ"),
            MemoryFactsPolicy.append(listOf("uso português"), " PREFIRO   VOZ ")
        )
    }

    @Test
    fun removeMatchesOnlyTheWholeFactIgnoringCase() {
        assertEquals(
            listOf("prefiro respostas curtas"),
            MemoryFactsPolicy.remove(
                listOf("prefiro respostas curtas", "gosto de respostas curtas"),
                " GOSTO   DE RESPOSTAS CURTAS "
            )
        )
    }

    @Test
    fun normalizeEntriesPreservesTimestampsForUniqueFacts() {
        val result = MemoryFactsPolicy.normalizeEntries(
            listOf(
                MemoryFactEntry(" Projeto JARVIS ", 1234L),
                MemoryFactEntry("projeto jarvis", 9999L),
                MemoryFactEntry("memória local", 5678L)
            )
        )
        assertEquals(listOf("Projeto JARVIS", "memória local"), result.map { it.text })
        assertEquals(listOf(1234L, 5678L), result.map { it.createdAt })
    }
}
