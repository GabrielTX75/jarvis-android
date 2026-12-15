package org.openjarvis.android

import android.app.Activity
import android.app.AlertDialog
import android.graphics.Color
import android.graphics.Typeface
import android.os.Bundle
import android.view.Gravity
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors

class MainActivity : Activity() {
    private val worker = Executors.newSingleThreadExecutor()
    private lateinit var prefs: android.content.SharedPreferences
    private lateinit var transcript: LinearLayout
    private lateinit var input: EditText
    private lateinit var status: TextView
    private lateinit var sendButton: Button
    private var requestInFlight = false
    private var provider = "Groq"

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = Color.rgb(5, 12, 20)
        window.navigationBarColor = Color.rgb(5, 12, 20)
        val masterKey = MasterKey.Builder(this)
            .setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build()
        prefs = EncryptedSharedPreferences.create(
            this, "openjarvis_secure", masterKey,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM
        )
        provider = prefs.getString("provider", "Groq") ?: "Groq"
        buildScreen()
        restoreHistory()
        if (prefs.getString("groq_key", "").isNullOrBlank() &&
            prefs.getString("gemini_key", "").isNullOrBlank()) {
            showSettings()
        }
    }

    private fun buildScreen() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(18, 18, 18, 14)
            setBackgroundColor(Color.rgb(5, 12, 20))
        }
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val title = TextView(this).apply {
            text = "OPENJARVIS"
            textSize = 21f
            setTextColor(Color.rgb(70, 220, 245))
            typeface = Typeface.DEFAULT_BOLD
        }
        status = TextView(this).apply {
            text = "  •  PRONTO"
            textSize = 11f
            setTextColor(Color.rgb(130, 190, 205))
        }
        val settings = Button(this).apply {
            text = "⚙"
            setOnClickListener { showSettings() }
        }
        header.addView(title, LinearLayout.LayoutParams(0, -2, 1f))
        header.addView(status)
        header.addView(settings)
        root.addView(header)

        val scroll = ScrollView(this).apply {
            isFillViewport = true
            setBackgroundColor(Color.rgb(9, 19, 29))
        }
        transcript = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(12, 12, 12, 12)
        }
        scroll.addView(transcript)
        root.addView(scroll, LinearLayout.LayoutParams(-1, 0, 1f))

        input = EditText(this).apply {
            hint = "Converse com o OpenJarvis..."
            setHintTextColor(Color.GRAY)
            setTextColor(Color.WHITE)
            setBackgroundColor(Color.rgb(20, 34, 46))
            setPadding(14, 10, 14, 10)
            minLines = 2
            maxLines = 4
        }
        root.addView(input, LinearLayout.LayoutParams(-1, -2))
        val actions = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        val providerButton = Button(this).apply {
            text = provider.uppercase()
            setOnClickListener {
                provider = if (provider == "Groq") "Gemini" else "Groq"
                prefs.edit().putString("provider", provider).apply()
                text = provider.uppercase()
            }
        }
        sendButton = Button(this).apply {
            text = "ENVIAR"
            setOnClickListener { sendMessage() }
        }
        actions.addView(providerButton, LinearLayout.LayoutParams(0, -2, 1f))
        actions.addView(sendButton, LinearLayout.LayoutParams(0, -2, 1f))
        root.addView(actions)
        setContentView(root)
        addBubble("Sistema", "Adaptação Android experimental. Configure sua chave de API nas configurações.")
    }

    private fun addBubble(who: String, message: String) {
        val view = TextView(this).apply {
            text = "$who\n$message"
            textSize = 15f
            setTextColor(if (who == "Você") Color.WHITE else Color.rgb(170, 225, 235))
            setPadding(12, 10, 12, 10)
            setBackgroundColor(if (who == "Você") Color.rgb(24, 48, 65) else Color.rgb(13, 31, 43))
        }
        val lp = LinearLayout.LayoutParams(-1, -2).apply {
            setMargins(0, 0, 0, 10)
        }
        transcript.addView(view, lp)
    }

    private fun restoreHistory() {
        val saved = prefs.getString("history", "[]") ?: "[]"
        try {
            val arr = JSONArray(saved)
            for (i in 0 until arr.length()) {
                val item = arr.getJSONObject(i)
                addBubble(item.optString("role"), item.optString("text"))
            }
        } catch (_: Exception) { }
    }

    private fun saveHistory(role: String, text: String) {
        val arr = try { JSONArray(prefs.getString("history", "[]")) } catch (_: Exception) { JSONArray() }
        arr.put(JSONObject().put("role", role).put("text", text))
        while (arr.length() > 24) arr.remove(0)
        prefs.edit().putString("history", arr.toString()).apply()
    }

    private fun sendMessage() {
        val message = input.text.toString().trim()
        if (message.isEmpty() || requestInFlight) return
        // Keep one request active: the next turn then captures the completed
        // assistant reply instead of a history snapshot taken too early.
        // Freeze the provider together with its key for this queued request.
        // The UI may switch providers before the worker starts executing it.
        val selectedProvider = provider
        val keyName = if (selectedProvider == "Groq") "groq_key" else "gemini_key"
        val key = prefs.getString(keyName, "") ?: ""
        if (key.isBlank()) {
            Toast.makeText(this, "Configure a chave de $selectedProvider nas configurações.", Toast.LENGTH_LONG).show()
            showSettings()
            return
        }
        requestInFlight = true
        sendButton.isEnabled = false
        input.setText("")
        addBubble("Você", message)
        saveHistory("Você", message)
        // Capture this turn's history before background work. Later sends must not
        // mutate the context used by an already queued request.
        val historySnapshot = prefs.getString("history", "[]") ?: "[]"
        status.text = "  •  PROCESSANDO"
        worker.execute {
            val answer = try {
                if (selectedProvider == "Groq") callGroq(key, message, historySnapshot)
                else callGemini(key, message, historySnapshot)
            } catch (e: Exception) {
                "Falha na conexão: ${e.message ?: "erro desconhecido"}"
            }
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                addBubble("OpenJarvis", answer)
                saveHistory("OpenJarvis", answer)
                status.text = "  •  PRONTO"
                requestInFlight = false
                sendButton.isEnabled = true
            }
        }
    }

    private fun callGroq(key: String, message: String, historyJson: String): String {
        val history = JSONArray()
        history.put(JSONObject().put("role", "system").put("content",
            "Você é um assistente útil. Responda em português brasileiro, com clareza."))
        val saved = JSONArray(historyJson)
        val start = maxOf(0, saved.length() - 10)
        for (i in start until maxOf(start, saved.length() - 1)) {
            val item = saved.getJSONObject(i)
            val role = if (item.optString("role") == "Você") "user" else "assistant"
            history.put(JSONObject().put("role", role).put("content", item.optString("text")))
        }
        history.put(JSONObject().put("role", "user").put("content", message))
        val body = JSONObject()
            .put("model", "llama-3.3-70b-versatile")
            .put("messages", history)
            .put("temperature", 0.7)
        val response = request(
            "https://api.groq.com/openai/v1/chat/completions",
            body.toString(), "Bearer $key"
        )
        return JSONObject(response).getJSONArray("choices").getJSONObject(0)
            .getJSONObject("message").getString("content")
    }

    private fun callGemini(key: String, message: String, historyJson: String): String {
        val saved = JSONArray(historyJson)
        val parts = JSONArray()
        val start = maxOf(0, saved.length() - 10)
        // sendMessage() persists the current user turn before this provider call.
        // Exclude that final saved item here, then append it exactly once below.
        for (i in start until maxOf(start, saved.length() - 1)) {
            val item = saved.getJSONObject(i)
            parts.put(JSONObject().put("role",
                if (item.optString("role") == "Você") "user" else "model")
                .put("parts", JSONArray().put(JSONObject().put("text", item.optString("text")))))
        }
        parts.put(JSONObject().put("role", "user")
            .put("parts", JSONArray().put(JSONObject().put("text", message))))
        val body = JSONObject().put("contents", parts)
        val url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
        val response = request(url, body.toString(), null, key)
        return JSONObject(response).getJSONArray("candidates").getJSONObject(0)
            .getJSONObject("content").getJSONArray("parts").getJSONObject(0).getString("text")
    }

    private fun request(url: String, body: String, authorization: String?, geminiApiKey: String? = null): String {
        val conn = (URL(url).openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"
            instanceFollowRedirects = false
            connectTimeout = 20000
            readTimeout = 45000
            doOutput = true
            setRequestProperty("Content-Type", "application/json")
            if (authorization != null) setRequestProperty("Authorization", authorization)
            if (geminiApiKey != null) setRequestProperty("x-goog-api-key", geminiApiKey)
        }
        try {
            conn.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
            val stream = if (conn.responseCode in 200..299) conn.inputStream else conn.errorStream
            val result = stream.bufferedReader().use { it.readText() }
            if (conn.responseCode !in 200..299) {
                throw IllegalStateException("HTTP ${conn.responseCode}: ${result.take(300)}")
            }
            return result
        } finally {
            conn.disconnect()
        }
    }

    private fun showSettings() {
        val groq = EditText(this).apply {
            hint = "Chave da API Groq"
            setText(prefs.getString("groq_key", ""))
            inputType = 129
        }
        val gemini = EditText(this).apply {
            hint = "Chave da API Gemini"
            setText(prefs.getString("gemini_key", ""))
            inputType = 129
        }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(24, 8, 24, 0)
            addView(groq)
            addView(gemini)
        }
        AlertDialog.Builder(this)
            .setTitle("Configuração de IA")
            .setMessage("As chaves ficam armazenadas localmente em preferências criptografadas. Não as compartilhe.")
            .setView(box)
            .setPositiveButton("Salvar") { _, _ ->
                prefs.edit()
                    .putString("groq_key", groq.text.toString().trim())
                    .putString("gemini_key", gemini.text.toString().trim())
                    .apply()
                Toast.makeText(this, "Configurações salvas neste aparelho.", Toast.LENGTH_SHORT).show()
            }
            .setNegativeButton("Cancelar", null)
            .show()
    }

    override fun onDestroy() {
        worker.shutdown()
        super.onDestroy()
    }
}
