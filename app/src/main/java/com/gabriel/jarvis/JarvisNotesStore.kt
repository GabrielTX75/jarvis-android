package com.gabriel.jarvis

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import org.json.JSONArray

/**
 * Armazenamento protegido das anotações.
 *
 * Migra o formato legado somente depois de validar e gravar a cópia criptografada.
 * Se o Keystore, a leitura ou a gravação falhar, não usa silenciosamente a cópia
 * em texto puro como se fosse o armazenamento normal.
 */
internal object JarvisNotesStore {
    private const val LEGACY_PREFERENCES = "jarvis_anotacoes"
    private const val LEGACY_KEY = "lista"

    // Compartilha o arquivo criptografado já utilizado pelos fatos pessoais,
    // mantendo chaves independentes para cada coleção.
    private const val SECURE_PREFERENCES = "jarvis_memoria_secure"
    private const val NOTES_KEY = "notas"

    @Synchronized
    fun read(context: Context): List<String>? {
        val app = context.applicationContext
        val secure = encryptedPreferences(app) ?: return null
        return readOrMigrate(app, secure)
    }

    @Synchronized
    fun add(context: Context, entry: String): Boolean {
        val clean = JarvisNotesPolicy.normalizeEntry(entry) ?: return false
        val app = context.applicationContext
        val secure = encryptedPreferences(app) ?: return false
        val current = readOrMigrate(app, secure) ?: return false
        val updated = JarvisNotesPolicy.normalizeEntries(current + clean)
        return write(secure, updated)
    }

    /**
     * Grava primeiro a lista vazia protegida. Só depois remove a cópia legada.
     * Se a limpeza legada falhar, retorna false para não alegar exclusão completa.
     */
    @Synchronized
    fun clear(context: Context): Boolean {
        val app = context.applicationContext
        val secure = encryptedPreferences(app) ?: return false
        if (readOrMigrate(app, secure) == null) return false
        if (!write(secure, emptyList())) return false
        return clearLegacy(app)
    }

    private fun readOrMigrate(context: Context, secure: SharedPreferences): List<String>? {
        val secureRaw = try {
            secure.getString(NOTES_KEY, null)
        } catch (_: Exception) {
            return null
        }

        if (secureRaw != null) {
            val stored = decode(secureRaw) ?: return null
            val normalized = JarvisNotesPolicy.normalizeEntries(stored)
            val encoded = encode(normalized)
            if (secureRaw != encoded && !write(secure, normalized)) return null
            // Não declarar a migração concluída enquanto a cópia em texto puro existir.
            if (!clearLegacy(context)) return null
            return normalized
        }

        val legacy = try {
            context.getSharedPreferences(LEGACY_PREFERENCES, Context.MODE_PRIVATE)
        } catch (_: Exception) {
            return null
        }
        val legacyRaw = try {
            legacy.getString(LEGACY_KEY, null)
        } catch (_: Exception) {
            return null
        } ?: return emptyList()

        val migrated = decode(legacyRaw) ?: return null
        val normalized = JarvisNotesPolicy.normalizeEntries(migrated)
        if (!write(secure, normalized)) return null

        // Nunca apagar a única cópia antes do commit criptografado.
        // Se a limpeza falhar, sinalizar indisponibilidade e tentar novamente na próxima leitura.
        if (!clearLegacy(context)) return null
        return normalized
    }

    private fun decode(raw: String): List<String>? {
        return try {
            val array = JSONArray(raw)
            val entries = ArrayList<String>(array.length())
            for (index in 0 until array.length()) {
                val value = array.opt(index) as? String ?: return null
                entries.add(value)
            }
            JarvisNotesPolicy.normalizeEntries(entries)
        } catch (_: Exception) {
            null
        }
    }

    private fun encode(entries: List<String>): String = JSONArray(entries).toString()

    private fun write(secure: SharedPreferences, entries: List<String>): Boolean = try {
        secure.edit().putString(NOTES_KEY, encode(entries)).commit()
    } catch (_: Exception) {
        false
    }

    private fun clearLegacy(context: Context): Boolean = try {
        context.getSharedPreferences(LEGACY_PREFERENCES, Context.MODE_PRIVATE)
            .edit().remove(LEGACY_KEY).commit()
    } catch (_: Exception) {
        false
    }

    private fun encryptedPreferences(context: Context): SharedPreferences? = try {
        val masterKey = MasterKey.Builder(context)
            .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
            .build()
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
