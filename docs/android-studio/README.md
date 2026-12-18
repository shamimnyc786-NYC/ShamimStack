# Android Studio agent setup

Android Studio keeps two separate lists under Settings, Tools, AI:

- **Agents** (the JSON tab, or "Add via JSON...") registers agent programs that
  speak the Agent Client Protocol (ACP). Use `acp-agents.example.json`.
- **MCP Servers** registers tools that any agent can call. Use
  `mcp-servers.example.json`. This is where the ShamimStack bridge goes.

Copy a template, replace every `<PLACEHOLDER>` with a value from your own
machine, and paste it into the matching JSON. Keep the filled-in copy out of
git. Never put API keys in these files: the bridge needs none, and the agent
signs in on its own.

The bridge exposes read-only status tools: `android_project_status`,
`heretic_lab_status`, `ollama_models`, `freellmapi_health`,
`adb_and_tailscale_check` and `rclone_backups_dry_run`. A tool whose
`SHAMIMSTACK_*` variable is unset reports which variable to set.

The Python used in `command` needs the `mcp` and `httpx` packages installed.
