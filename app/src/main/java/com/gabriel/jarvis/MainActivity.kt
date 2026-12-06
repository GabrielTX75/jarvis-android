package com.gabriel.jarvis

import android.Manifest
import android.media.AudioAttributes
import android.app.Activity
import android.app.PendingIntent
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.webkit.JavascriptInterface
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.webkit.CookieManager
import android.net.Uri
import android.provider.Settings
import android.provider.ContactsContract
import android.os.Environment
import java.io.File
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.net.SocketTimeoutException
import java.util.concurrent.CompletableFuture
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import androidx.core.content.ContextCompat
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import androidx.webkit.WebViewAssetLoader
import java.util.Locale
import java.net.HttpURLConnection
import java.net.URL
import org.json.JSONObject
import org.json.JSONArray

class MainActivity : Activity(), RecognitionListener, TextToSpeech.OnInitListener {
    private var pendingWake = false
    private lateinit var webView: WebView
    private lateinit var assetLoader: WebViewAssetLoader
    private var recognizer: SpeechRecognizer? = null
    private var tts: TextToSpeech? = null
    private var ttsReady = false
    private var ttsInitDone = false
    private var ttsFailure: String? = null
    private var pendingSpeak: (() -> Unit)? = null
    private var pendingPermissionStart = false
    private var pendingBackgroundListen = false
    private var listening = false
    private var lastUtteranceId = ""
    @Volatile private var aiConfigPromptOpen = false
    @Volatile private var callbacksEnabled = true
    @Volatile private var pendingContactQuery: String? = null
    @Volatile private var pendingContactRequestId: String? = null

    private class AiRequest {
        val cancelled = AtomicBoolean(false)
        @Volatile var connection: HttpURLConnection? = null
    }

    private val aiExecutor = Executors.newFixedThreadPool(2)
    private val aiRequests = ConcurrentHashMap<String, AiRequest>()

    companion object {
        private const val REQ_AUDIO = 4102
        private const val REQ_NOTIF = 4103
        private const val REQ_BACKGROUND_LISTEN = 4104
        private const val REQ_API_FILE = 4105
        private const val REQ_CONTACTS = 4106
        private const val APP_HOST = "appassets.androidplatform.net"
        private const val APP_URL = "https://appassets.androidplatform.net/assets/index.html"
        private val SECRET_NAMES = setOf("busca_url", "busca_token", "ai_key", "groq_key", "gemini_key", "tavily_key", "brapi_key", "pin_hash", "picovoice_key")
        private val JS_READABLE_SECRET_NAMES = setOf("busca_url")
        private val JS_WRITABLE_SECRET_NAMES = SECRET_NAMES - "pin_hash"
    }

