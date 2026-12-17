package com.shamimstack.workstation

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private val Bg = Color(0xFF0D1117)
private val Panel = Color(0xFF161B22)
private val Accent = Color(0xFF1F6FEB)
private val JarvisBubble = Color(0xFF10223A)
private val ErrBubble = Color(0xFF25171C)

private enum class Who { Me, Jarvis, Error }
private data class Msg(val who: Who, val text: String)

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val settings = Settings(this)
        setContent {
            MaterialTheme(colorScheme = darkColorScheme(primary = Accent, background = Bg, surface = Panel)) {
                App(settings)
            }
        }
    }
}

@Composable
private fun App(settings: Settings) {
    var host by remember { mutableStateOf(settings.host) }
    var port by remember { mutableStateOf(settings.port) }
    var showSettings by remember { mutableStateOf(host.isBlank()) }

    if (showSettings) {
        SettingsScreen(host, port) { h, p ->
            settings.host = h
            settings.port = p
            host = h.trim()
            port = p
            showSettings = false
        }
    } else {
        ChatScreen(host, port) { showSettings = true }
    }
}

@Composable
private fun SettingsScreen(host: String, port: Int, onSave: (String, Int) -> Unit) {
    var h by remember { mutableStateOf(host) }
    var p by remember { mutableStateOf(port.toString()) }
    Column(
        Modifier.fillMaxSize().background(Bg).statusBarsPadding().padding(20.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        Text("Shamim's Workstation Portable", color = Color.White, style = MaterialTheme.typography.titleLarge)
        Text(
            "Enter your desktop's Tailscale IP (100.x.y.z) or MagicDNS name. " +
                "Phone and desktop must both be signed in to Tailscale.",
            color = Color(0xFF8B949E),
        )
        OutlinedTextField(h, { h = it }, label = { Text("Desktop host") }, singleLine = true, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(p, { p = it.filter(Char::isDigit) }, label = { Text("Port") }, singleLine = true, modifier = Modifier.fillMaxWidth())
        Button(
            onClick = { onSave(h, p.toIntOrNull() ?: 8771) },
            enabled = h.isNotBlank(),
            modifier = Modifier.fillMaxWidth(),
        ) { Text("Save and connect") }
    }
}

@Composable
private fun ChatScreen(host: String, port: Int, onSettings: () -> Unit) {
    val client = remember(host, port) { JarvisClient(host, port) }
    val msgs = remember { mutableStateListOf<Msg>() }
    var input by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var online by remember { mutableStateOf<Boolean?>(null) }
    val scope = rememberCoroutineScope()
    val listState = rememberLazyListState()

    LaunchedEffect(client) {
        while (true) {
            online = client.health()
            delay(20_000)
        }
    }
    LaunchedEffect(msgs.size) { if (msgs.isNotEmpty()) listState.animateScrollToItem(msgs.lastIndex) }

    fun send() {
        val prompt = input.trim()
        if (prompt.isEmpty() || busy) return
        input = ""
        msgs += Msg(Who.Me, prompt)
        busy = true
        scope.launch {
            try {
                msgs += Msg(Who.Jarvis, client.ask(prompt))
                online = true
            } catch (e: Exception) {
                msgs += Msg(Who.Error, "Could not reach JARVIS at $host:$port (${e.message ?: "network error"}). " +
                    "Check the desktop is on and both devices are on Tailscale.")
                online = false
            } finally {
                busy = false
            }
        }
    }

    Column(Modifier.fillMaxSize().background(Bg).statusBarsPadding().imePadding()) {
        Row(
            Modifier.fillMaxWidth().background(Panel).padding(horizontal = 14.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Box(
                Modifier.size(10.dp).background(
                    when (online) { true -> Color(0xFF3FB950); false -> Color(0xFFF85149); null -> Color(0xFFD29922) },
                    CircleShape,
                ),
            )
            Text("JARVIS", color = Color(0xFF58A6FF), style = MaterialTheme.typography.titleMedium)
            Text("$host:$port", color = Color(0xFF8B949E), style = MaterialTheme.typography.labelSmall, modifier = Modifier.weight(1f))
            TextButton(onClick = onSettings) { Text("Settings") }
        }

        LazyColumn(
            state = listState,
            modifier = Modifier.weight(1f).fillMaxWidth().padding(horizontal = 12.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            items(msgs) { m ->
                val mine = m.who == Who.Me
                Box(Modifier.fillMaxWidth(), contentAlignment = if (mine) Alignment.CenterEnd else Alignment.CenterStart) {
                    Text(
                        m.text,
                        color = if (m.who == Who.Error) Color(0xFFFFB4AB) else Color.White,
                        modifier = Modifier
                            .widthIn(max = 300.dp)
                            .background(
                                when (m.who) { Who.Me -> Accent; Who.Jarvis -> JarvisBubble; Who.Error -> ErrBubble },
                                RoundedCornerShape(14.dp),
                            )
                            .padding(horizontal = 12.dp, vertical = 9.dp),
                    )
                }
            }
            if (busy) item { Text("JARVIS is thinking...", color = Color(0xFF8B949E)) }
        }

        Row(
            Modifier.fillMaxWidth().background(Panel).padding(10.dp),
            verticalAlignment = Alignment.Bottom,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            OutlinedTextField(
                input, { input = it },
                placeholder = { Text("Ask JARVIS...") },
                modifier = Modifier.weight(1f),
                maxLines = 5,
            )
            Button(onClick = ::send, enabled = !busy && input.isNotBlank()) { Text("Send") }
        }
    }
}
