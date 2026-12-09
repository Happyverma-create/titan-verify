"""Tests for hostile runtime probe (titan-adversary)."""

from __future__ import annotations

from pathlib import Path

from titan_verify.adversary import run_adversary_suite


def test_adversary_probes_stateful_cache_cleanly(tmp_path: Path) -> None:
    mod_file = tmp_path / "sample_cache.py"
    mod_file.write_text(
        """
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from typing import Any


class SampleTTLCache:
    def __init__(self, capacity: int = 16, clock: Callable[[], float] = time.monotonic) -> None:
        if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity <= 0:
            raise ValueError("invalid capacity")
        self._cap = capacity
        self._clock = clock
        self._lock = threading.RLock()
        self._data: OrderedDict[Any, tuple[Any, float]] = OrderedDict()

    def put(self, key: Any, value: Any, ttl: float = 60.0) -> None:
        if isinstance(ttl, bool) or not isinstance(ttl, (int, float)) or ttl != ttl or ttl < 0:
            raise ValueError("invalid ttl")
        with self._lock:
            now = float(self._clock())
            exp = now if ttl == float("inf") else now + float(ttl)
            self._data[key] = (value, exp)
            self._data.move_to_end(key)
            while len(self._data) > self._cap:
                self._data.popitem(last=False)

    def get(self, key: Any, default: Any = None) -> Any:
        with self._lock:
            now = float(self._clock())
            item = self._data.get(key)
            if item is None:
                return default
            val, exp = item
            if now >= exp:
                del self._data[key]
                return default
            self._data.move_to_end(key)
            return val

    def delete(self, key: Any) -> bool:
        with self._lock:
            return self._data.pop(key, None) is not None

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def purge_expired(self) -> int:
        with self._lock:
            now = float(self._clock())
            expired = [k for k, (_, exp) in self._data.items() if now >= exp]
            for k in expired:
                del self._data[k]
            return len(expired)
""",
        encoding="utf-8",
    )
    report = run_adversary_suite(mod_file)
    assert report.passed is True
    assert len(report.findings) == 3
