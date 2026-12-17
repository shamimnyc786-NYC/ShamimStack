package dev.jarvisremote

import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.widget.Button
import android.widget.EditText
import android.widget.ScrollView
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.MalformedURLException
import java.net.UnknownHostException
import java.net.URL
import java.util.concurrent.Executors

/**
 * Minimal chat client for an OpenAI-compatible endpoint (the Jarvis proxy),
 * reached over Tailscale. The server URL is typed, pasted, or delivered by a
 * jarvisremote://connect?url=... link, and is stored on the device only.
 */
class MainActivity : AppCompatActivity() {
    private val io = Executors.newSingleThreadExecutor()
    private val history = JSONArray()

    private lateinit var log: TextView
    private lateinit var status: TextView
    private lateinit var input: EditText
    private lateinit var urlInput: EditText
    private lateinit var scroll: ScrollView

    private val prefs get() = getSharedPreferences("jarvis", Context.MODE_PRIVATE)
    private val token get() = prefs.getString("token", "")!!.trim()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        log = findViewById(R.id.log)
        status = findViewById(R.id.status)
        input = findViewById(R.id.input)
        urlInput = findViewById(R.id.urlInput)
        scroll = findViewById(R.id.scroll)

        intent?.data?.let { applyLink(it.toString()) }
        urlInput.setText(prefs.getString("url", ""))

        findViewById<Button>(R.id.connectButton).setOnClickListener { connect() }
        findViewById<Button>(R.id.pasteButton).setOnClickListener { pasteFromClipboard() }
        findViewById<Button>(R.id.sendButton).setOnClickListener { send() }

        if (urlInput.text.isNotEmpty()) connect()
        else status.text = "Paste the address from tailscale serve status, then tap Connect"
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        if (intent.data?.let { applyLink(it.toString()) } == true) {
            urlInput.setText(prefs.getString("url", ""))
            connect()
        }
    }

    override fun onDestroy() {
        io.shutdownNow()
        super.onDestroy()
    }

    /** Trim spaces, drop a trailing slash, and add https:// if it is missing. */
    private fun normalizeUrl(raw: String): String {
        var u = raw.replace("\\s".toRegex(), "").trimEnd('/')
        if (u.isEmpty()) return u
        if (!u.startsWith("http://") && !u.startsWith("https://")) u = "https://$u"
        return u
    }

    /**
     * Accepts a jarvisremote://connect?url=...&token=... link or a plain URL.
     * Returns true if it stored a server address.
     */
    private fun applyLink(text: String): Boolean {
        val t = text.trim()
        val uri = Uri.parse(t)
        val isLink = uri.scheme == "jarvisremote"
        val raw = when {
            isLink -> uri.getQueryParameter("url")
            t.startsWith("https://") || t.startsWith("http://") -> t
            else -> null
        } ?: return false
        val tok = if (isLink) uri.getQueryParameter("token") ?: "" else token
        prefs.edit().putString("url", normalizeUrl(raw)).putString("token", tok).apply()
        return true
    }

    private fun pasteFromClipboard() {
        val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        val text = cm.primaryClip?.getItemAt(0)?.text?.toString().orEmpty()
        if (applyLink(text)) {
            urlInput.setText(prefs.getString("url", ""))
            connect()
        } else {
            status.text = "Clipboard has no address"
        }
    }

    private fun connect() {
        val url = normalizeUrl(urlInput.text.toString())
        urlInput.setText(url)
        prefs.edit().putString("url", url).apply()
        checkHealth(url)
    }

    private fun open(base: String, path: String): HttpURLConnection {
        val conn = URL(base + path).openConnection() as HttpURLConnection
        conn.connectTimeout = 8000
        conn.readTimeout = 120000
        if (token.isNotEmpty()) conn.setRequestProperty("Authorization", "Bearer $token")
        return conn
    }

    private fun describe(e: Exception): String = when (e) {
        is MalformedURLException -> "That is not a valid address. Use the full https:// URL."
        is UnknownHostException -> "Cannot find that host. Is Tailscale on and connected?"
        else -> "Unreachable: ${e.javaClass.simpleName}. Is Tailscale on?"
    }

    private fun append(text: String) {
        runOnUiThread {
            log.append(text + "\n\n")
            scroll.post { scroll.fullScroll(ScrollView.FOCUS_DOWN) }
        }
    }

    private fun checkHealth(base: String) {
        if (base.isEmpty()) {
            status.text = "Enter the server address first"
            return
        }
        status.text = "Checking..."
        io.execute {
            val result = try {
                val code = open(base, "/health").responseCode
                if (code == 200) "Connected" else "Server answered HTTP $code"
            } catch (e: Exception) {
                describe(e)
            }
            runOnUiThread { status.text = result }
        }
    }

    private fun send() {
        val text = input.text.toString().trim()
        val base = normalizeUrl(urlInput.text.toString())
        if (text.isEmpty() || base.isEmpty()) return
        input.setText("")
        append("You: $text")
        history.put(JSONObject().put("role", "user").put("content", text))
        // Keep the request small: send only the most recent turns.
        val recent = JSONArray()
        for (i in maxOf(0, history.length() - 12) until history.length()) recent.put(history.get(i))
        io.execute {
            try {
                val conn = open(base, "/v1/chat/completions")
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
                append("Failed: ${describe(e)}")
            }
        }
    }
}
