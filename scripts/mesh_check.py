#!/usr/bin/env python3
"""Check that your devices can reach each other over Tailscale.

Usage:   python scripts/mesh_check.py [--port 11434] [peer ...]

Peers are Tailscale device names (MagicDNS) or 100.x addresses. If none are
given, every online peer from `tailscale status --json` is checked. Nothing is
hardcoded: device names and addresses come from your own tailnet.

For each peer it prints whether the host answers a TCP connect on --port
(11434 is the default Ollama port; use 22 to test SSH).
"""

from __future__ import annotations

import argparse
import json
import shutil
import socket
import subprocess
import sys
import time


def tailscale_peers() -> list[str]:
    exe = shutil.which("tailscale")
    if not exe:
        print("tailscale CLI not found on PATH. Install it from tailscale.com/download.")
        return []
    try:
        out = subprocess.check_output([exe, "status", "--json"], text=True, timeout=15)
    except (subprocess.SubprocessError, OSError) as exc:
        print(f"`tailscale status` failed: {exc}")
        return []
    data = json.loads(out)
    print(f"Backend state: {data.get('BackendState')}")
    me = data.get("Self", {})
    print(f"This device: {me.get('HostName')}")
    peers = []
    for peer in (data.get("Peer") or {}).values():
        online = peer.get("Online")
        print(f"  peer {peer.get('HostName')}: {'online' if online else 'offline'}")
        if online:
            peers.append(peer.get("DNSName", "").rstrip(".") or peer.get("HostName"))
    return peers


def probe(host: str, port: int) -> str:
    start = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=3):
            return f"open  ({(time.perf_counter() - start) * 1000:.0f} ms)"
    except OSError as exc:
        return f"closed ({exc})"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=11434)
    parser.add_argument("peers", nargs="*")
    args = parser.parse_args()

    peers = args.peers or tailscale_peers()
    if not peers:
        print("No peers to check.")
        return 1
    for host in peers:
        print(f"{host}:{args.port} -> {probe(host, args.port)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
