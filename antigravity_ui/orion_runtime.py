"""Shared in-process calls and bounded, process-local MCP jobs."""

from __future__ import annotations

import concurrent.futures
import json
import re
import sys
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

# MCP and titan-evolve can be started from any working directory.
_ROOT = str(Path(__file__).resolve().parents[1])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
from titan_verify import orion_routing as routing  # noqa: E402

__all__ = [
    "BACKGROUND",
    "JOBS",
    "STATUS_TOOL",
    "JobStore",
    "models",
    "panel",
    "resolve_mode",
    "reward",
    "routing",
    "status",
]


def resolve_mode(path: Path, requested: str | None, tier: str, width: int = 1) -> str:
    """Preserve explicit selections, using a wider pool for independent proposals."""
    mode = str(requested or "auto").strip()
    if mode and mode.lower() != "auto":
        return mode
    tiers = routing.detect_tiers(path)
    default = str(tiers[tier])
    if tier == "scout":
        commander = str(tiers["commander"])
        sizes = tiers["pools"]
        if sizes.get(default, 0) < min(width, sizes.get(commander, 0)):
            return commander
    return default


class JobStore:
    """Bound queued work as well as pool size. Keep completed jobs for up to 30 minutes."""

    def __init__(self, max_workers: int = 3, capacity: int = 32) -> None:
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="orion")
        self.lock = threading.Lock()
        self.jobs: dict[str, tuple[float, concurrent.futures.Future[Any]]] = {}
        self.capacity = capacity

    def start(self, fn: Callable[[], Any]) -> dict[str, Any]:
        jid = uuid.uuid4().hex
        with self.lock:
            now = time.monotonic()
            for key, (start, f) in list(self.jobs.items()):
                if f.done() and (now - start > 1800 or len(self.jobs) >= self.capacity):
                    del self.jobs[key]
            if len(self.jobs) >= self.capacity:
                raise RuntimeError("Job queue full. Poll existing jobs before retrying.")
            self.jobs[jid] = (now, self.pool.submit(fn))
        return {"job_id": jid, "state": "submitted", "poll": "orion_job_status"}

    def poll(self, jid: str, cancel: bool = False) -> dict[str, Any]:
        with self.lock:
            if jid not in self.jobs:
                raise KeyError("Unknown or expired job. Poll on the originating MCP server.")
            start, f = self.jobs[jid]
        info: dict[str, Any] = {"job_id": jid, "age_seconds": round(time.monotonic() - start, 3)}
        if cancel:
            info["cancelled"] = f.cancel()
        if f.cancelled():
            return {**info, "state": "cancelled"}
        if not f.done():
            return {**info, "state": "running" if f.running() else "queued"}
        try:
            result = f.result()
            if isinstance(result, str) and result.startswith("[ERROR]"):
                return {**info, "state": "failed", "error": result[:500]}
            return {**info, "state": "completed", "result": result}
        except Exception as exc:
            return {**info, "state": "failed", "error": str(exc)[:500]}


JOBS = JobStore()
STATUS_TOOL = {
    "name": "orion_job_status",
    "description": "Poll on this server. Set cancel=true to cancel a queued job.",
    "inputSchema": {
        "type": "object",
        "properties": {"job_id": {"type": "string"}, "cancel": {"type": "boolean"}},
        "required": ["job_id"],
    },
}
BACKGROUND = {
    "type": "boolean",
    "description": "Return a job_id immediately. Poll orion_job_status on this connection.",
}


def status(args: dict[str, Any]) -> str:
    return json.dumps(JOBS.poll(str(args["job_id"]), args.get("cancel") is True))


def panel(
    prompt: str,
    mode: str,
    max_models: int,
    system_prompt: str,
    file_paths: Any = None,
    timeout: float = 75,
    slot_offset: int = 0,
) -> str:
    import orion_redteam_mcp as backend

    try:
        raw = str(
            backend.run_redteam_panel(
                prompt,
                mode,
                max_models,
                file_paths,
                system_prompt=system_prompt,
                slot_offset=slot_offset,
                timeout=timeout,
            )
        )
        if raw.startswith("No accessible") or not models(raw):
            return "[ERROR] No responding models. " + raw[:500]
        return raw
    except Exception as exc:
        return f"[ERROR] Backend call failed: {exc}"


def models(raw: str) -> list[str]:
    return list(dict.fromkeys(m.strip() for m in re.findall(r"^### \[\d+\]\s+([^\n(]+)", raw, re.M)))


def reward(raw: str, score: float, domain: str) -> None:
    mids = models(raw)
    if mids:
        import orion_hyperion_engine as engine

        engine.record_bandit_reward(mids, score, domain=domain)
