# Shamim's Workstation Portable

Native Android app (Kotlin + Jetpack Compose) that sends prompts to the JARVIS
desktop assistant over Tailscale. Built for a Galaxy S22 (minSdk 26, targetSdk 34).

## Open and build

1. Android Studio (Koala or newer): File > Open > this folder. Let Gradle sync
   (Studio creates `local.properties` with your SDK path; it is git-ignored).
2. Plug in the S22 (USB debugging on) or use wireless debugging, then Run.
3. Or build an APK: Build > Build Bundle(s) / APK(s) > Build APK(s). The debug
   APK lands in `app/build/outputs/apk/debug/`.

## Desktop side

JARVIS (`hud_engine.py`) now binds to the machine's Tailscale IPv4 automatically
when Tailscale is up (falls back to loopback otherwise). Override with the
`JARVIS_BIND_HOST` environment variable. Restart `hud_engine.py` after pulling.

On the phone: install Tailscale, sign in to the same tailnet, open the app, and
enter the desktop's Tailscale IP (`tailscale ip -4` on the desktop) or MagicDNS
name. Port defaults to 8771. Nothing host-specific is stored in the APK.

## Where to tweak

| File | What |
|------|------|
| `app/src/main/java/com/shamimstack/workstation/MainActivity.kt` | UI (Compose) |
| `.../JarvisClient.kt` | HTTP calls to `/ask` and `/health` |
| `.../Settings.kt` | Saved host and port |
| `app/src/main/res/xml/network_security_config.xml` | Cleartext policy |
| `app/build.gradle.kts` | App id, versions, dependencies |

Traffic is plain HTTP, but Tailscale encrypts it end to end.

A browser-only alternative needs no install: open `http://<tailscale-ip>:8771/m`
on the phone and use "Add to Home Screen".
