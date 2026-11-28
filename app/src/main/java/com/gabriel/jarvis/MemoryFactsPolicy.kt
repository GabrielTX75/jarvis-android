package com.gabriel.jarvis

import java.util.Locale

internal data class MemoryFactEntry(
    val text: String,
    val createdAt: Long
)

internal object MemoryFactsPolicy {
    const val MAX_FACT_LENGTH = 500
    const val MAX_FACTS = 100

    fun normalizeEntries(entries: List<MemoryFactEntry>): List<MemoryFactEntry> {
        val seen = HashSet<String>()
        val result = ArrayList<MemoryFactEntry>()
        val now = System.currentTimeMillis()
        for (raw in entries) {
            val value = raw.text.replace(Regex("\\s+"), " ").trim().take(MAX_FACT_LENGTH)
            val key = value.lowercase(Locale.ROOT)
            if (value.isNotEmpty() && seen.add(key)) {
                result.add(MemoryFactEntry(value, raw.createdAt.takeIf { it > 0L } ?: now))
            }
        }
        return result.takeLast(MAX_FACTS)
    }

    fun normalize(facts: List<String>): List<String> =
        normalizeEntries(facts.map { MemoryFactEntry(it, 0L) }).map { it.text }

    fun append(existing: List<String>, newFact: String): List<String> =
        normalize(existing + newFact)

    fun remove(existing: List<String>, fact: String): List<String> {
        val target = normalize(listOf(fact)).firstOrNull()?.lowercase(Locale.ROOT)
            ?: return normalize(existing)
        return normalize(existing).filterNot { it.lowercase(Locale.ROOT) == target }
    }
}
