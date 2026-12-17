package com.shamimstack.workstation

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/** Talks to hud_engine.py: POST /ask {"prompt"} -> {"reply"}, GET /health -> {"ok":true}. */
class JarvisClient(private val host: String, private val port: Int) {

    private fun url(path: String) = URL("http://$host:$port$path")

    suspend fun health(): Boolean = withContext(Dispatchers.IO) {
        try {
            val c = url("/health").openConnection() as HttpURLConnection
            c.connectTimeout = 4000
            c.readTimeout = 4000
            try {
                c.responseCode == 200 && JSONObject(c.inputStream.bufferedReader().readText()).optBoolean("ok")
            } finally {
                c.disconnect()
            }
        } catch (e: Exception) {
            false
        }
    }

    /** Returns JARVIS's reply, or throws with a readable message. */
    suspend fun ask(prompt: String): String = withContext(Dispatchers.IO) {
        val c = url("/ask").openConnection() as HttpURLConnection
        try {
            c.requestMethod = "POST"
            c.connectTimeout = 8000
            c.readTimeout = 185_000 // local models can be slow on a cold load
            c.doOutput = true
            c.setRequestProperty("Content-Type", "application/json; charset=utf-8")
            val body = JSONObject().put("prompt", prompt).toString().toByteArray(Charsets.UTF_8)
            c.outputStream.use { it.write(body) }
            val code = c.responseCode
            if (code != 200) error("HTTP $code")
            val text = c.inputStream.bufferedReader().readText()
            JSONObject(text).optString("reply", "(empty reply)")
        } finally {
            c.disconnect()
        }
    }
}
