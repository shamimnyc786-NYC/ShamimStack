"""Mobile web client for JARVIS, served inline by hud_engine.py.

The page is delivered from the same origin as the /ask endpoint, so the phone
talks to JARVIS over plain same-origin HTTP with no CORS or mixed-content
problems. Point a phone on the tailnet at http://<tailscale-ip>:8771/m and use
"Add to Home Screen" for an app-like launcher.

Everything here is a plain in-memory string: no extra files, no network assets,
no absolute or machine-specific paths. Keep it ASCII only (project hygiene
forbids em-dashes and en-dashes in tracked files).
"""

import base64

# Simple "J" monogram used for the home-screen icon and favicon.
ICON_SVG = (
    "<svg xmlns='http://www.w3.org/2000/svg' width='512' height='512' "
    "viewBox='0 0 512 512'>"
    "<rect width='512' height='512' rx='96' fill='#0d1117'/>"
    "<rect x='24' y='24' width='464' height='464' rx='76' fill='none' "
    "stroke='#1f6feb' stroke-width='10'/>"
    "<text x='256' y='342' font-family='Segoe UI, Arial, sans-serif' "
    "font-size='300' font-weight='700' fill='#58a6ff' text-anchor='middle'>J</text>"
    "</svg>"
)

_ICON_DATA_URI = "data:image/svg+xml;base64," + base64.b64encode(
    ICON_SVG.encode("utf-8")
).decode("ascii")

MANIFEST_JSON = (
    "{"
    '"name":"JARVIS",'
    '"short_name":"JARVIS",'
    '"description":"Send prompts to the JARVIS desktop assistant over Tailscale.",'
    '"start_url":"/m",'
    '"scope":"/",'
    '"display":"standalone",'
    '"background_color":"#0d1117",'
    '"theme_color":"#0d1117",'
    '"orientation":"portrait-primary",'
    '"icons":['
    '{"src":"' + _ICON_DATA_URI + '","sizes":"512x512","type":"image/svg+xml","purpose":"any maskable"}'
    "]"
    "}"
)

SERVICE_WORKER_JS = """
// Minimal shell cache. Registers only in a secure context (HTTPS or the
// tailnet HTTPS name from `tailscale serve`); plain http over Tailscale skips
// it, and the app still works as a normal page.
const CACHE = 'jarvis-shell-v1';
const SHELL = ['/m', '/manifest.webmanifest'];
self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});
self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  // Never cache the live assistant endpoints.
  if (e.request.method !== 'GET' || url.pathname === '/ask' || url.pathname === '/health') {
    return;
  }
  e.respondWith(
    caches.match(e.request).then((hit) => hit || fetch(e.request))
  );
});
"""

