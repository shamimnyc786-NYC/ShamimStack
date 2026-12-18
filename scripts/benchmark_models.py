from __future__ import annotations

import argparse
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from rich.console import Console
from rich.table import Table

console = Console()


def pick_ollama_model(
    client: httpx.Client, ollama_url: str, requested: str | None
) -> str | None:
    if requested:
        return requested.strip()
    try:
        resp = client.get(f"{ollama_url.rstrip('/')}/api/tags")
        resp.raise_for_status()
        models = resp.json().get("models") or []
        names = [str(m.get("name") or "").strip() for m in models if m.get("name")]
        for preferred in ("heretic-gemma4-26b:latest", "heretic-gemma4-26b"):
            if preferred in names:
                return preferred
        if names:
            return names[0]
    except Exception as exc:
        console.print(f"[yellow][WARN] Could not list Ollama models: {exc}[/yellow]")
    return None


def pick_freellmapi_model(
    client: httpx.Client, base_url: str, headers: dict[str, str], requested: str | None
) -> str | None:
    if requested:
        return requested.strip()
    try:
        resp = client.get(f"{base_url.rstrip('/')}/models", headers=headers)
        resp.raise_for_status()
        data = resp.json().get("data") or []
        for item in data:
            mid = str(item.get("id") or "").strip()
            if mid and "ollama" not in mid.lower():
                return mid
        if data:
            return str(data[0].get("id") or "").strip() or None
    except Exception as exc:
        console.print(
            f"[yellow][WARN] Could not list FreeLLMAPI models: {exc}[/yellow]"
        )
    return "auto"


def bench_ollama(
    client: httpx.Client, ollama_url: str, model: str, prompt: str, max_tokens: int
) -> dict[str, Any]:
    start = time.perf_counter()
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "options": {"num_predict": max_tokens},
    }
    try:
        resp = client.post(f"{ollama_url.rstrip('/')}/api/chat", json=payload)
        resp.raise_for_status()
        elapsed = time.perf_counter() - start
        body = resp.json()
        msg_obj = body.get("message") or {}
        content = (msg_obj.get("content") or "").strip()
        if not content and msg_obj.get("thinking"):
            content = f"[thinking] {str(msg_obj.get('thinking')).strip()}"
        eval_count = int(body.get("eval_count") or 0)
        eval_ns = float(body.get("eval_duration") or 0.0)
        tok_per_sec = (
            round(eval_count / (eval_ns / 1e9), 2)
            if eval_count > 0 and eval_ns > 0
            else None
        )
        return {
            "backend": "Ollama (:11434)",
            "model": model,
            "status": "OK",
            "latency_sec": round(elapsed, 3),
            "tokens_out": eval_count or len(content.split()),
            "tok_per_sec": tok_per_sec,
            "preview": content[:140].replace("\n", " "),
        }
    except Exception as exc:
        return {
            "backend": "Ollama (:11434)",
            "model": model,
            "status": "ERR",
            "latency_sec": round(time.perf_counter() - start, 3),
            "tokens_out": 0,
            "tok_per_sec": None,
            "preview": str(exc)[:140],
        }


