package com.gabriel.jarvis

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class JarvisNotesPolicyTest {
    @Test
    fun removesBlankEntriesAndTrimsEdges() {
        assertEquals(
            listOf("primeira nota", "segunda nota"),
            JarvisNotesPolicy.normalizeEntries(listOf("  primeira nota  ", " ", "segunda nota\n"))
        )
    }

    @Test
    fun preservesDuplicateNotesAndTheirOrder() {
        assertEquals(
            listOf("mesma nota", "mesma nota"),
            JarvisNotesPolicy.normalizeEntries(listOf("mesma nota", "mesma nota"))
        )
    }

    @Test
    fun keepsOnlyTheLatestOneHundredEntries() {
        val result = JarvisNotesPolicy.normalizeEntries((1..105).map { "nota $it" })
        assertEquals(100, result.size)
        assertEquals("nota 6", result.first())
        assertEquals("nota 105", result.last())
    }

    @Test
    fun limitsEntryLengthWithoutChangingEarlierText() {
        val result = JarvisNotesPolicy.normalizeEntry("x".repeat(400))
        assertEquals(320, result?.length)
        assertEquals("x".repeat(320), result)
    }

    @Test
    fun rejectsBlankNewEntry() {
        assertNull(JarvisNotesPolicy.normalizeEntry("  \n "))
    }
}
