package com.shamimstack.workstation

import android.content.Context

/** Where JARVIS lives on the tailnet. Stored on-device only; nothing is baked into the APK. */
class Settings(context: Context) {
    private val prefs = context.getSharedPreferences("jarvis", Context.MODE_PRIVATE)

    var host: String
        get() = prefs.getString("host", "") ?: ""
        set(v) = prefs.edit().putString("host", v.trim()).apply()

    var port: Int
        get() = prefs.getInt("port", 8771)
        set(v) = prefs.edit().putInt("port", v).apply()
}
