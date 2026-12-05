package com.gabriel.jarvis

import android.content.Context
import android.content.SharedPreferences
import android.os.Environment
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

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
    private const val MIRROR_KEY_ALIAS = "jarvis_memory_folder_key_v1"
    private val MIRROR_HEADER = byteArrayOf(0x4a, 0x56, 0x4d, 0x31)

    @Synchronized
    fun entries(context: Context): List<MemoryFactEntry> {
        val app = context.applicationContext
        val secure = encryptedPreferences(app) ?: return readLegacyEntries(app)
        val loaded = readOrMigrate(app, secure) ?: return readLegacyEntries(app)
        mirrorToFolder(app, loaded)
        return loaded
    }

    @Synchronized
    fun facts(context: Context): List<String> = entries(context).map { it.text }

    @Synchronized
    fun add(context: Context, fact: String): Boolean {
        val clean = MemoryFactsPolicy.normalize(listOf(fact)).firstOrNull() ?: return false
        val app = context.applicationContext
        val secure = encryptedPreferences(app) ?: return false
        val current = readOrMigrate(app, secure) ?: return false
        val updated = MemoryFactsPolicy.normalizeEntries(current + MemoryFactEntry(clean, System.currentTimeMillis()))
        val saved = write(secure, updated)
        if (saved) mirrorToFolder(app, updated)
        return saved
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
        val saved = write(secure, updated)
        if (saved) mirrorToFolder(app, updated)
        return saved
    }

    @Synchronized
    fun importUiLegacy(context: Context, legacyEntries: List<MemoryFactEntry>): Boolean {
        val app = context.applicationContext
        val secure = encryptedPreferences(app) ?: return false
        val current = readOrMigrate(app, secure) ?: return false
        val migrated = try { secure.getBoolean(UI_MIGRATION_KEY, false) } catch (_: Exception) { return false }
        if (migrated) return true
        val updated = MemoryFactsPolicy.normalizeEntries(current + legacyEntries)
        val saved = try {
            secure.edit().putString(FACTS_KEY, encode(updated))
                .putBoolean(UI_MIGRATION_KEY, true).commit()
        } catch (_: Exception) { false }
        if (saved) mirrorToFolder(app, updated)
        return saved
    }

    /** Substituição usada somente após confirmação nativa do usuário ao restaurar um backup. */
    @Synchronized
    fun replace(context: Context, entries: List<MemoryFactEntry>): Boolean {
        val app = context.applicationContext
        val secure = encryptedPreferences(app) ?: return false
        if (readOrMigrate(app, secure) == null) return false
        val updated = MemoryFactsPolicy.normalizeEntries(entries)
        val saved = try {
            secure.edit().putString(FACTS_KEY, encode(updated))
                .putBoolean(UI_MIGRATION_KEY, true).commit()
        } catch (_: Exception) { false }
        if (saved) mirrorToFolder(app, updated)
        return saved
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
        val saved = try {
            secure.edit().remove(FACTS_KEY).putBoolean(UI_MIGRATION_KEY, true).commit()
        } catch (_: Exception) { false }
        if (saved) try { mirrorFile(app)?.delete() } catch (_: Exception) {}
        return saved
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
        val legacyRaw = try { legacy.getString(FACTS_KEY, null) } catch (_: Exception) { return null }
        if (legacyRaw == null) {
            val mirrored = readFolderMirror(context)
            if (mirrored != null) {
                val saved = try { secure.edit().putString(FACTS_KEY, encode(mirrored)).commit() } catch (_: Exception) { false }
                return if (saved) mirrored else null
            }
            return if (mirrorFile(context)?.exists() == true) null else emptyList()
        }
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


    private fun memoryRoot(): File? {
        if (!Organizador.temAcesso()) return null
        return File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), "JARVIS")
    }

    private fun mirrorFile(): File? = memoryRoot()?.let { File(File(it, "memoria"), "memorias.jvmem") }

    private fun mirrorToFolder(context: Context, entries: List<MemoryFactEntry>) {
        try {
            val root = memoryRoot() ?: return
            listOf("memoria", "perfil", "pessoas", "projetos", "configuracoes", "historico", "backups")
                .forEach { File(root, it).mkdirs() }
            val destination = File(File(root, "memoria"), "memorias.jvmem")
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.ENCRYPT_MODE, mirrorKey() ?: return)
            val encrypted = cipher.doFinal(encode(entries).toByteArray(Charsets.UTF_8))
            val payload = MIRROR_HEADER + cipher.iv + encrypted
            val temporary = File(destination.parentFile, destination.name + ".tmp")
            temporary.writeBytes(payload)
            if (!temporary.renameTo(destination)) {
                destination.writeBytes(payload)
                temporary.delete()
            }
        } catch (_: Exception) {
            // A memória privada criptografada continua sendo a fonte principal.
        }
    }

    private fun readFolderMirror(context: Context): List<MemoryFactEntry>? {
        return try {
            val file = mirrorFile() ?: return null
            if (!file.isFile) return null
            val raw = file.readBytes()
            if (raw.size <= 32 || !raw.copyOfRange(0, 4).contentEquals(MIRROR_HEADER)) return null
            val key = mirrorKey() ?: return null
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(128, raw.copyOfRange(4, 16)))
            decode(String(cipher.doFinal(raw.copyOfRange(16, raw.size)), Charsets.UTF_8))
        } catch (_: Exception) { null }
    }

    private fun mirrorKey(): SecretKey? {
        return try {
            val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
            val existing = store.getKey(MIRROR_KEY_ALIAS, null) as? SecretKey
            if (existing != null) return existing
            val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
            generator.init(KeyGenParameterSpec.Builder(
                MIRROR_KEY_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
            ).setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setRandomizedEncryptionRequired(true).build())
            generator.generateKey()
        } catch (_: Exception) { null }
    }

    private fun readLegacyEntries(context: Context): List<MemoryFactEntry> {
        val raw = try {
            context.getSharedPreferences(LEGACY_PREFERENCES, Context.MODE_PRIVATE).getString(FACTS_KEY, null)
        } catch (_: Exception) {
            null
        } ?: return emptyList()
        return decode(raw) ?: emptyList()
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