    private val secretPrefs by lazy {
        val masterKey = MasterKey.Builder(this).setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build()
        EncryptedSharedPreferences.create(
            this, "jarvis_segredos", masterKey,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM
        )
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        pendingWake = intent?.getBooleanExtra("wake", false) == true
        iniciarOuvirSeAtivo()
        window.statusBarColor = android.graphics.Color.rgb(7, 17, 31)
        window.navigationBarColor = android.graphics.Color.rgb(7, 17, 31)
        tts = TextToSpeech(this, this)
        assetLoader = WebViewAssetLoader.Builder()
            .addPathHandler("/assets/", WebViewAssetLoader.AssetsPathHandler(this))
            .build()

        webView = WebView(this)
        webView.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = false
            allowFileAccessFromFileURLs = false
            allowUniversalAccessFromFileURLs = false
            mixedContentMode = android.webkit.WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE
            javaScriptCanOpenWindowsAutomatically = false
            setSupportMultipleWindows(false)
            safeBrowsingEnabled = true
        }
        CookieManager.getInstance().setAcceptThirdPartyCookies(webView, false)
        webView.addJavascriptInterface(NativeBridge(), "JarvisAndroid")
        webView.webViewClient = object : WebViewClient() {
            override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? {
                val uri = request.url
                if (uri.host?.equals(APP_HOST, ignoreCase = true) == true) {
                    if (!isTrustedAssetOrigin(uri)) return notFoundResponse()
                    return assetLoader.shouldInterceptRequest(uri) ?: notFoundResponse()
                }
                return null
            }

            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                val uri = request.url
                if (isAppDocument(uri)) return false
                if (isTrustedAssetOrigin(uri)) return true
                if (uri.scheme == "https") {
                    return try {
                        startActivity(Intent(Intent.ACTION_VIEW, uri))
                        true
                    } catch (_: Exception) {
                        true
                    }
                }
                return true
            }
        }
        setContentView(webView)
        webView.loadUrl(APP_URL)
    }

    private fun isTrustedAssetOrigin(uri: Uri): Boolean =
        uri.scheme == "https" &&
            uri.host?.equals(APP_HOST, ignoreCase = true) == true &&
            uri.userInfo == null &&
            (uri.port == -1 || uri.port == 443)

    private fun isAppDocument(uri: Uri): Boolean =
        isTrustedAssetOrigin(uri) &&
            uri.path == "/assets/index.html" &&
            uri.query == null &&
            uri.fragment == null

    private fun notFoundResponse(): WebResourceResponse =
        WebResourceResponse(
            "text/plain",
            "UTF-8",
            404,
            "Not Found",
            emptyMap(),
            ByteArrayInputStream(ByteArray(0))
        )

    inner class NativeBridge {
        @JavascriptInterface fun scheduleReminder(title: String, eventTimeMillis: Long): String {
            if (Build.VERSION.SDK_INT >= 33 &&
                checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
                runOnUiThread { requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQ_NOTIF) }
                return "permission"
            }
            if (eventTimeMillis <= System.currentTimeMillis()) return "past"
            return try {
                val alarmManager = getSystemService(ALARM_SERVICE) as android.app.AlarmManager
                val safeTitle = title.take(160).ifBlank { "Compromisso" }
                val requestCode = (safeTitle + eventTimeMillis).hashCode()
                val intent = Intent(this@MainActivity, ReminderReceiver::class.java)
                    .putExtra("title", safeTitle)
                    .putExtra("event_time", eventTimeMillis)
                val pending = PendingIntent.getBroadcast(
                    this@MainActivity, requestCode, intent,
                    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
                )
                val triggerAt = maxOf(System.currentTimeMillis(), eventTimeMillis - 10 * 60 * 1000L)
                val exactAllowed = Build.VERSION.SDK_INT < 31 || alarmManager.canScheduleExactAlarms()
                if (exactAllowed) {
                    alarmManager.setExactAndAllowWhileIdle(android.app.AlarmManager.RTC_WAKEUP, triggerAt, pending)
                    "exact"
                } else {
                    alarmManager.setAndAllowWhileIdle(android.app.AlarmManager.RTC_WAKEUP, triggerAt, pending)
                    "approximate"
                }
            } catch (_: Exception) {
                "error"
            }
        }
        @JavascriptInterface fun openExactAlarmSettings() {
            if (Build.VERSION.SDK_INT >= 31) {
                runOnUiThread {
                    try {
                        startActivity(Intent(android.provider.Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM,
                            Uri.parse("package:$packageName")))
                    } catch (_: Exception) {}
                }
            }
        }
        @JavascriptInterface fun openDialer(number: String): Boolean {
            val clean = number.filter { it.isDigit() || it == '+' }
            if (clean.isBlank()) return false
            return try {
                runOnUiThread {
                    startActivity(Intent(Intent.ACTION_DIAL, Uri.parse("tel:$clean")))
                }
                true
            } catch (_: Exception) { false }
        }
        @JavascriptInterface fun setWhatsAppWatchContact(name: String): Boolean {
            val safeName = name.trim().take(100)
            if (safeName.isBlank()) return false
            return try {
                val saved = getSharedPreferences("jarvis_wpp_watch", MODE_PRIVATE).edit()
                    .putString("contact_name", safeName).commit()
                getSharedPreferences("jarvis_wpp_inbox", MODE_PRIVATE).edit().putString("items", "[]").commit()
                getSharedPreferences("jarvis_wpp", MODE_PRIVATE).edit().putBoolean("auto", false).apply()
                saved
            } catch (_: Exception) { false }
        }
        @JavascriptInterface fun getWhatsAppWatchContact(): String =
            getSharedPreferences("jarvis_wpp_watch", MODE_PRIVATE).getString("contact_name", "").orEmpty()
        @JavascriptInterface fun takeWhatsAppInbox(): String {
            val prefs = getSharedPreferences("jarvis_wpp_inbox", MODE_PRIVATE)
            val value = prefs.getString("items", "[]") ?: "[]"
            prefs.edit().putString("items", "[]").apply()
            return value.take(24 * 1024)
        }
        @JavascriptInterface fun findWhatsAppContacts(query: String, requestId: String) {
            val term = query.trim().take(80)
            val id = requestId.take(80)
            if (term.isBlank()) {
                js("jarvisContactSearchResult", "${JSONObject.quote(id)}, \"[]\", ${JSONObject.quote("Informe o nome do contato.")}")
                return
            }
            if (ContextCompat.checkSelfPermission(this@MainActivity, Manifest.permission.READ_CONTACTS) != PackageManager.PERMISSION_GRANTED) {
                pendingContactQuery = term
                pendingContactRequestId = id
                runOnUiThread { requestPermissions(arrayOf(Manifest.permission.READ_CONTACTS), REQ_CONTACTS) }
                return
            }
            searchWhatsAppContacts(term, id)
        }
        @JavascriptInterface fun openWhatsAppChat(number: String, message: String): Boolean {
            val clean = number.filter { it.isDigit() }
            if (clean.length !in 10..15) return false
            return try {
                val text = message.take(2000)
                val uri = Uri.parse("https://wa.me/$clean" + if (text.isNotBlank()) "?text=" + Uri.encode(text) else "")
                runOnUiThread { startActivity(Intent(Intent.ACTION_VIEW, uri).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
                true
            } catch (_: Exception) { false }
        }
        @JavascriptInterface fun openWhatsAppCall(number: String, video: Boolean): Boolean {
            val clean = number.filter { it.isDigit() }
            if (clean.length !in 10..15) return false
            return try {
                val uri = Uri.parse("https://wa.me/$clean")
                runOnUiThread { startActivity(Intent(Intent.ACTION_VIEW, uri).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
                true
            } catch (_: Exception) { false }
        }
        @JavascriptInterface fun startListening() { runOnUiThread { beginListening() } }
        @JavascriptInterface fun stopListening() { runOnUiThread { stopRecognition() } }
        @JavascriptInterface fun speak(text: String, id: String, rate: Float, pitch: Float) { runOnUiThread { speakNative(text, id, rate, pitch) } }
        @JavascriptInterface fun stopSpeaking() { runOnUiThread { tts?.stop() } }
        @JavascriptInterface fun platform(): String = "android-native"
        @JavascriptInterface fun openAppByName(query: String, requestId: String) {
            runOnUiThread {
                val r = AbrirApp.abrir(this@MainActivity, query)
                actionResult(requestId, r.ok, r.mensagem)
            }
        }
        @JavascriptInterface fun versao(): String = try {
            packageManager.getPackageInfo(packageName, 0).versionName ?: "desconhecida"
        } catch (e: Exception) {
            "desconhecida"
        }
        @JavascriptInterface fun codigos(): String = try {
            GeradorCodigo.listar(this@MainActivity).toString()
        } catch (e: Exception) {
            "[]"
        }
        /** Copia o código de um arquivo de Downloads/JARVIS para a área de transferência. */
        @JavascriptInterface fun copiarCodigo(caminho: String): Boolean = try {
            val arq = java.io.File(caminho).canonicalFile
            val pasta = Organizador.pastaCodigos().canonicalFile
            if (!arq.path.startsWith(pasta.path + java.io.File.separator)) {
                false
            } else {
                val cb = getSystemService(android.content.Context.CLIPBOARD_SERVICE) as android.content.ClipboardManager
                cb.setPrimaryClip(android.content.ClipData.newPlainText("JARVIS", arq.readText()))
                true
            }
        } catch (e: Exception) {
            false
        }
        @JavascriptInterface fun acessibilidadeLigada(): Boolean = JarvisAcessibilidade.ligada(this@MainActivity)
        @JavascriptInterface fun abrirAcessibilidade() {
            runOnUiThread {
                startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            }
        }
        @JavascriptInterface fun replyWhatsapp(key: String, text: String): Boolean =
            WhatsAppBridge.reply(this@MainActivity, key, text.take(600))
        @JavascriptInterface fun notificationAccessEnabled(): Boolean {
            val flat = Settings.Secure.getString(contentResolver, "enabled_notification_listeners") ?: return false
            return flat.contains(packageName)
        }
        @JavascriptInterface fun openNotificationAccess() {
            runOnUiThread {
                startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            }
        }
        @JavascriptInterface fun getSecret(name: String): String {
            // Somente a URL de busca é legível pela interface; hashes, tokens e chaves ficam no Kotlin.
            if (name !in SECRET_NAMES || name !in JS_READABLE_SECRET_NAMES) return ""
            return try { secretPrefs.getString(name, "") ?: "" } catch (e: Exception) { "" }
        }
        @JavascriptInterface fun hasSecret(name: String): Boolean {
            if (name !in SECRET_NAMES) return false
            return try { !secretPrefs.getString(name, "").isNullOrBlank() } catch (_: Exception) { false }
        }

        @JavascriptInterface fun createVaultPin(pin: String): Boolean {
            if (pin.length !in 3..128) return false
            val existing = try { secretPrefs.getString("pin_hash", "") ?: "" } catch (_: Exception) { return false }
            if (existing.isNotBlank()) return false
            val encoded = VaultPinVerifier.createHash(pin) ?: return false
            return try { secretPrefs.edit().putString("pin_hash", encoded).commit() } catch (_: Exception) { false }
        }

        @JavascriptInterface fun verifyVaultPin(pin: String): Boolean {
            val encoded = try { secretPrefs.getString("pin_hash", "") ?: "" } catch (_: Exception) { return false }
            return VaultPinVerifier.verify(pin, encoded)
        }

        @JavascriptInterface fun getMemoryFacts(): String = try {
            val array = JSONArray()
            JarvisMemoryStore.entries(this@MainActivity).forEach { entry ->
                array.put(JSONObject().put("text", entry.text).put("createdAt", entry.createdAt))
            }
            array.toString()
        } catch (_: Exception) {
            "[]"
        }

        @JavascriptInterface fun importLegacyMemory(factsJson: String): Boolean {
            val entries = parseMemoryEntries(factsJson) ?: return false
            return JarvisMemoryStore.importUiLegacy(this@MainActivity, entries)
        }

        @JavascriptInterface fun addMemoryFact(text: String): Boolean {
            if (text.length > MemoryFactsPolicy.MAX_FACT_LENGTH) return false
            return JarvisMemoryStore.add(this@MainActivity, text)
        }

        @JavascriptInterface fun removeMemoryFact(text: String, requestId: String) {
            if (text.isBlank() || text.length > MemoryFactsPolicy.MAX_FACT_LENGTH) {
                actionResult(requestId, false, "Memória inválida.")
                return
            }
            runOnUiThread {
                android.app.AlertDialog.Builder(this@MainActivity)
                    .setTitle("Excluir memória?")
                    .setMessage("Deseja excluir esta memória do armazenamento protegido?")
                    .setNegativeButton("Cancelar") { _, _ -> actionResult(requestId, false, "Exclusão cancelada.") }
                    .setPositiveButton("Excluir") { _, _ ->
                        val ok = JarvisMemoryStore.remove(this@MainActivity, text)
                        actionResult(requestId, ok, if (ok) "Memória excluída." else "Não foi possível confirmar a exclusão.")
                    }
                    .setOnCancelListener { actionResult(requestId, false, "Exclusão cancelada.") }
                    .show()
            }
        }

        @JavascriptInterface fun clearMemoryFacts(ignored: String, requestId: String) {
            if (JarvisMemoryStore.facts(this@MainActivity).isEmpty()) {
                actionResult(requestId, false, "Não há memórias para apagar.")
                return
            }
            runOnUiThread {
                android.app.AlertDialog.Builder(this@MainActivity)
                    .setTitle("Apagar todas as memórias?")
                    .setMessage("Esta ação remove os fatos salvos no armazenamento protegido.")
                    .setNegativeButton("Cancelar") { _, _ -> actionResult(requestId, false, "Exclusão cancelada.") }
                    .setPositiveButton("Apagar") { _, _ ->
                        val ok = JarvisMemoryStore.clear(this@MainActivity)
                        actionResult(requestId, ok, if (ok) "Memórias apagadas." else "Não foi possível confirmar a exclusão.")
                    }
                    .setOnCancelListener { actionResult(requestId, false, "Exclusão cancelada.") }
                    .show()
            }
        }

        @JavascriptInterface fun replaceMemoryFacts(factsJson: String, requestId: String) {
            val entries = parseMemoryEntries(factsJson)
            if (entries == null) {
                actionResult(requestId, false, "O backup de memórias é inválido.")
                return
            }
            runOnUiThread {
                android.app.AlertDialog.Builder(this@MainActivity)
                    .setTitle("Substituir memórias?")
                    .setMessage("As memórias protegidas atuais serão substituídas pelas memórias deste backup.")
                    .setNegativeButton("Cancelar") { _, _ -> actionResult(requestId, false, "Restauração cancelada.") }
                    .setPositiveButton("Substituir") { _, _ ->
                        val ok = JarvisMemoryStore.replace(this@MainActivity, entries)
                        actionResult(requestId, ok, if (ok) "Memórias restauradas." else "Não foi possível restaurar as memórias.")
                    }
                    .setOnCancelListener { actionResult(requestId, false, "Restauração cancelada.") }
                    .show()
            }
        }

        private fun parseMemoryEntries(json: String): List<MemoryFactEntry>? {
            if (json.length > 64 * 1024) return null
            return try {
                val array = JSONArray(json)
                if (array.length() > MemoryFactsPolicy.MAX_FACTS) return null
                val now = System.currentTimeMillis()
                val entries = ArrayList<MemoryFactEntry>(array.length())
                for (index in 0 until array.length()) {
                    when (val value = array.opt(index)) {
                        is JSONObject -> {
                            val text = value.opt("text") as? String ?: return null
                            if (text.length > MemoryFactsPolicy.MAX_FACT_LENGTH) return null
                            entries.add(MemoryFactEntry(text, value.optLong("createdAt", now)))
                        }
                        is String -> {
                            if (value.length > MemoryFactsPolicy.MAX_FACT_LENGTH) return null
                            entries.add(MemoryFactEntry(value, now))
                        }
                        else -> return null
                    }
                }
                MemoryFactsPolicy.normalizeEntries(entries)
            } catch (_: Exception) {
                null
            }
        }
        @JavascriptInterface fun requestAI(messagesJson: String, requestId: String) {
            submitAiRequest(messagesJson, requestId)
        }
        @JavascriptInterface fun cancelAI(requestId: String) {
            cancelAiRequest(requestId)
        }
        @JavascriptInterface fun searchConfigured(query: String, requestId: String) {
            submitSearchRequest(query, requestId)
        }
        @JavascriptInterface fun cancelSearch(requestId: String) {
            cancelAiRequest(requestId)
        }

        @JavascriptInterface fun chooseApiFile() {
            runOnUiThread {
                try {
                    val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                        addCategory(Intent.CATEGORY_OPENABLE)
                        type = "text/*"
                    }
                    startActivityForResult(intent, REQ_API_FILE)
                } catch (_: Exception) {
                    js("jarvisApiImportResult", "false, " + JSONObject.quote("Não foi possível abrir o seletor de arquivos."))
                }
            }
        }

        @JavascriptInterface fun testApi(name: String): String {
            val secretName = when (name) {
                "groq" -> "groq_key"
                "gemini" -> "gemini_key"
                "tavily" -> "tavily_key"
                "brapi" -> "brapi_key"
                else -> return "Serviço não reconhecido."
            }
            val key = try { secretPrefs.getString(secretName, "") ?: "" } catch (_: Exception) { "" }
            if (key.isBlank()) return "Chave não cadastrada."
            var connection: HttpURLConnection? = null
            return try {
                val target = when (name) {
                    "groq" -> "https://api.groq.com/openai/v1/models"
                    "gemini" -> "https://generativelanguage.googleapis.com/v1beta/models"
                    "tavily" -> "https://api.tavily.com/search"
                    else -> "https://brapi.dev/api/v2/stocks/quote?symbols=PETR4"
                }
                val conn = (URL(target).openConnection() as HttpURLConnection)
                connection = conn
                conn.instanceFollowRedirects = false
                conn.connectTimeout = 10000
                conn.readTimeout = 10000
                conn.requestMethod = if (name == "tavily") "POST" else "GET"
                conn.setRequestProperty("Accept", "application/json")
                ApiAuthHeaders.forProvider(name, key).forEach { (header, value) ->
                    conn.setRequestProperty(header, value)
                }
                if (name == "tavily") {
                    conn.doOutput = true
                    conn.setRequestProperty("Content-Type", "application/json")
                    val body = JSONObject().put("api_key", key).put("query", "teste de conexão").put("max_results", 1)
                    conn.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
                }
                val code = conn.responseCode
                if (code in 200..299) "Conexão confirmada." else "A API respondeu HTTP $code."
            } catch (_: java.net.SocketTimeoutException) {
                "Tempo esgotado. Verifique a internet e tente novamente."
            } catch (_: Exception) {
                "Não foi possível conectar. Verifique a chave e a internet."
            } finally {
                connection?.disconnect()
            }
        }
        @JavascriptInterface fun allFilesAccessEnabled(): Boolean =
            Build.VERSION.SDK_INT < 30 || Environment.isExternalStorageManager()
        @JavascriptInterface fun openAllFilesAccess() {
            runOnUiThread {
                val i = Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, Uri.parse("package:$packageName"))
                i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                startActivity(i)
            }
        }
        @JavascriptInterface fun transcribeLatestVoiceNote(sinceMs: String, requestId: String) {
            val since = sinceMs.toLongOrNull() ?: (System.currentTimeMillis() - 90_000L)
            Thread {
                val result: Pair<Boolean, String> = try {
                    if (!(Build.VERSION.SDK_INT < 30 || Environment.isExternalStorageManager())) {
                        Pair(false, "Ative o acesso a todos os arquivos para o JARVIS ouvir áudios.")
                    } else {
                        val ready = CompletableFuture<Boolean>()
                        runOnUiThread { AudioTranscriber.ensureModel(this@MainActivity) { ready.complete(it) } }
                        if (!ready.get(60, TimeUnit.SECONDS)) {
                            Pair(false, "O modelo de voz não carregou.")
                        } else {
                            var file: File? = null
                            val deadline = System.currentTimeMillis() + 20_000L
                            while (file == null && System.currentTimeMillis() < deadline) {
                                file = AudioTranscriber.newestVoiceNote(since)
                                if (file == null) Thread.sleep(1000)
                            }
                            if (file == null) {
                                Pair(false, "Não achei o áudio no celular.")
                            } else {
                                Thread.sleep(1500)
                                Pair(true, AudioTranscriber.transcribe(file))
                            }
                        }
                    }
                } catch (e: Exception) {
                    Pair(false, "Não consegui ouvir o áudio.")
                }
                js("jarvisAudioTranscript", "${JSONObjectQuote(requestId)}, ${result.first}, ${JSONObjectQuote(result.second)}")
            }.start()
        }
        @JavascriptInterface fun salvarWpp(auto: Boolean, nome: String, endpoint: String, model: String) {
            configureWppAndAiEndpoint(auto, nome, endpoint, model)
        }
        @JavascriptInterface fun picovoiceConfigurada(): Boolean = Cofre.ler(this@MainActivity, "picovoice_key").isNotEmpty()
        @JavascriptInterface fun ouvirSegundoPlanoAtivo(): Boolean = ouvirAtivo()
        @JavascriptInterface fun setOuvirSegundoPlano(on: Boolean): Boolean {
            runOnUiThread {
                val prefs = getSharedPreferences("jarvis_ouvir", MODE_PRIVATE)
                if (!on) {
                    pendingBackgroundListen = false
                    prefs.edit().putBoolean("ativo", false).apply()
                    stopService(Intent(this@MainActivity, JarvisOuvidoService::class.java))
                    js("jarvisBackgroundListeningResult", "'off', " + JSONObject.quote("Escuta em segundo plano desligada."))
                    return@runOnUiThread
                }

                val faltando = mutableListOf<String>()
                if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                    faltando += Manifest.permission.RECORD_AUDIO
                }
                if (Build.VERSION.SDK_INT >= 33 &&
                    checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
                    faltando += Manifest.permission.POST_NOTIFICATIONS
                }

                if (Manifest.permission.RECORD_AUDIO in faltando) {
                    pendingBackgroundListen = true
                    requestPermissions(faltando.toTypedArray(), REQ_BACKGROUND_LISTEN)
                    js("jarvisBackgroundListeningResult", "'pending', " + JSONObject.quote("Aguardando permissão do microfone do Android."))
                    return@runOnUiThread
                }

                if (Manifest.permission.POST_NOTIFICATIONS in faltando) {
                    requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQ_NOTIF)
                }
                prefs.edit().putBoolean("ativo", true).apply()
                if (iniciarOuvirSeAtivo()) {
                    js("jarvisBackgroundListeningResult", "'on', " + JSONObject.quote("Escuta em segundo plano ativada."))
                } else {
                    prefs.edit().putBoolean("ativo", false).apply()
                    js("jarvisBackgroundListeningResult", "'error', " + JSONObject.quote("O Android não permitiu iniciar a escuta. Confira a permissão do microfone."))
                }
            }
            return true
        }
        @JavascriptInterface fun overlayPermitida(): Boolean = Settings.canDrawOverlays(this@MainActivity)
        @JavascriptInterface fun abrirPermissaoOverlay() {
            runOnUiThread {
                startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName"))
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            }
        }
        @JavascriptInterface fun clearSecrets(): Boolean =
            try { secretPrefs.edit().clear().commit() } catch (e: Exception) { false }
        @JavascriptInterface fun setSecret(name: String, value: String): Boolean {
            if (name !in JS_WRITABLE_SECRET_NAMES || value.length > 4000) return false
            return try { secretPrefs.edit().putString(name, value).commit() } catch (e: Exception) { false }
        }

        // Lista fechada: o conteúdo da página não pode escolher pacotes arbitrários.
        @JavascriptInterface fun openApp(key: String, requestId: String) {
            val packages = mapOf(
                "youtube" to "com.google.android.youtube",
                "spotify" to "com.spotify.music",
                "chrome" to "com.android.chrome",
                "whatsapp" to "com.whatsapp",
                "maps" to "com.google.android.apps.maps",
                "playstore" to "com.android.vending",
                "youtubemusic" to "com.google.android.apps.youtube.music",
                "pydroid3" to "ru.iiec.pydroid3"
            )
            val packageName = packages[key.lowercase(Locale.ROOT)]
            runOnUiThread {
                if (packageName == null) {
                    actionResult(requestId, false, "Aplicativo não permitido nesta versão.")
                    return@runOnUiThread
                }
                try {
                    val launch = packageManager.getLaunchIntentForPackage(packageName)
                    if (launch == null) actionResult(requestId, false, "Esse aplicativo não está instalado ou não pode ser aberto.")
                    else {
                        launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                        startActivity(launch)
                        actionResult(requestId, true, "Aplicativo iniciado.")
                    }
                } catch (_: Exception) {
                    actionResult(requestId, false, "O Android não conseguiu abrir esse aplicativo.")
                }
            }
        }

        @JavascriptInterface fun searchWeb(query: String, requestId: String) {
            val clean = query.trim().take(240)
            runOnUiThread {
                if (clean.length < 2) {
                    actionResult(requestId, false, "Digite um termo de pesquisa maior.")
                    return@runOnUiThread
                }
                try {
                    val uri = Uri.parse("https://www.google.com/search?q=" + Uri.encode(clean))
                    startActivity(Intent(Intent.ACTION_VIEW, uri))
                    actionResult(requestId, true, "Pesquisa encaminhada ao navegador.")
                } catch (_: Exception) {
                    actionResult(requestId, false, "Não encontrei um navegador disponível para abrir a pesquisa.")
                }
            }
        }

        @JavascriptInterface fun openWebsite(address: String, requestId: String) {
            val raw = address.trim().take(2048)
            runOnUiThread {
                try {
                    val uri = Uri.parse(raw)
                    if (uri.scheme != "https" || uri.host.isNullOrBlank() || uri.userInfo != null) {
                        actionResult(requestId, false, "Endereço recusado. Só abro sites HTTPS válidos.")
                        return@runOnUiThread
                    }
                    startActivity(Intent(Intent.ACTION_VIEW, uri))
                    actionResult(requestId, true, "Site encaminhado ao navegador do aparelho.")
                } catch (_: Exception) {
                    actionResult(requestId, false, "Não encontrei um navegador disponível para abrir esse site.")
                }
            }
        }
    }

    private fun configureWppAndAiEndpoint(auto: Boolean, nome: String, endpoint: String, model: String) {
        val prefs = getSharedPreferences("jarvis_wpp", MODE_PRIVATE)
        prefs.edit().putBoolean("auto", auto).putString("nome", nome.take(60)).apply()
        val currentEndpoint = prefs.getString("endpoint", "") ?: ""
        val currentModel = prefs.getString("model", "") ?: ""
        val candidate = endpoint.trim()
        val cleanModel = model.trim()

        fun notifyConfig(ok: Boolean, savedEndpoint: String, savedModel: String, message: String) {
            val args = ok.toString() + ", " + JSONObject.quote(savedEndpoint.take(2048)) + ", " +
                JSONObject.quote(savedModel.take(120)) + ", " + JSONObject.quote(message.take(240))
            js("jarvisNativeAiConfigResult", args)
        }
        if (candidate.isBlank() || candidate.length > 2048 || cleanModel.isBlank() ||
            cleanModel.length > 120 || cleanModel.any { Character.isISOControl(it) }) {
            notifyConfig(false, currentEndpoint, currentModel, "Endpoint ou modelo inválido.")
            return
        }
        val validatedEndpoint = AiEndpointPolicy.validate(candidate)
        if (validatedEndpoint == null) {
            notifyConfig(false, currentEndpoint, currentModel,
                "Endpoint inválido. Use HTTPS remoto ou HTTP somente em localhost/127.0.0.1, sem usuário, senha, query ou fragmento.")
            return
        }
        val normalizedEndpoint = validatedEndpoint.normalized
        fun saveConfig() {
            prefs.edit().putString("endpoint", normalizedEndpoint).putString("model", cleanModel).apply()
            notifyConfig(true, normalizedEndpoint, cleanModel, "Servidor de IA configurado.")
        }
        if (validatedEndpoint.local) {
            try { secretPrefs.edit().remove("ai_approved_origin").remove("ai_approved_endpoint").apply() } catch (_: Exception) {}
            saveConfig()
            return
        }
        val approvedEndpoint = try { secretPrefs.getString("ai_approved_endpoint", "") ?: "" } catch (_: Exception) { "" }
        if (approvedEndpoint == normalizedEndpoint) {
            saveConfig()
            return
        }
        if (aiConfigPromptOpen) return
        aiConfigPromptOpen = true
        runOnUiThread {
            try {
                android.app.AlertDialog.Builder(this)
                    .setTitle("Autorizar servidor de IA")
                    .setMessage("O JARVIS enviará suas mensagens e a chave da IA para " + validatedEndpoint.display +
                        ". Só autorize se você confia nesse endpoint completo.")
                    .setPositiveButton("Autorizar") { _, _ ->
                        aiConfigPromptOpen = false
                        val saved = try {
                            secretPrefs.edit().putString("ai_approved_endpoint", normalizedEndpoint)
                                .remove("ai_approved_origin").commit()
                        } catch (_: Exception) { false }
                        if (saved) saveConfig()
                        else notifyConfig(false, currentEndpoint, currentModel, "Não foi possível salvar a autorização do servidor.")
                    }
                    .setNegativeButton("Cancelar") { _, _ ->
                        aiConfigPromptOpen = false
                        notifyConfig(false, currentEndpoint, currentModel, "Alteração do servidor cancelada.")
                    }
                    .setOnCancelListener {
                        aiConfigPromptOpen = false
                        notifyConfig(false, currentEndpoint, currentModel, "Alteração do servidor cancelada.")
                    }
                    .show()
            } catch (_: Exception) {
                aiConfigPromptOpen = false
                notifyConfig(false, currentEndpoint, currentModel, "Não foi possível confirmar o servidor.")
            }
        }
    }

    private fun submitAiRequest(messagesJson: String, requestId: String) {
        val id = requestId.take(80)
        if (!Regex("^[A-Za-z0-9_-]{1,80}$").matches(id)) {
            nativeAiResult(id, false, "", "", "Identificador de requisição inválido.")
            return
        }
        if (messagesJson.length > 400_000) {
            nativeAiResult(id, false, "", "", "A solicitação ultrapassou o limite permitido.")
            return
        }
        if (aiRequests.size >= 4) {
            nativeAiResult(id, false, "", "", "O JARVIS já está processando outras solicitações.")
            return
        }
        val pending = AiRequest()
        if (aiRequests.putIfAbsent(id, pending) != null) {
            nativeAiResult(id, false, "", "", "Identificador de requisição repetido.")
            return
        }
        try { aiExecutor.execute { performAiRequest(id, pending, messagesJson) } }
        catch (_: Exception) {
            aiRequests.remove(id, pending)
            nativeAiResult(id, false, "", "", "Não foi possível iniciar a solicitação à IA.")
        }
    }

    private fun submitSearchRequest(query: String, requestId: String) {
        val id = requestId.take(80)
        if (!Regex("^[A-Za-z0-9_-]{1,80}$").matches(id) || !id.startsWith("search-")) {
            nativeSearchResult(id, false, "", "Identificador de pesquisa inválido.")
            return
        }
        if (query.isBlank() || query.length > 240) {
            nativeSearchResult(id, false, "", "A consulta de pesquisa está vazia ou ultrapassa o limite.")
            return
        }
        if (aiRequests.size >= 4) {
            nativeSearchResult(id, false, "", "O JARVIS já está processando outras solicitações.")
            return
        }
        val pending = AiRequest()
        if (aiRequests.putIfAbsent(id, pending) != null) {
            nativeSearchResult(id, false, "", "Identificador de pesquisa repetido.")
            return
        }
        try { aiExecutor.execute { performSearchRequest(id, pending, query.trim()) } }
        catch (_: Exception) {
            aiRequests.remove(id, pending)
            nativeSearchResult(id, false, "", "Não foi possível iniciar a pesquisa.")
        }
    }

    private fun cancelAiRequest(requestId: String) {
        val id = requestId.take(80)
        aiRequests[id]?.let {
            it.cancelled.set(true)
            try { it.connection?.disconnect() } catch (_: Exception) {}
        }
    }

    private fun readBounded(input: java.io.InputStream, limit: Int): String {
        input.use {
            val output = ByteArrayOutputStream()
            val buffer = ByteArray(8192)
            var total = 0
            while (true) {
                val count = it.read(buffer)
                if (count < 0) break
                total += count
                if (total > limit) throw IOException("O conteúdo ultrapassou o limite permitido.")
                output.write(buffer, 0, count)
            }
            return output.toString("UTF-8")
        }
    }

    private fun cleanSearchField(value: String, limit: Int): String =
        value.filter { !Character.isISOControl(it) }.replace(Regex("\\s+"), " ").trim().take(limit)

    private fun isSafeSearchLink(value: String): Boolean = try {
        val uri = Uri.parse(value)
        (uri.scheme == "https" || uri.scheme == "http") &&
            !uri.host.isNullOrBlank() && uri.userInfo == null
    } catch (_: Exception) {
        false
    }

    private fun performSearchRequest(id: String, pending: AiRequest, query: String) {
        var connection: HttpURLConnection? = null
        try {
            if (pending.cancelled.get()) return
            val baseUrl = try { secretPrefs.getString("busca_url", "") ?: "" } catch (_: Exception) { "" }
            val token = try { secretPrefs.getString("busca_token", "") ?: "" } catch (_: Exception) { "" }
            if (baseUrl.isBlank() || token.isBlank()) {
                throw IllegalArgumentException("Configure o servidor e o token da busca nas configurações.")
            }
            val validated = AiEndpointPolicy.validate(baseUrl)
                ?: throw IllegalArgumentException("O endereço do servidor de busca não passou pela validação de segurança.")
            val target = validated.normalized.trimEnd('/') + "/busca?q=" + Uri.encode(query)
            connection = URL(target).openConnection() as? HttpURLConnection
                ?: throw IllegalArgumentException("Tipo de conexão não permitido.")
            pending.connection = connection
            if (pending.cancelled.get()) return
            connection.instanceFollowRedirects = false
            connection.connectTimeout = 10_000
            connection.readTimeout = 20_000
            connection.requestMethod = "GET"
            connection.setRequestProperty("Accept", "application/json")
            connection.setRequestProperty("X-Jarvis-Token", token)

            val status = connection.responseCode
            if (status in 300..399) {
                throw IllegalArgumentException("O servidor de busca redirecionou a solicitação. Confira o endereço configurado.")
            }
            if (status !in 200..299) {
                throw IllegalArgumentException("O servidor de busca respondeu HTTP " + status + ".")
            }
            val body = readBounded(connection.inputStream, 256_000)
            val response = try { JSONObject(body) } catch (_: Exception) {
                throw IllegalArgumentException("A resposta do servidor de busca não é um JSON válido.")
            }
            val resultados = response.optJSONArray("resultados") ?: JSONArray()
            val linhas = ArrayList<String>()
            for (index in 0 until minOf(resultados.length(), 5)) {
                val item = resultados.optJSONObject(index) ?: continue
                val titulo = cleanSearchField(item.optString("titulo", ""), 180)
                val link = cleanSearchField(item.optString("link", ""), 500)
                val trecho = cleanSearchField(item.optString("trecho", ""), 800)
                if (titulo.isBlank() && link.isBlank() && trecho.isBlank()) continue
                val linkSeguro = if (isSafeSearchLink(link)) link else ""
                val linha = buildString {
                    append(linhas.size + 1).append(". ").append(titulo.ifBlank { "Resultado sem título" })
                    if (linkSeguro.isNotBlank()) append("\n   Link: ").append(linkSeguro)
                    if (trecho.isNotBlank()) append("\n   Trecho: ").append(trecho)
                }
                linhas.add(linha)
            }
            if (linhas.isEmpty()) throw IllegalArgumentException("A busca não encontrou resultados.")
            if (!pending.cancelled.get()) nativeSearchResult(id, true, linhas.joinToString("\n"), null)
        } catch (_: SocketTimeoutException) {
            if (!pending.cancelled.get()) nativeSearchResult(id, false, "", "O servidor de busca demorou demais para responder.")
        } catch (e: IllegalArgumentException) {
            if (!pending.cancelled.get()) nativeSearchResult(id, false, "", e.message ?: "Configuração da busca inválida.")
        } catch (_: Exception) {
            if (!pending.cancelled.get()) nativeSearchResult(id, false, "", "Não foi possível concluir a pesquisa.")
        } finally {
            try { connection?.disconnect() } catch (_: Exception) {}
            pending.connection = null
            aiRequests.remove(id, pending)
        }
    }

    private fun performAiRequest(id: String, pending: AiRequest, messagesJson: String) {
        var connection: HttpURLConnection? = null
        try {
            if (pending.cancelled.get()) return
            val prefs = getSharedPreferences("jarvis_wpp", MODE_PRIVATE)
            val endpoint = prefs.getString("endpoint", "")?.trim().orEmpty()
            val model = prefs.getString("model", "")?.trim().orEmpty()
            if (endpoint.isBlank() || model.isBlank() || model.length > 120) {
                throw IllegalArgumentException("Configure o endereço e o modelo da IA.")
            }
            val validatedEndpoint = AiEndpointPolicy.validate(endpoint)
                ?: throw IllegalArgumentException("O endereço da IA não passou pela validação de segurança.")
            if (validatedEndpoint.normalized != endpoint) {
                throw IllegalArgumentException("Reconfigure o endpoint da IA para confirmar seu endereço normalizado.")
            }
            if (!validatedEndpoint.local) {
                val approved = try { secretPrefs.getString("ai_approved_endpoint", "") ?: "" } catch (_: Exception) { "" }
                if (approved != validatedEndpoint.normalized) {
                    throw IllegalArgumentException("Confirme o endpoint completo da IA nas configurações.")
                }
            }
            val messages = try { JSONArray(messagesJson) } catch (_: Exception) {
                throw IllegalArgumentException("Formato das mensagens inválido.")
            }
            if (messages.length() !in 1..60) throw IllegalArgumentException("Quantidade de mensagens inválida.")
            var totalChars = 0
            for (index in 0 until messages.length()) {
                val item = messages.optJSONObject(index) ?: throw IllegalArgumentException("Formato de mensagem inválido.")
                if (item.optString("role") !in setOf("system", "user", "assistant")) {
                    throw IllegalArgumentException("Papel de mensagem não permitido.")
                }
                val content = item.opt("content") as? String
                    ?: throw IllegalArgumentException("O conteúdo das mensagens deve ser texto.")
                totalChars += content.length
                if (totalChars > 300_000) throw IllegalArgumentException("O contexto ultrapassou o limite permitido.")
            }
            // Os dois provedores usam a camada compatível com Chat Completions.
            // O limite de saída fica a cargo do provedor para evitar parâmetros incompatíveis.
            val body = JSONObject().put("model", model).put("messages", messages)
                .put("stream", false)
            val bodyBytes = body.toString().toByteArray(Charsets.UTF_8)
            if (bodyBytes.size > 1_000_000) throw IllegalArgumentException("A solicitação ultrapassou o limite de tamanho.")

            connection = URL(validatedEndpoint.normalized).openConnection() as? HttpURLConnection
                ?: throw IllegalArgumentException("Tipo de conexão não permitido.")
            pending.connection = connection
            if (pending.cancelled.get()) return
            connection.instanceFollowRedirects = false
            connection.connectTimeout = 15_000
            connection.readTimeout = 180_000
            connection.requestMethod = "POST"
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
            connection.setRequestProperty("Accept", "application/json")
            val providerHost = Uri.parse(validatedEndpoint.normalized).host.orEmpty()
            val apiKey = try {
                when (providerHost) {
                    "generativelanguage.googleapis.com" ->
                        secretPrefs.getString("gemini_key", "") ?: ""
                    "api.groq.com" -> {
                        val groq = secretPrefs.getString("groq_key", "") ?: ""
                        if (groq.isNotBlank()) groq else secretPrefs.getString("ai_key", "") ?: ""
                    }
                    else -> secretPrefs.getString("ai_key", "") ?: ""
                }
            } catch (_: Exception) { "" }
            if (apiKey.isBlank()) {
                val providerName = if (providerHost == "generativelanguage.googleapis.com") "Gemini" else "Groq"
                throw IllegalArgumentException("Cadastre a chave de API do " + providerName + " no cofre do JARVIS.")
            }
            connection.setRequestProperty("Authorization", "Bearer " + apiKey)
            connection.outputStream.use { it.write(bodyBytes) }
            if (pending.cancelled.get()) return
            val status = connection.responseCode
            if (status in 300..399) throw IllegalArgumentException("O servidor redirecionou a solicitação. Configure o endereço final.")
            if (status !in 200..299) {
                val detail = try {
                    val errorText = connection.errorStream?.let { readBounded(it, 64_000) }.orEmpty()
                    val errorJson = JSONObject(errorText)
                    errorJson.optJSONObject("error")?.optString("message", "")
                        ?.ifBlank { errorJson.optString("message", "") }.orEmpty()
                } catch (_: Exception) { "" }
                val safeDetail = detail.filter { !Character.isISOControl(it) }.take(180)
                throw IllegalArgumentException("Servidor de IA respondeu HTTP " + status +
                    if (safeDetail.isNotBlank()) ": " + safeDetail else ".")
            }
            val responseText = readBounded(connection.inputStream, 2_000_000)
            val response = try { JSONObject(responseText) } catch (_: Exception) {
                throw IllegalArgumentException("A resposta do servidor não é um JSON válido.")
            }
            val first = response.optJSONArray("choices")?.optJSONObject(0)
                ?: throw IllegalArgumentException("O servidor não retornou uma resposta compatível.")
            val message = first.optJSONObject("message")
                ?: throw IllegalArgumentException("A resposta do servidor não contém uma mensagem.")
            val rawContent = message.opt("content")
            val answer = when (rawContent) {
                is String -> rawContent
                is JSONArray -> buildString {
                    for (index in 0 until rawContent.length()) {
                        when (val part = rawContent.opt(index)) {
                            is String -> append(part)
                            is JSONObject -> append(part.optString("text", ""))
                        }
                    }
                }
                else -> ""
            }
            if (answer.isBlank()) throw IllegalArgumentException("O modelo não retornou texto.")
            val finishReason = first.optString("finish_reason", "stop").take(40).ifBlank { "stop" }
            if (!pending.cancelled.get()) nativeAiResult(id, true, answer, finishReason, null)
        } catch (_: SocketTimeoutException) {
            if (!pending.cancelled.get()) nativeAiResult(id, false, "", "", "A IA demorou mais de 180 segundos para responder.")
        } catch (e: IllegalArgumentException) {
            if (!pending.cancelled.get()) nativeAiResult(id, false, "", "", e.message ?: "Configuração da IA inválida.")
        } catch (_: Exception) {
            if (!pending.cancelled.get()) nativeAiResult(id, false, "", "", "Não foi possível concluir a solicitação à IA.")
        } finally {
            try { connection?.disconnect() } catch (_: Exception) {}
            pending.connection = null
            aiRequests.remove(id, pending)
        }
    }

    private fun nativeAiResult(id: String, ok: Boolean, text: String, finishReason: String, error: String?) {
        val errorArg = if (error == null) "null" else JSONObject.quote(error.take(240))
        val args = JSONObject.quote(id) + ", " + ok + ", " +
            JSONObject.quote(text.take(300_000)) + ", " + JSONObject.quote(finishReason.take(40)) + ", " + errorArg
        js("jarvisNativeAIResult", args)
    }

    private fun nativeSearchResult(id: String, ok: Boolean, text: String, error: String?) {
        val errorArg = if (error == null) "null" else JSONObject.quote(error.take(240))
        val args = JSONObject.quote(id) + ", " + ok + ", " +
            JSONObject.quote(text.take(12_000)) + ", " + errorArg
        js("jarvisNativeSearchResult", args)
    }

    private fun cancelAllAiRequests(reason: String?) {
        for ((id, request) in aiRequests.entries.toList()) {
            request.cancelled.set(true)
            try { request.connection?.disconnect() } catch (_: Exception) {}
            if (reason != null) {
                if (id.startsWith("search-")) nativeSearchResult(id, false, "", reason)
                else nativeAiResult(id, false, "", "", reason)
            }
        }
    }

    private fun actionResult(requestId: String, ok: Boolean, message: String) {
        val id = org.json.JSONObject.quote(requestId.take(80))
        val msg = org.json.JSONObject.quote(message.take(240))
        js("jarvisNativeActionResult", "$id, $ok, $msg")
    }

    private fun js(name: String, args: String) {
        if (!callbacksEnabled || !::webView.isInitialized || isFinishing) return
        runOnUiThread {
            if (callbacksEnabled && ::webView.isInitialized) {
                webView.evaluateJavascript("window." + name + "(" + args + ")", null)
            }
        }
    }

    private fun beginListening() {
        if (isFinishing) return
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            pendingPermissionStart = true
            requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), REQ_AUDIO)
            return
        }
        if (!SpeechRecognizer.isRecognitionAvailable(this)) {
            js("jarvisNativeError", "'Nenhum serviço de reconhecimento de voz está instalado.' , 'unavailable'")
            return
        }
        stopRecognition()
        recognizer = try {
            if (Build.VERSION.SDK_INT >= 31 && SpeechRecognizer.isOnDeviceRecognitionAvailable(this))
                SpeechRecognizer.createOnDeviceSpeechRecognizer(this)
            else SpeechRecognizer.createSpeechRecognizer(this)
        } catch (_: Exception) { SpeechRecognizer.createSpeechRecognizer(this) }
        recognizer?.setRecognitionListener(this)
        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, "pt-BR")
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_PREFERENCE, "pt-BR")
            putExtra(RecognizerIntent.EXTRA_ONLY_RETURN_LANGUAGE_PREFERENCE, false)
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
            putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, true)
            putExtra(RecognizerIntent.EXTRA_CALLING_PACKAGE, packageName)
        }
        try { recognizer?.startListening(intent); listening = true }
        catch (_: Exception) { listening = false; js("jarvisNativeError", "'Falha ao iniciar o microfone.' , 'start'" ) }
    }

    private fun stopRecognition() {
        listening = false
        try { recognizer?.cancel() } catch (_: Exception) {}
        try { recognizer?.destroy() } catch (_: Exception) {}
        recognizer = null
    }

    private fun speakNative(text: String, id: String, rate: Float, pitch: Float) {
        lastUtteranceId = id
        val engine = tts
        if (engine == null) { finishSpeech(id, "O motor de voz não está disponível."); return }
        if (!ttsInitDone) {
            // O TTS ainda está iniciando: guarda a fala e toca quando onInit terminar.
            pendingSpeak = { speakNative(text, id, rate, pitch) }
            return
        }
        if (!ttsReady) { finishSpeech(id, ttsFailure ?: "O motor de voz não está pronto."); return }
        engine.setSpeechRate(rate.coerceIn(0.5f, 2.0f))
        engine.setPitch(pitch.coerceIn(0.1f, 1.5f))
        val result = engine.speak(text, TextToSpeech.QUEUE_FLUSH, null, "jarvis-$id")
        if (result == TextToSpeech.ERROR) finishSpeech(id, "Falha na síntese de voz.")
    }

    private fun finishSpeech(id: String, error: String?) {
        val errArg = if (error == null) "null" else org.json.JSONObject.quote(error)
        js("jarvisNativeTtsDone", "${JSONObjectQuote(id)}, $errArg")
    }

    private fun JSONObjectQuote(value: String): String = org.json.JSONObject.quote(value)
    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != REQ_API_FILE) return
        if (resultCode != RESULT_OK || data?.data == null) {
            js("jarvisApiImportResult", "false, " + JSONObject.quote("Importação cancelada."))
            return
        }
        try {
            val uri = data.data!!
            val raw = contentResolver.openInputStream(uri)?.use { input ->
                val bytes = ByteArrayOutputStream()
                val buffer = ByteArray(2048)
                var total = 0
                while (true) {
                    val count = input.read(buffer)
                    if (count < 0) break
                    total += count
                    if (total > 16 * 1024) throw IOException("O arquivo é maior que 16 KB.")
                    bytes.write(buffer, 0, count)
                }
                bytes.toByteArray().toString(Charsets.UTF_8)
            } ?: throw IOException("Não foi possível ler o arquivo.")
            val values = mutableMapOf<String, String>()
            raw.lineSequence().forEach { line ->
                val clean = line.trim()
                if (clean.isEmpty() || clean.startsWith("#") || clean.startsWith(";")) return@forEach
                val normalized = clean.removePrefix("export ").trim()
                val split = normalized.indexOf('=')
                if (split <= 0) return@forEach
                val name = normalized.substring(0, split).trim()
                var value = normalized.substring(split + 1).trim()
                if (value.length >= 2 && ((value.first() == '"' && value.last() == '"') ||
                    (value.first() == '\'' && value.last() == '\''))) {
                    value = value.substring(1, value.length - 1)
                }
                if (value.length > 4000) throw IOException("Uma das chaves ultrapassa o limite permitido.")
                if (name in setOf("GROQ_API_KEY", "GROQ_KEY")) values["groq_key"] = value
                if (name in setOf("GEMINI_API_KEY", "GOOGLE_API_KEY")) values["gemini_key"] = value
            }
            val groq = values["groq_key"].orEmpty()
            val gemini = values["gemini_key"].orEmpty()
            if (groq.isBlank() && gemini.isBlank()) throw IOException("Não encontrei GROQ_API_KEY nem GEMINI_API_KEY no arquivo.")
            val editor = secretPrefs.edit()
            if (groq.isNotBlank()) editor.putString("groq_key", groq).putString("ai_key", groq)
            if (gemini.isNotBlank()) editor.putString("gemini_key", gemini)
            if (!editor.commit()) throw IOException("Não foi possível salvar as chaves no cofre criptografado.")
            val summary = buildList {
                if (groq.isNotBlank()) add("Groq")
                if (gemini.isNotBlank()) add("Gemini")
            }.joinToString(" e ")
            js("jarvisApiImportResult", "true, " + JSONObject.quote("$summary importada(s) para o cofre criptografado."))
        } catch (e: Exception) {
            val message = (e.message ?: "Falha ao importar o arquivo.").filter { !Character.isISOControl(it) }.take(180)
            js("jarvisApiImportResult", "false, " + JSONObject.quote(message))
        }
    }

    override fun onInit(status: Int) {
        ttsInitDone = true
        val engine = tts
        if (status != TextToSpeech.SUCCESS || engine == null) {
            ttsFailure = "O motor de voz do Android não iniciou. Confira em Configurações > Idiomas > Saída de voz."
        } else {
            val languageOk = listOf(Locale("pt", "BR"), Locale("pt")).any { locale ->
                val r = engine.setLanguage(locale)
                r != TextToSpeech.LANG_MISSING_DATA && r != TextToSpeech.LANG_NOT_SUPPORTED
            }
            if (!languageOk) {
                ttsFailure = "Português não está instalado no motor de voz. Em Configurações > Idiomas > Saída de voz, baixe os dados de português do Brasil."
            }
            engine.setAudioAttributes(
                AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_ASSISTANT)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                    .build()
            )
            engine.setSpeechRate(0.95f)
            engine.setPitch(0.85f)
            engine.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                override fun onStart(utteranceId: String?) {}
                override fun onDone(utteranceId: String?) {
                    val id = utteranceId?.removePrefix("jarvis-") ?: return
                    finishSpeech(id, null)
                }
                @Deprecated("Deprecated in Java")
                override fun onError(utteranceId: String?) {
                    val id = utteranceId?.removePrefix("jarvis-") ?: return
                    finishSpeech(id, "Erro na reprodução da voz.")
                }
                override fun onError(utteranceId: String?, errorCode: Int) {
                    val id = utteranceId?.removePrefix("jarvis-") ?: return
                    finishSpeech(id, "Erro na reprodução da voz (código $errorCode).")
                }
            })
        }
        ttsReady = status == TextToSpeech.SUCCESS && ttsFailure == null
        pendingSpeak?.invoke()
        pendingSpeak = null
    }

    override fun onReadyForSpeech(params: Bundle?) { listening = true }
    override fun onBeginningOfSpeech() {}
    override fun onRmsChanged(rmsdB: Float) {}
    override fun onBufferReceived(buffer: ByteArray?) {}
    override fun onEndOfSpeech() { listening = false }
    override fun onError(error: Int) {
        listening = false
        val (message, code) = when (error) {
            SpeechRecognizer.ERROR_NETWORK, SpeechRecognizer.ERROR_NETWORK_TIMEOUT -> "Falha de rede no reconhecimento." to "network"
            SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "Permissão do microfone negada." to "permission"
            SpeechRecognizer.ERROR_AUDIO -> "Erro ao capturar áudio." to "audio"
            SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> "Não entendi. Pode repetir?" to "nomatch"
            SpeechRecognizer.ERROR_RECOGNIZER_BUSY -> "Reconhecimento ocupado; tentando novamente." to "busy"
            else -> "Reconhecimento de voz falhou (código $error)." to "voice"
        }
        js("jarvisNativeError", "${JSONObjectQuote(message)}, ${JSONObjectQuote(code)}")
    }
    override fun onResults(results: Bundle?) {
        listening = false
        val text = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull().orEmpty()
        js("jarvisNativeResult", "${JSONObjectQuote(text)}, true")
    }
    override fun onPartialResults(partialResults: Bundle?) {
        val text = partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull().orEmpty()
        if (text.isNotBlank()) js("jarvisNativeResult", "${JSONObjectQuote(text)}, false")
    }
    override fun onEvent(eventType: Int, params: Bundle?) {}

    private fun searchWhatsAppContacts(query: String, requestId: String) {
        val result = JSONArray()
        try {
            val projection = arrayOf(
                ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME,
                ContactsContract.CommonDataKinds.Phone.NUMBER
            )
            contentResolver.query(
                ContactsContract.CommonDataKinds.Phone.CONTENT_URI,
                projection,
                "${ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME} LIKE ?",
                arrayOf("%${query.replace("%", "").replace("_", "")}%"),
                "${ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME} ASC"
            )?.use { cursor ->
                val nameColumn = cursor.getColumnIndex(ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME)
                val numberColumn = cursor.getColumnIndex(ContactsContract.CommonDataKinds.Phone.NUMBER)
                val seen = HashSet<String>()
                while (cursor.moveToNext() && result.length() < 8) {
                    val name = if (nameColumn >= 0) cursor.getString(nameColumn).orEmpty() else ""
                    val number = if (numberColumn >= 0) cursor.getString(numberColumn).orEmpty() else ""
                    val rawDigits = number.filter { it.isDigit() }
                    val digits = if (rawDigits.length == 10 || rawDigits.length == 11) "55$rawDigits" else rawDigits
                    if (name.isNotBlank() && digits.length in 12..15 && seen.add(digits)) {
                        result.put(JSONObject().put("name", name.take(100)).put("number", digits))
                    }
                }
            }
            js("jarvisContactSearchResult", "${JSONObject.quote(requestId)}, ${JSONObject.quote(result.toString())}, null")
        } catch (_: Exception) {
            js("jarvisContactSearchResult", "${JSONObject.quote(requestId)}, \"[]\", ${JSONObject.quote("Não foi possível consultar os contatos deste aparelho.")}")
        }
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQ_CONTACTS) {
            val query = pendingContactQuery
            val id = pendingContactRequestId
            pendingContactQuery = null
            pendingContactRequestId = null
            if (query != null && id != null) {
                if (grantResults.firstOrNull() == PackageManager.PERMISSION_GRANTED) searchWhatsAppContacts(query, id)
                else js("jarvisContactSearchResult", "${JSONObject.quote(id)}, \"[]\", ${JSONObject.quote("Permissão de contatos negada. Informe o número ou autorize o acesso nas configurações do Android.")}")
            }
        } else if (requestCode == REQ_BACKGROUND_LISTEN) {
            val shouldStart = pendingBackgroundListen
            pendingBackgroundListen = false
            if (shouldStart) {
                val prefs = getSharedPreferences("jarvis_ouvir", MODE_PRIVATE)
                val microphoneGranted =
                    checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
                if (microphoneGranted) {
                    prefs.edit().putBoolean("ativo", true).apply()
                    if (iniciarOuvirSeAtivo()) {
                        val notificationsGranted = Build.VERSION.SDK_INT < 33 ||
                            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED
                        val message = if (notificationsGranted) {
                            "Escuta em segundo plano ativada."
                        } else {
                            "Escuta ativada. O Android bloqueou notificações; confira os apps ativos para ver o serviço."
                        }
                        js("jarvisBackgroundListeningResult", "'on', " + JSONObject.quote(message))
                    } else {
                        prefs.edit().putBoolean("ativo", false).apply()
                        js("jarvisBackgroundListeningResult", "'error', " +
                            JSONObject.quote("O Android não permitiu iniciar a escuta. Confira as permissões e tente novamente."))
                    }
                } else {
                    prefs.edit().putBoolean("ativo", false).apply()
                    stopService(Intent(this, JarvisOuvidoService::class.java))
                    js("jarvisBackgroundListeningResult", "'off', " +
                        JSONObject.quote("Permissão do microfone negada. A escuta em segundo plano não foi ativada."))
                }
            }
        } else if (requestCode == REQ_AUDIO && pendingPermissionStart) {
            pendingPermissionStart = false
            if (grantResults.firstOrNull() == PackageManager.PERMISSION_GRANTED) beginListening()
            else js("jarvisNativeError", "'Permissão do microfone negada. Libere nas configurações do Android.' , 'permission'")
        }
    }

    override fun onResume() {
        super.onResume()
        if (::webView.isInitialized) webView.evaluateJavascript("window.jarvisNativeResume && window.jarvisNativeResume()", null)
        JarvisOuvidoService.telaAtiva(true)
        if (pendingWake && ::webView.isInitialized) { pendingWake = false; js("jarvisWake", "") }
    }
    override fun onPause() {
        cancelAllAiRequests("Consulta interrompida porque o JARVIS foi para segundo plano.")
        stopRecognition()
        JarvisOuvidoService.telaAtiva(false)
        super.onPause()
    }
    override fun onNewIntent(intent: Intent?) {
        super.onNewIntent(intent)
        if (intent?.getBooleanExtra("wake", false) == true && ::webView.isInitialized) js("jarvisWake", "")
    }

    private fun ouvirAtivo(): Boolean =
        getSharedPreferences("jarvis_ouvir", MODE_PRIVATE).getBoolean("ativo", false)

    private fun iniciarOuvirSeAtivo(): Boolean {
        if (!ouvirAtivo()) return false
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            getSharedPreferences("jarvis_ouvir", MODE_PRIVATE).edit().putBoolean("ativo", false).apply()
            return false
        }
        return try {
            ContextCompat.startForegroundService(this, Intent(this, JarvisOuvidoService::class.java))
            true
        } catch (_: Exception) {
            getSharedPreferences("jarvis_ouvir", MODE_PRIVATE).edit().putBoolean("ativo", false).apply()
            false
        }
    }

    override fun onDestroy() {
        callbacksEnabled = false
        cancelAllAiRequests(null)
        aiExecutor.shutdownNow()
        aiRequests.clear()
        stopRecognition()
        tts?.stop(); tts?.shutdown(); tts = null
        if (::webView.isInitialized) { webView.removeJavascriptInterface("JarvisAndroid"); webView.destroy() }
        super.onDestroy()
    }
}
