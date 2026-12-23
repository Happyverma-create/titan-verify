"""McCarthy V15 HyperDive sidebar service. Starts no capture until explicitly requested."""

from __future__ import annotations

import hmac
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
HOME = Path.home() / ".hyperdive"
TOKEN_PATH = HOME / "launcher_token"
HOST, PORT = "127.0.0.1", 8769
GUI = ROOT / "hyperdive_cu" / "hyperdive_gui.py"


def _load_or_create_token():
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    if TOKEN_PATH.is_symlink() or HOME.is_symlink():
        raise ValueError("Unexpected launcher path")
    try:
        with os.fdopen(os.open(TOKEN_PATH, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write(secrets.token_urlsafe(36))
    except FileExistsError:
        pass
    if os.name != "nt":
        TOKEN_PATH.chmod(0o600)
    value = TOKEN_PATH.read_text().strip()
    if not (32 <= len(value) <= 128 and all(c.isascii() and (c.isalnum() or c in "_-") for c in value)):
        raise ValueError("Invalid launcher token")
    return value


def _origin_ok(origin):
    if origin in ("", "null", "file://", "vscode-file://vscode-app"):
        return True
    try:
        u = urlsplit(origin)
        return (
            u.scheme in ("http", "https")
            and u.hostname in (HOST, "localhost")
            and not (u.username or u.password or u.path or u.query or u.fragment)
            and u.port is not None
        )
    except ValueError:
        return False


class Session:
    """Only focus and stop processes launched by this launcher."""

    def __init__(self):
        self.proc = None
        self.lock = threading.Lock()

    def status(self):
        running = self.proc is not None and self.proc.poll() is None
        try:
            mode = json.loads((HOME / "cursor_mode.json").read_text(encoding="utf8")).get("mode")
        except (OSError, ValueError, AttributeError):
            mode = None
        return dict(
            ok=True,
            running=running,
            pid=self.proc.pid if self.proc is not None and running else None,
            cursor_mode="purecursor" if mode == "purecursor" else "default",
        )

    def focus(self):
        if self.proc is None:
            return False
        if os.name == "nt":
            sys.path.insert(0, str(GUI.parent))
            try:
                from hyperdive_platform import WIN

                for w in WIN.windows(set(), True, 512):
                    if w["pid"] == self.proc.pid:
                        return WIN.control(int(w["dec_id"]), "focus")
            finally:
                sys.path.pop(0)
        elif shutil.which("xdotool"):
            return not subprocess.run(
                ["xdotool", "search", "--pid", str(self.proc.pid), "windowactivate"], timeout=2, check=False
            ).returncode
        return False

    def handle(self, route, data):
        with self.lock:
            if route == "/status":
                return self.status()
            if self.proc is not None and self.status()["running"]:
                if route == "/stop" or data.get("restart") is True:
                    self.proc.terminate()
                    self.proc.wait(timeout=4)
                else:
                    return dict(self.status(), focused=self.focus())
            if route == "/launch":
                args = [sys.executable, str(GUI)]
                if data.get("start") is True:
                    args.append("--start")
                self.proc = subprocess.Popen(
                    args, cwd=GUI.parent, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )
            return self.status()


def make_server(token, host=HOST, port=PORT):
    if host != HOST or not token:
        raise ValueError("Loopback and token required")
    session = Session()

    class Handler(BaseHTTPRequestHandler):
        server: ThreadingHTTPServer

        def log_message(self, *args):
            pass

        def setup(self):
            super().setup()
            self.connection.settimeout(4)

        def reply(self, code, data):
            payload = json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            origin = self.headers.get("Origin", "")
            if origin and _origin_ok(origin):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Access-Control-Allow-Headers", "Content-Type, X-HyperDive-Token")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.end_headers()
            self.wfile.write(payload)

        def request_api(self):
            host_ok = self.headers.get("Host") == f"{HOST}:{self.server.server_port}"
            if not host_ok or not _origin_ok(self.headers.get("Origin", "")):
                return self.reply(403, {"ok": False})
            if self.command == "OPTIONS":
                return self.reply(200, {})
            if not hmac.compare_digest(self.headers.get("X-HyperDive-Token", "").encode(), token.encode()):
                return self.reply(403, {"ok": False})
            if (self.command, self.path) not in (("GET", "/status"), ("POST", "/launch"), ("POST", "/stop")):
                return self.reply(404, {"ok": False})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 <= size <= 1024:
                    raise ValueError
                data = json.loads(self.rfile.read(size) or b"{}")
                if not isinstance(data, dict) or any(
                    k not in ("start", "restart") or type(v) is not bool for k, v in data.items()
                ):
                    raise ValueError
                return self.reply(200, session.handle(self.path, data))
            except ValueError:
                return self.reply(400, {"ok": False})
            except (OSError, subprocess.SubprocessError):
                return self.reply(503, {"ok": False, "error": "Open HyperDive manually to check your installation."})

        do_GET = do_POST = do_OPTIONS = request_api

    return ThreadingHTTPServer((host, port), Handler)


if __name__ == "__main__":
    with make_server(_load_or_create_token()) as server:
        server.serve_forever()