MOBILE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover, maximum-scale=1">
<meta name="theme-color" content="#0d1117">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="JARVIS">
<title>JARVIS</title>
<link rel="manifest" href="/manifest.webmanifest">
<link rel="icon" href="__ICON__">
<link rel="apple-touch-icon" href="__ICON__">
<style>
  :root {
    --bg: #0d1117; --panel: #161b22; --panel2: #10223a; --border: #30363d;
    --text: #e6edf3; --muted: #8b949e; --accent: #58a6ff; --accent-strong: #1f6feb;
    --ok: #3fb950; --bad: #f85149; --warn: #d29922; --you: #1f6feb;
  }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  html, body { height: 100%; margin: 0; }
  body {
    background: var(--bg); color: var(--text); overflow: hidden;
    font-family: -apple-system, "Segoe UI", Roboto, system-ui, sans-serif;
    display: flex; flex-direction: column;
    padding: env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left);
  }
  header {
    display: flex; align-items: center; gap: 10px;
    padding: 12px 14px; background: var(--panel);
    border-bottom: 1px solid var(--border); flex: none;
  }
  .brand { font-weight: 700; letter-spacing: .5px; color: var(--accent); font-size: 17px; }
  .host { font-family: Consolas, ui-monospace, monospace; font-size: 11px; color: var(--muted); margin-left: auto; }
  .dot { width: 9px; height: 9px; border-radius: 50%; background: var(--muted); flex: none; }
  .dot.ok { background: var(--ok); box-shadow: 0 0 6px var(--ok); }
  .dot.bad { background: var(--bad); }
  .dot.wait { background: var(--warn); }

  #log { flex: 1; overflow-y: auto; padding: 14px; display: flex; flex-direction: column; gap: 10px; }
  .msg { max-width: 86%; padding: 10px 12px; border-radius: 14px; line-height: 1.45;
         white-space: pre-wrap; word-wrap: break-word; font-size: 15px; }
  .me { align-self: flex-end; background: var(--you); color: #fff; border-bottom-right-radius: 4px; }
  .jarvis { align-self: flex-start; background: var(--panel2); border: 1px solid var(--border);
            color: var(--text); border-bottom-left-radius: 4px; }
  .err { align-self: flex-start; background: #25171c; border: 1px solid var(--bad); color: #ffb4ab; }
  .meta { font-size: 10px; color: var(--muted); margin: -4px 2px 0; }
  .me + .meta { align-self: flex-end; }
  .thinking { align-self: flex-start; color: var(--muted); font-style: italic; font-size: 14px; }
  .empty { margin: auto; text-align: center; color: var(--muted); font-size: 14px; padding: 24px; }
  .empty b { color: var(--text); }

  footer { flex: none; padding: 10px; background: var(--panel); border-top: 1px solid var(--border); }
  .row { display: flex; gap: 8px; align-items: flex-end; }
  textarea {
    flex: 1; resize: none; max-height: 140px; min-height: 44px;
    background: #0b0f14; color: var(--text); border: 1px solid var(--border);
    border-radius: 12px; padding: 11px 12px; font-size: 16px; font-family: inherit; outline: none;
  }
  textarea:focus { border-color: var(--accent-strong); }
  button {
    flex: none; height: 44px; min-width: 64px; padding: 0 16px; border: 0; border-radius: 12px;
    background: var(--accent-strong); color: #fff; font-size: 15px; font-weight: 600;
  }
  button:disabled { opacity: .45; }
  .tools { display: flex; gap: 14px; margin: 8px 2px 0; }
  .tools a { color: var(--muted); font-size: 12px; text-decoration: none; }
</style>
</head>
<body>
<header>
  <span class="dot wait" id="dot"></span>
  <span class="brand">JARVIS</span>
  <span class="host" id="host"></span>
</header>

<div id="log">
  <div class="empty" id="empty">
    Connected to <b id="emptyhost"></b>.<br>Type a prompt below to ask <b>JARVIS</b>.
  </div>
</div>

<footer>
  <div class="row">
    <textarea id="box" rows="1" placeholder="Ask JARVIS..." autocomplete="off" autocapitalize="sentences"></textarea>
    <button id="send">Send</button>
  </div>
  <div class="tools">
    <a href="#" id="clear">Clear</a>
    <a href="#" id="ping">Recheck link</a>
  </div>
</footer>

<script>
(function () {
  "use strict";
  var log = document.getElementById("log");
  var box = document.getElementById("box");
  var send = document.getElementById("send");
  var dot = document.getElementById("dot");
  var hostEl = document.getElementById("host");
  var emptyHost = document.getElementById("emptyhost");
  var emptyEl = document.getElementById("empty");
  var busy = false;

  hostEl.textContent = location.host;
  emptyHost.textContent = location.host;

  function now() {
    var d = new Date();
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }
  function scroll() { log.scrollTop = log.scrollHeight; }

  function dropEmpty() { if (emptyEl && emptyEl.parentNode) { emptyEl.parentNode.removeChild(emptyEl); emptyEl = null; } }

  function bubble(cls, text, stamp) {
    dropEmpty();
    var b = document.createElement("div");
    b.className = "msg " + cls;
    b.textContent = text;
    log.appendChild(b);
    if (stamp) {
      var m = document.createElement("div");
      m.className = "meta";
      m.textContent = stamp;
      log.appendChild(m);
    }
    scroll();
    return b;
  }

  function setStatus(state) {
    dot.className = "dot " + state;
  }

  function health() {
    setStatus("wait");
    fetch("/health", { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : Promise.reject(); })
      .then(function (j) { setStatus(j && j.ok ? "ok" : "bad"); })
      .catch(function () { setStatus("bad"); });
  }

  function autosize() {
    box.style.height = "auto";
    box.style.height = Math.min(box.scrollHeight, 140) + "px";
  }

  function ask() {
    var prompt = box.value.trim();
    if (!prompt || busy) { return; }
    busy = true;
    send.disabled = true;
    bubble("me", prompt, now());
    box.value = "";
    autosize();

    var thinking = document.createElement("div");
    thinking.className = "thinking";
    thinking.textContent = "JARVIS is thinking...";
    log.appendChild(thinking);
    scroll();

    var ctrl = new AbortController();
    var timer = setTimeout(function () { ctrl.abort(); }, 185000);

    fetch("/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt: prompt }),
      signal: ctrl.signal,
      cache: "no-store"
    })
      .then(function (r) {
        if (!r.ok) { return Promise.reject(new Error("HTTP " + r.status)); }
        return r.json();
      })
      .then(function (j) {
        var reply = (j && (j.reply || j.message)) || "(empty reply)";
        bubble("jarvis", String(reply), now());
        setStatus("ok");
      })
      .catch(function (e) {
        var why = e && e.name === "AbortError"
          ? "Timed out after 185s waiting for JARVIS."
          : "Could not reach JARVIS (" + (e && e.message ? e.message : "network error") +
            "). Check the desktop is up and your phone is on the tailnet.";
        bubble("err", why, now());
        setStatus("bad");
      })
      .then(function () {
        clearTimeout(timer);
        if (thinking.parentNode) { thinking.parentNode.removeChild(thinking); }
        busy = false;
        send.disabled = false;
        box.focus();
      });
  }

  send.addEventListener("click", ask);
  box.addEventListener("input", autosize);
  // Enter sends when a hardware keyboard is used; Shift+Enter always newlines.
  box.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      ask();
    }
  });
  document.getElementById("clear").addEventListener("click", function (e) {
    e.preventDefault();
    var msgs = log.querySelectorAll(".msg, .meta, .thinking");
    for (var i = 0; i < msgs.length; i++) { msgs[i].remove(); }
  });
  document.getElementById("ping").addEventListener("click", function (e) {
    e.preventDefault();
    health();
  });

  // A service worker needs a secure context; plain http over Tailscale is not
  // one, so this is best-effort and silent when unavailable.
  if ("serviceWorker" in navigator && window.isSecureContext) {
    navigator.serviceWorker.register("/sw.js").catch(function () {});
  }

  health();
  setInterval(health, 20000);
  autosize();
})();
</script>
</body>
</html>
""".replace("__ICON__", _ICON_DATA_URI)
