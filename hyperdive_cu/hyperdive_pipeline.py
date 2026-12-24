"""HyperDive V36.5 — Concurrent Producer-Consumer Streaming Pipeline.

While the LLM streams tool calls or STRATOS lines on a producer thread, the
executor consumer immediately executes Step 1 without waiting for the model to
finish generating Steps 2, 3, or the final reply.
"""

from __future__ import annotations

import queue
import threading
import time
from typing import Any, Callable, Dict, Iterable, List, Optional


class ConcurrentActionPipeline:
    """Runs Producer (streaming model) and Consumer (UI actuator) concurrently."""

    def __init__(
        self,
        executor: Callable[[Dict[str, Any]], Dict[str, Any]],
        *,
        cancel_evt: Optional[threading.Event] = None,
        max_queue: int = 8,
    ) -> None:
        self._executor = executor
        self._cancel = cancel_evt or threading.Event()
        self._q: "queue.Queue[Optional[Dict[str, Any]]]" = queue.Queue(maxsize=max_queue)

    def run_stream(
        self,
        action_stream: Iterable[Dict[str, Any]],
        *,
        on_step_done: Optional[Callable[[Dict[str, Any], Dict[str, Any]], None]] = None,
        timeout_s: float = 20.0,
    ) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        prod_err: List[Exception] = []
        stop_prod = threading.Event()

        def _producer() -> None:
            try:
                for act in action_stream:
                    if self._cancel.is_set() or stop_prod.is_set():
                        break
                    self._q.put(act)
            except Exception as exc:
                prod_err.append(exc)
            finally:
                self._q.put(None)

        t_prod = threading.Thread(target=_producer, name="HyperDiveStreamProducer", daemon=True)
        t_prod.start()

        deadline = time.monotonic() + timeout_s
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0 or self._cancel.is_set():
                stop_prod.set()
                break
            try:
                item = self._q.get(timeout=min(0.25, rem))
            except queue.Empty:
                if not t_prod.is_alive():
                    break
                continue
            if item is None:
                break
            res = self._executor(item)
            results.append({"action": item, "result": res})
            if on_step_done:
                on_step_done(item, res)
            if res.get("ok") is False:
                stop_prod.set()
                break

        t_prod.join(timeout=1.0)
        if prod_err and not results:
            raise prod_err[0]
        return results
