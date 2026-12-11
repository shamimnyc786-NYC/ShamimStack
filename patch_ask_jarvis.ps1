$pyCode = Get-Content 'C:\Users\Shamim\ShamimStack\hud_engine.py' -Raw
$pattern = '(?ms)^    def ask_jarvis\(self, prompt: str\) -> str:.*?(?=^    def |\nclass |\nif __name__)'
$newAskMethod = @'
    def ask_jarvis(self, prompt: str) -> str:
        editor_ctx = get_active_editor_context()
        with self.lock:
            state_copy = dict(self.state) if hasattr(self, 'state') and self.state else {}
        state_copy['foreground_process'] = editor_ctx.get('foreground_process', 'unknown')
        state_copy['foreground_title'] = editor_ctx.get('foreground_title', '')
        state_copy['recent_workspace_file'] = editor_ctx.get('recent_workspace_file', 'none')
        snap = json.dumps(state_copy)

        system_prompt = (
            "You are JARVIS on Shamim's ThinkPad P16s Gen 2 workstation, powered by "
            "heretic-qwen3-4b:latest via Ollama.\n"
            "Rules:\n"
            "1. Answer directly, concisely, and in the exact format requested.\n"
            "2. Treat the live context below as ground truth; never claim foreground_process, "
            "foreground_title, or recent_workspace_file are missing when values are present.\n"
            "3. Never fabricate metrics, ports, or file paths.\n\n"
            f"[Active Window: foreground_process={state_copy['foreground_process']} | "
            f"foreground_title={state_copy['foreground_title']} | "
            f"recent_workspace_file={state_copy['recent_workspace_file']}]\n"
            f"Workstation Telemetry: {snap}"
        )

        payload = json.dumps({
            'model': 'heretic-qwen3-4b:latest',
            'messages': [
                {'role': 'system', 'content': system_prompt},
                {'role': 'user', 'content': prompt},
            ],
            'stream': False,
        }).encode('utf-8')

        req = urllib.request.Request(
            'http://127.0.0.1:11434/api/chat',
            data=payload,
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        try:
            with urllib.request.urlopen(req, timeout=90.0) as resp:
                data = json.loads(resp.read().decode('utf-8'))
                return data.get('message', {}).get('content', '').strip()
        except Exception as e:
            return f'Jarvis query failed (Ollama): {e}'
'@
$updatedPy = [regex]::Replace($pyCode, $pattern, ($newAskMethod + "`r`n`r`n"))
Set-Content -LiteralPath 'C:\Users\Shamim\ShamimStack\hud_engine.py' -Value $updatedPy -Encoding UTF8
