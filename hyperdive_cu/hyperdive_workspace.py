"""Workspace resolution, bounded local selector memory and reversible file transactions."""
from collections import deque
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import time


def active_directory(window, proc=Path("/proc"), home=None):
    home = Path(home or Path.home())
    title = window.get("title", "")
    parts = [s.strip(" *●") for s in re.split(r"\s+(?:—|–|-|\||:)\s+", title)]
    hints = []
    for part in parts:
        candidate = part[1:-1] if part.startswith("(") and part.endswith(")") else part
        match = re.search(r"(?:^|[: ])((?:~?/).+)$", candidate)
        if match:
            path = Path(match[1].replace("~/", str(home) + "/", 1))
            if path.is_dir():
                return str(path.resolve())
            if path.is_file():
                return str(path.resolve().parent)
        if part and part not in (".", ".."):
            hints.append(part.casefold())
    pid = str(window.get("pid") or "")
    queue = deque([(pid, 0)] if pid.isdigit() else [])
    visited, choices = set(), []
    while queue and len(visited) < 128:
        pid, depth = queue.popleft()
        if pid in visited:
            continue
        visited.add(pid)
        root = proc / pid
        try:
            path = (root / "cwd").resolve(strict=True)
            if path.is_dir() and path != Path("/"):
                choices.append((path, depth))
        except (OSError, RuntimeError):
            pass
        if depth >= 5:
            continue
        try:
            for thread in (root / "task").iterdir():
                try:
                    children = (thread / "children").read_text().split()
                except OSError:
                    continue
                queue.extend((child, depth + 1) for child in children if child.isdigit())
        except OSError:
            continue
    # Window title outranks the last spawned tab. VS Code puts the project after the filename.
    for hint in hints:
        for path, _ in choices:
            if path.name.casefold() == hint or str(path).casefold().endswith("/" + hint):
                return str(path)
    for part in parts:
        if part and "/" not in part and part not in (".", "..") and (home / part).is_dir():
            return str((home / part).resolve())
    children = {path for path, depth in choices if depth and path != home}
    if len(children) == 1:
        return str(children.pop())
    if len(children) > 1 and "konsole" in (title + window.get("wm_class", "")).lower():
        raise ValueError("Several terminal directories match. Specify workdir for this tab.")
    return str(choices[0][0] if choices else home)


def directory(workdir):
    if not workdir:
        raise ValueError("Unknown active directory")
    wd = Path(workdir).expanduser().resolve(strict=True)
    if not wd.is_dir():
        raise NotADirectoryError(str(wd))
    return wd


def resolve(workdir, name):
    if not name:
        raise ValueError("Missing filename")
    wd = directory(workdir)
    path = (wd / Path(name).expanduser()).resolve()
    if path == wd or not path.is_relative_to(wd):
        raise ValueError("File outside workdir. Set workdir to its intended parent.")
    if path.exists() and not path.is_file():
        raise ValueError("Expected a regular file")
    return path


def atomic_store(path, data, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(data)
            out.flush()
            os.fchmod(out.fileno(), mode)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


@dataclass
class FileUndo:
    path: Path
    old: bytes | None
    mode: int
    digest: bytes

    @classmethod
    def write(cls, path, data):
        if path.exists() and path.stat().st_size > 8 * 1024 * 1024:
            raise ValueError("Existing file exceeds the 8 MiB rewind limit")
        old = path.read_bytes() if path.exists() else None
        mode = path.stat().st_mode & 0o777 if old is not None else 0o600
        atomic_store(path, data, mode)
        return cls(path, old, mode, hashlib.sha256(data).digest())

    def restore(self):
        if (self.path.resolve() != self.path or not self.path.is_file()
                or _digest(self.path) != self.digest):
            raise ValueError(f"File changed since HyperDive wrote it: {self.path}")
        if self.old is None:
            self.path.unlink()
        else:
            atomic_store(self.path, self.old, self.mode)


class SkillMemory:
    """No prompts, titles, URLs or message bodies persist. Hints require fresh focus evidence."""
    ttl = 14 * 24 * 3600

    def __init__(self, path=None):
        self.path = Path(path or Path.home() / ".hyperdive" / "skills_cache.json")
        self.lock = threading.RLock()
        self.data = None

    def _load(self):
        if self.data is None:
            try:
                data = json.loads(self.path.read_text())
                self.data = data if isinstance(data, dict) else {}
            except (ValueError, OSError):
                self.data = {}
        return self.data

    def _flush(self):
        try:
            atomic_store(self.path, json.dumps(self.data, sort_keys=True).encode())
        except OSError:
            pass  # A read-only home must not turn a completed submission into a retry.

    def recall(self, key, bounds):
        if not key:
            return None
        with self.lock:
            item = self._load().get(key)
            if item is None:
                return None
            try:
                u, v = item["region"]
                if (0 <= time.time() - item["ts"] <= self.ttl and 0 <= u < 1 and 0 <= v < 1
                        and item["key"] in (None, "Return", "ctrl+Return")):
                    return {"point": bounds.pixel(u * 1000, v * 1000), "key": item["key"]}
            except (TypeError, KeyError, ValueError):
                pass
            self.invalidate(key)

    def remember(self, key, bounds, point, submit_key=None):
        if not key or not bounds.contains(*point):
            return
        with self.lock:
            previous = self.recall(key, bounds)
            submit_key = submit_key or (previous or {}).get("key")
            self._load()[key] = {"ts": time.time(), "region": bounds.unit(*point), "key": submit_key}
            if len(self.data) > 128:
                self.data.pop(next(k for k in self.data if k != key))
            self._flush()

    def invalidate(self, key):
        with self.lock:
            if self._load().pop(key, None) is not None:
                self._flush()


def skill_key(window, kind):
    title = window.get("title", "").casefold()
    app = window.get("wm_class", "").casefold()
    known = re.search(r"\b(gemini|chatgpt|claude|perplexity|whatsapp|slack|discord|github|konsole|kate|"
                      r"visual studio code|vs code|dolphin)\b", title + " " + app)
    browser = re.search(r"brave|chromium|firefox|chrome", app)
    domain = re.search(r"\b([a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,12})\b", title) if browser else None
    if known:
        scope = known[0]
    elif domain:
        scope = hashlib.sha256(domain[1].encode()).hexdigest()[:16]
    elif browser and kind == "address":
        scope = "browser"
    else:
        return ""
    return f"{browser[0] if browser else 'native'}:{scope}:{kind}"
