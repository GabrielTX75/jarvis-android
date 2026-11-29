package com.gabriel.jarvis

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import org.json.JSONArray
import org.json.JSONObject

/**
 * Memória factual local do Android.
 * Lê o formato antigo (array de strings), migra para entradas com data e mantém
 * os fatos no armazenamento criptografado. A cópia legada só é removida após commit.
 */
internal object JarvisMemoryStore {
    private const val LEGACY_PREFERENCES = "jarvis_memoria"
    private const val SECURE_PREFERENCES = "jarvis_memoria_secure"
    private const val FACTS_KEY = "fatos"
    private const val UI_MIGRATION_KEY = "ui_memory_migrated"

    /**
     * Lê somente do armazenamento criptografado. Se o Keystore ou a migração
     * falhar, retorna null e preserva os dados legados para uma tentativa futura.
     */
    @Synchronized
    fun readEntries(context: Context): List<MemoryFactEntry>? {
        val app = context.applicationContext
        val secure = encryptedPreferences(app) ?: return null
        return readOrMigrate(app, secure)
    }

    /** Compatibilidade para consumidores que preferem lista vazia a uma falha explícita. */
    @Synchronized
    fun entries(context: Context): List<MemoryFactEntry> =
        readEntries(context) ?: emptyList()

    @Synchronized
    fun facts(context: Context): List<String> = entries(context).map { it.text }

    /** Variante que diferencia armazenamento indisponível de memória vazia. */
    @Synchronized
    fun factsOrNull(context: Context): List<String>? =
        readEntries(context)?.map { it.text }

    @Synchronized
    fun add(context: Context, fact: String): Boolean {
        val clean = MemoryFactsPolicy.normalize(listOf(fact)).firstOrNull() ?: return false
        val app = context.applicationContext
        val secure = encryptedPreferences(app) ?: return false
        val current = readOrMigrate(app, secure) ?: return false
        val updated = MemoryFactsPolicy.normalizeEntries(current + MemoryFactEntry(clean, System.currentTimeMillis()))
        return write(secure, updated)
    }

    @Synchronized
    fun remove(context: Context, fact: String): Boolean {
        val target = MemoryFactsPolicy.normalize(listOf(fact)).firstOrNull()
            ?.lowercase(java.util.Locale.ROOT) ?: return false
        val app = context.applicationContext
        val secure = encryptedPreferences(app) ?: return false
        val current = readOrMigrate(app, secure) ?: return false
        val updated = current.filterNot { it.text.equals(target, ignoreCase = true) }
        if (updated.size == current.size) return false
        return write(secure, updated)
    }

    @Synchronized
    fun importUiLegacy(context: Context, legacyEntries: List<MemoryFactEntry>): Boolean {
        val app = context.applicationContext
        val secure = encryptedPreferences(app) ?: return false
        val current = readOrMigrate(app, secure) ?: return false
        val migrated = try { secure.getBoolean(UI_MIGRATION_KEY, false) } catch (_: Exception) { return false }
        if (migrated) return true
        val updated = MemoryFactsPolicy.normalizeEntries(current + legacyEntries)
        return try {
            secure.edit()
                .putString(FACTS_KEY, encode(updated))
                .putBoolean(UI_MIGRATION_KEY, true)
                .commit()
        } catch (_: Exception) {
            false
        }
    }

    /** Substituição usada somente após confirmação nativa do usuário ao restaurar um backup. */
    @Synchronized
    fun replace(context: Context, entries: List<MemoryFactEntry>): Boolean {
        val app = context.applicationContext
        val secure = encryptedPreferences(app) ?: return false
        if (readOrMigrate(app, secure) == null) return false
        val updated = MemoryFactsPolicy.normalizeEntries(entries)
        return try {
            secure.edit()
                .putString(FACTS_KEY, encode(updated))
                .putBoolean(UI_MIGRATION_KEY, true)
                .commit()
        } catch (_: Exception) {
            false
        }
    }

    @Synchronized
    fun clear(context: Context): Boolean {
        val app = context.applicationContext
        val secure = encryptedPreferences(app) ?: return false
        val legacyCleared = try {
            app.getSharedPreferences(LEGACY_PREFERENCES, Context.MODE_PRIVATE)
                .edit().remove(FACTS_KEY).commit()
        } catch (_: Exception) {
            false
        }
        if (!legacyCleared) return false
        return try {
            secure.edit().remove(FACTS_KEY).putBoolean(UI_MIGRATION_KEY, true).commit()
        } catch (_: Exception) {
            false
        }
    }

    private fun readOrMigrate(context: Context, secure: SharedPreferences): List<MemoryFactEntry>? {
        val secureRaw = try { secure.getString(FACTS_KEY, null) } catch (_: Exception) { return null }
        if (secureRaw != null) {
            val secureEntries = decode(secureRaw) ?: return null
            val normalized = MemoryFactsPolicy.normalizeEntries(secureEntries)
            val encoded = encode(normalized)
            val saved = secureRaw == encoded || try {
                secure.edit().putString(FACTS_KEY, encoded).commit()
            } catch (_: Exception) {
                false
            }
            if (!saved) return normalized
            try {
                context.getSharedPreferences(LEGACY_PREFERENCES, Context.MODE_PRIVATE)
                    .edit().remove(FACTS_KEY).commit()
            } catch (_: Exception) {
                // A cópia criptografada já está validada; a antiga fica preservada se a limpeza falhar.
            }
            return normalized
        }

        val legacy = context.getSharedPreferences(LEGACY_PREFERENCES, Context.MODE_PRIVATE)
        val legacyRaw = try { legacy.getString(FACTS_KEY, null) } catch (_: Exception) { return null } ?: return emptyList()
        val legacyEntries = decode(legacyRaw) ?: return null
        val normalized = MemoryFactsPolicy.normalizeEntries(legacyEntries)
        val saved = try { secure.edit().putString(FACTS_KEY, encode(normalized)).commit() } catch (_: Exception) { false }
        if (saved) {
            try { legacy.edit().remove(FACTS_KEY).commit() } catch (_: Exception) {
                // Não apagar a cópia antiga quando a limpeza falhar.
            }
        }
        return normalized
    }

    private fun decode(raw: String): List<MemoryFactEntry>? {
        return try {
            val array = JSONArray(raw)
            val now = System.currentTimeMillis()
            val values = ArrayList<MemoryFactEntry>(array.length())
            for (index in 0 until array.length()) {
                when (val value = array.opt(index)) {
                    is String -> values.add(MemoryFactEntry(value, now))
                    is JSONObject -> {
                        val text = value.opt("text") as? String ?: return null
                        values.add(MemoryFactEntry(text, value.optLong("createdAt", now)))
                    }
                    else -> return null
                }
            }
            MemoryFactsPolicy.normalizeEntries(values)
        } catch (_: Exception) {
            null
        }
    }

    private fun encode(entries: List<MemoryFactEntry>): String {
        val array = JSONArray()
        entries.forEach { array.put(JSONObject().put("text", it.text).put("createdAt", it.createdAt)) }
        return array.toString()
    }

    private fun write(secure: SharedPreferences, entries: List<MemoryFactEntry>): Boolean = try {
        secure.edit().putString(FACTS_KEY, encode(entries)).commit()
    } catch (_: Exception) {
        false
    }

    private fun encryptedPreferences(context: Context): SharedPreferences? = try {
        val masterKey = MasterKey.Builder(context).setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build()
        EncryptedSharedPreferences.create(
            context,
            SECURE_PREFERENCES,
            masterKey,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM
        )
    } catch (_: Exception) {
        null
    }
}