def bench_freellmapi(
    client: httpx.Client,
    base_url: str,
    api_key: str | None,
    model: str,
    prompt: str,
    max_tokens: int,
) -> dict[str, Any]:
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    start = time.perf_counter()
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
    }
    try:
        resp = client.post(
            f"{base_url.rstrip('/')}/chat/completions", headers=headers, json=payload
        )
        resp.raise_for_status()
        elapsed = time.perf_counter() - start
        body = resp.json()
        choices = body.get("choices") or []
        content = ""
        if choices:
            msg = choices[0].get("message") or {}
            content = str(msg.get("content") or choices[0].get("text") or "").strip()
        usage = body.get("usage") or {}
        comp_tokens = int(usage.get("completion_tokens") or 0)
        est_tokens = comp_tokens if comp_tokens > 0 else len(content.split())
        tok_per_sec = (
            round(est_tokens / elapsed, 2) if elapsed > 0 and est_tokens > 0 else None
        )
        served_model = str(body.get("model") or model)
        return {
            "backend": "FreeLLMAPI (:3001/v1)",
            "model": served_model,
            "status": "OK",
            "latency_sec": round(elapsed, 3),
            "tokens_out": est_tokens,
            "tok_per_sec": tok_per_sec,
            "preview": content[:140].replace("\n", " "),
        }
    except Exception as exc:
        return {
            "backend": "FreeLLMAPI (:3001/v1)",
            "model": model,
            "status": "ERR",
            "latency_sec": round(time.perf_counter() - start, 3),
            "tokens_out": 0,
            "tok_per_sec": None,
            "preview": str(exc)[:140],
        }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Side-by-side benchmark for Ollama :11434 and FreeLLMAPI :3001/v1"
    )
    parser.add_argument(
        "--ollama-url", default=os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    )
    parser.add_argument(
        "--freellmapi-url",
        default=os.getenv("FREELLMAPI_BASE_URL", "http://127.0.0.1:3001/v1"),
    )
    parser.add_argument("--ollama-model", default=None)
    parser.add_argument("--freellmapi-model", default=None)
    parser.add_argument("--max-tokens", type=int, default=512)
    parser.add_argument("--timeout", type=float, default=90.0)
    parser.add_argument(
        "--prompt",
        default="Summarize in 3 concise bullet points how to safely evaluate quantized local models against cloud fallback routes.",
    )
    args = parser.parse_args()

    api_key = (
        os.getenv("FREELLMAPI_API_KEY")
        or os.getenv("FREELLMAPI_KEY")
        or os.getenv("OPENAI_API_KEY")
        or ""
    ).strip() or None
    auth_headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

    with httpx.Client(timeout=args.timeout) as client:
        o_model = pick_ollama_model(client, args.ollama_url, args.ollama_model)
        f_model = pick_freellmapi_model(
            client, args.freellmapi_url, auth_headers, args.freellmapi_model
        )

        results: list[dict[str, Any]] = []
        if o_model:
            results.append(
                bench_ollama(
                    client, args.ollama_url, o_model, args.prompt, args.max_tokens
                )
            )
        else:
            results.append(
                {
                    "backend": "Ollama (:11434)",
                    "model": "none",
                    "status": "SKIP",
                    "latency_sec": 0.0,
                    "tokens_out": 0,
                    "tok_per_sec": None,
                    "preview": "No Ollama model installed or :11434 unreachable.",
                }
            )

        if f_model:
            results.append(
                bench_freellmapi(
                    client,
                    args.freellmapi_url,
                    api_key,
                    f_model,
                    args.prompt,
                    args.max_tokens,
                )
            )
        else:
            results.append(
                {
                    "backend": "FreeLLMAPI (:3001/v1)",
                    "model": "none",
                    "status": "SKIP",
                    "latency_sec": 0.0,
                    "tokens_out": 0,
                    "tok_per_sec": None,
                    "preview": "No FreeLLMAPI model available.",
                }
            )

    table = Table(title="HereticLab Side-by-Side Benchmark (:11434 vs :3001/v1)")
    table.add_column("Backend", style="cyan")
    table.add_column("Model", style="magenta")
    table.add_column("Status", style="bold")
    table.add_column("Latency (s)", justify="right")
    table.add_column("Tokens", justify="right")
    table.add_column("Tok/s", justify="right")
    table.add_column("Output Preview")

    for r in results:
        status_color = (
            "green"
            if r["status"] == "OK"
            else ("yellow" if r["status"] == "SKIP" else "red")
        )
        table.add_row(
            str(r["backend"]),
            str(r["model"]),
            f"[{status_color}]{r['status']}[/{status_color}]",
            f"{r['latency_sec']:.3f}",
            str(r["tokens_out"]),
            "-" if r["tok_per_sec"] is None else f"{r['tok_per_sec']:.2f}",
            str(r["preview"]),
        )

    console.print(table)

    runs_dir = (
        Path(os.getenv("HERETIC_LAB_DIR", str(Path.home() / "HereticLab"))) / "runs"
    )
    runs_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    report_path = runs_dir / f"bench-{stamp}.json"
    report = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "prompt": args.prompt,
        "max_tokens": args.max_tokens,
        "results": results,
    }
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    console.print(f"[green][PASS] Saved benchmark report: {report_path}[/green]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
