package dev.jarvisremote

import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors

/**
 * Minimal chat client for an OpenAI-compatible endpoint (the Jarvis proxy),
 * reached over Tailscale. The server URL and optional token are user config
 * stored on the device; nothing is hardcoded.
 */
class MainActivity : AppCompatActivity() {
    private val io = Executors.newSingleThreadExecutor()
    private val history = JSONArray()

    private lateinit var log: TextView
    private lateinit var status: TextView
    private lateinit var input: EditText
    private lateinit var scroll: ScrollView

    private val prefs get() = getSharedPreferences("jarvis", Context.MODE_PRIVATE)
    private val baseUrl get() = prefs.getString("url", "")!!.trim().trimEnd('/')
    private val token get() = prefs.getString("token", "")!!.trim()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        log = findViewById(R.id.log)
        status = findViewById(R.id.status)
        input = findViewById(R.id.input)
        scroll = findViewById(R.id.scroll)
        findViewById<Button>(R.id.sendButton).setOnClickListener { send() }
        findViewById<Button>(R.id.settingsButton).setOnClickListener { showSettings() }
        val linked = intent?.data?.let { applyLink(it.toString()) } ?: false
        if (baseUrl.isEmpty() && !linked) showSettings() else checkHealth()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        if (intent.data?.let { applyLink(it.toString()) } == true) checkHealth()
    }

    /**
     * Accepts either a jarvisremote://connect?url=...&token=... link (printed by
     * scripts/Start-JarvisRemote.ps1) or a plain https URL. Returns true if it
     * stored a server address.
     */
    private fun applyLink(text: String): Boolean {
        val t = text.trim()
        val uri = Uri.parse(t)
        val isLink = uri.scheme == "jarvisremote"
        val url = when {
            isLink -> uri.getQueryParameter("url")
            t.startsWith("https://") || t.startsWith("http://") -> t
            else -> null
        } ?: return false
        val tok = if (isLink) uri.getQueryParameter("token") ?: "" else token
        prefs.edit().putString("url", url).putString("token", tok).apply()
        return true
    }

    private fun pasteFromClipboard() {
        val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        val text = cm.primaryClip?.getItemAt(0)?.text?.toString().orEmpty()
        if (applyLink(text)) checkHealth() else status.text = "Clipboard has no Jarvis link"
    }

    override fun onDestroy() {
        io.shutdownNow()
        super.onDestroy()
    }

    private fun append(text: String) {
        runOnUiThread {
            log.append(text + "\n\n")
            scroll.post { scroll.fullScroll(ScrollView.FOCUS_DOWN) }
        }
    }

    private fun showSettings() {
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(48, 24, 48, 0)
        }
        val url = EditText(this).apply {
            hint = getString(R.string.url_hint)
            setText(baseUrl)
        }
        val tok = EditText(this).apply {
            hint = getString(R.string.token_hint)
            setText(token)
        }
        box.addView(url)
        box.addView(tok)
        AlertDialog.Builder(this)
            .setTitle(R.string.settings)
            .setView(box)
            .setNeutralButton(R.string.paste) { _, _ -> pasteFromClipboard() }
            .setPositiveButton(R.string.save) { _, _ ->
                prefs.edit()
                    .putString("url", url.text.toString())
                    .putString("token", tok.text.toString())
                    .apply()
                checkHealth()
            }
            .show()
    }

    private fun open(path: String): HttpURLConnection {
        val conn = URL(baseUrl + path).openConnection() as HttpURLConnection
        conn.connectTimeout = 8000
        conn.readTimeout = 120000
        if (token.isNotEmpty()) conn.setRequestProperty("Authorization", "Bearer $token")
        return conn
    }

    private fun checkHealth() {
        status.text = "Checking..."
        io.execute {
            val result = try {
                val code = open("/health").responseCode
                if (code == 200) "Connected" else "Server answered HTTP $code"
            } catch (e: Exception) {
                "Unreachable: ${e.javaClass.simpleName}. Is Tailscale on?"
            }
            runOnUiThread { status.text = result }
        }
    }

    private fun send() {
        val text = input.text.toString().trim()
        if (text.isEmpty() || baseUrl.isEmpty()) return
        input.setText("")
        append("You: $text")
        history.put(JSONObject().put("role", "user").put("content", text))
        // Keep the request small: send only the most recent turns.
        val recent = JSONArray()
        for (i in maxOf(0, history.length() - 12) until history.length()) recent.put(history.get(i))
        io.execute {
            try {
                val conn = open("/v1/chat/completions")
                conn.requestMethod = "POST"
                conn.doOutput = true
                conn.setRequestProperty("Content-Type", "application/json")
                val body = JSONObject().put("messages", recent).put("stream", false)
                conn.outputStream.use { it.write(body.toString().toByteArray()) }
                val stream = if (conn.responseCode < 400) conn.inputStream else conn.errorStream
                val raw = stream.bufferedReader().use { it.readText() }
                if (conn.responseCode >= 400) {
                    append("Error ${conn.responseCode}: $raw")
                    return@execute
                }
                val reply = JSONObject(raw).getJSONArray("choices")
                    .getJSONObject(0).getJSONObject("message").getString("content")
                history.put(JSONObject().put("role", "assistant").put("content", reply))
                append("Jarvis: $reply")
            } catch (e: Exception) {
                append("Failed: ${e.message}")
            }
        }
    }
}
