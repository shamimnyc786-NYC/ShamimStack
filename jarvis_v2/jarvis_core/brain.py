from __future__ import annotations
import json
import urllib.request
from typing import Any

from . import config, telemetry
from .acp_client import OpenCodeACPClient

class JarvisBrain:
    def __init__(self) -> None:
        self.acp = OpenCodeACPClient(cwd=config.STACK_DIR)

    def _ask_freellmapi(self, prompt: str, brief: dict[str, Any]) -> dict[str, Any]:
        hdr = {"Content-Type": "application/json"}
        key = config.get_env_or_user_reg(config.FREELLMAPI_KEY_ENV)
        if key:
            hdr["Authorization"] = f"Bearer {key}"
        model_id = config.FREELLMAPI_MODEL
        payload = {
            "model": model_id,
            "messages": [
                {"role": "system", "content": config.CHIEF_OF_STAFF_PREAMBLE},
                {"role": "user", "content": f"Live telemetry:\n{json.dumps(brief)}\n\nUser request:\n{prompt}"},
            ],
            "max_tokens": 1024,
            "temperature": 0.2,
        }
        try:
            req = urllib.request.Request(
                f"{config.FREELLMAPI_BASE}/chat/completions",
                data=json.dumps(payload).encode("utf-8"),
                headers=hdr,
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            txt = ((data.get("choices") or [{}])[0].get("message") or {}).get("content", "").strip()
            if txt:
                return {
                    "ok": True,
                    "backend": f"freellmapi_3001:{model_id}",
                    "tools_used": ["live_telemetry"],
                    "reply": txt,
                }
        except Exception as exc:
            return {
                "ok": False,
                "backend": "offline_guard",
                "reply": f"FreeLLMAPI (:3001) failed ({exc}).",
                "tools_used": [],
            }
        return {"ok": False, "backend": "offline_guard", "reply": "No backend returned content.", "tools_used": []}

    def ask(self, prompt: str, reset_session: bool = False) -> dict[str, Any]:
        q = (prompt or "").strip()
        if not q:
            return {"ok": False, "backend": "input_guard", "reply": "Empty prompt received.", "tools_used": []}

        brief = telemetry.get_system_briefing()
        return self._ask_freellmapi(q, brief)
