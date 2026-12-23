"""Loopback-only Studio client. The cache contains model IDs and capabilities only."""

from __future__ import annotations

import http.client
import json
import threading
import time
from pathlib import Path


class ProviderBridge:
    def __init__(self, token=None, port=50889, clock=time.monotonic):
        self.path = token or Path.home() / ".titan-verify" / "cathy.token"
        self.port = port
        self.clock = clock
        self._lock = threading.Lock()
        self.expiry = 0.0
        self.models = []
        self.online = False
        self.catalog_size = 0

    def _request(self, route, payload=None, timeout=1.6):
        token = self.path.read_text().strip()
        if len(token) < 32:
            raise ValueError("Invalid bridge token")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            body = json.dumps(payload).encode() if payload is not None else None
            conn.request(
                "POST" if body else "GET",
                "/api/cathy/" + route,
                body,
                {"X-Cathy-Token": token, "Content-Type": "application/json"},
            )
            res = conn.getresponse()
            if res.status != 200:
                raise RuntimeError(f"McCarthy HTTP {res.status}")
            data = res.read(3_000_001)
            if len(data) > 3_000_000:
                raise ValueError("Bridge response too large")
            return json.loads(data)
        finally:
            conn.close()

    def inventory(self, force=False):
        with self._lock:
            if not force and self.clock() < self.expiry:
                return self.models
            try:
                data = self._request("providers")
                self.models = [
                    {k: r[k] for k in ("provider", "model", "capabilities")}
                    for r in data["models"]
                    if isinstance(r.get("model"), str)
                    and isinstance(r.get("provider"), str)
                    and isinstance(r.get("capabilities"), list)
                ]
                self.catalog_size = int(data["catalog_size"])
                self.online = True
            except (AttributeError, OSError, http.client.HTTPException, KeyError, TypeError, RuntimeError, ValueError):
                self.models = []
                self.online = False
            self.expiry = self.clock() + (45 if self.online else 5)
            return self.models

    def complete(self, pid, model, messages, *, thinking, tools=None, json_mode=False, max_tokens=1024, timeout_s=9.0):
        payload = dict(
            provider=pid,
            model=model,
            messages=messages,
            thinking=thinking,
            tools=tools,
            json_mode=json_mode,
            max_tokens=max_tokens,
            timeout=timeout_s,
        )
        try:
            return self._request("complete", payload, timeout_s)
        except (OSError, http.client.HTTPException) as exc:
            with self._lock:
                self.online = False
                self.expiry = 0
            raise RuntimeError("McCarthy connection timeout") from exc


def live_key():
    """Native Live SDK needs the Gemini credential in process. Never export it over HTTP."""
    import os
    import sys

    server = Path(__file__).resolve().parents[1] / "antigravity_ui"
    if server.is_dir():
        try:
            if str(server) not in sys.path:
                sys.path.insert(0, str(server))
            from orion_web_gui import read_providers_store

            row = read_providers_store().get("google_gemini")
            if row:
                return row.get("api_key") if row.get("enabled", True) and row.get("verified", False) else None
        except (ImportError, ValueError, OSError):
            pass
    return os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
