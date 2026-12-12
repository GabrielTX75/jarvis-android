package com.gabriel.jarvis

/**
 * Regras puras para anotações: preserva a ordem e duplicatas, limita tamanho
 * e quantidade sem depender de APIs Android.
 */
internal object JarvisNotesPolicy {
    const val MAX_NOTES = 100
    const val MAX_ENTRY_LENGTH = 320

    fun normalizeEntry(raw: String): String? =
        raw.trim().take(MAX_ENTRY_LENGTH).takeIf { it.isNotEmpty() }

    fun normalizeEntries(entries: List<String>): List<String> =
        entries.mapNotNull(::normalizeEntry).takeLast(MAX_NOTES)
}
