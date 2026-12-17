# Jarvis Remote (Android)

A small chat app that talks to the Jarvis proxy (`proxy_1339.py`, an
OpenAI-compatible endpoint in front of Ollama) from your phone over Tailscale.

## 1. Expose the proxy to your tailnet only

The proxy listens on 127.0.0.1 only, which is safe. Publish it privately with
Tailscale Serve, on the machine that runs it:

    tailscale serve --bg --https=443 http://127.0.0.1:1339

Tailscale Serve is reachable only from devices on your tailnet. Do not use
`tailscale funnel`, which would publish it to the internet. Your URL is shown
by `tailscale serve status` (https://<machine>.<tailnet>.ts.net).

The proxy has no authentication of its own, so only your own tailnet devices
can reach it. Do not share the node or expose it elsewhere.

## 2. Build

Open the `android/` folder in Android Studio and run, or from a terminal:

    gradlew.bat assembleDebug

The APK is at `app/build/outputs/apk/debug/app-debug.apk`. Copy it to the phone
(or use `adb install`) and allow installs from that source.

## 3. Use

Install Tailscale on the phone and sign in to the same account. Open the app,
tap Settings, enter the Serve URL, and save. The status line shows Connected
when `/health` answers.

## Easy connection

On the PC that runs Jarvis, run once:

    pwsh scripts/Start-JarvisRemote.ps1 -Install

This starts the proxy and publishes it to your tailnet at every Windows login.
Run it once without `-Install` to print the Server URL and copy a one-tap link
(`jarvisremote://connect?url=...`) to the clipboard. Send that link to your
phone and tap it, and the app fills in the address and connects. In the app you
can also tap Settings, then Paste link, if the link is on the phone's clipboard.
Remove the login start with `-Uninstall`.
