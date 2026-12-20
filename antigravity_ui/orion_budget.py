"""Per-solve resource accounting. Shared across workers, isolated across solves.

Reservations happen before each HTTP request, including failures and retries.
A price projection is a planning aid. Only the provider controls the invoice.
"""

from __future__ import annotations

import contextvars
import math
import threading
import time
from collections import Counter, deque
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, TypeVar

T = TypeVar("T")
PROFILES = {
    # requests, context bytes, direct, examples, analysis, synthesis, code
    "economy": (3, 6000, 512, 512, 1024, 1536, 2048),
    "balanced": (6, 12000, 768, 768, 2048, 3072, 4096),
    "deep": (12, 24000, 1536, 1024, 4096, 4096, 6144),
}
CAPS = {
    "max_requests": (0, 64),
    "max_prompt_bytes": (0, 8_000_000),
    "max_output_tokens": (0, 524288),
    "max_context_bytes": (512, 48000),
}
MILLION = Decimal(1_000_000)
Rate = tuple[Decimal, Decimal]
CURRENT: contextvars.ContextVar[Ledger | None] = contextvars.ContextVar("orion_ledger", default=None)
ACTIVE: contextvars.ContextVar[Ticket | None] = contextvars.ContextVar("orion_ticket", default=None)
HISTORY: deque[dict[str, Any]] = deque(maxlen=128)
HISTORY_LOCK = threading.Lock()


class Denied(RuntimeError):
    """A resource limit is not a provider failure."""


def submit(pool: ThreadPoolExecutor, fn: Callable[..., T], *args: Any, **kwargs: Any) -> Future[T]:
    """Each worker needs a fresh Context, sharing just the thread-safe ledger."""
    return pool.submit(contextvars.copy_context().run, fn, *args, **kwargs)


def _amount(v: Any) -> Decimal:
    if type(v) not in (int, float) or not 0 <= v <= 1_000_000 or not math.isfinite(v):
        raise ValueError("Rates and estimates must be finite nonnegative numbers up to 1000000")
    amount = Decimal(str(v))
    exponent = amount.as_tuple().exponent
    if not isinstance(exponent, int) or exponent < -12:
        raise ValueError("Use at most 12 decimal places")
    return amount


def counts(usage: Any) -> tuple[int, int] | None:
    """Only complete, non-negative counters qualify as observed token usage."""
    if not isinstance(usage, dict):
        return None
    for row in (usage.get("billed_units"), usage.get("tokens"), usage):
        if not isinstance(row, dict):
            continue
        if "prompt_tokens" in row:
            inp, out = row.get("prompt_tokens"), row.get("completion_tokens")
            extras: list[Any] = []
        else:
            inp, out = row.get("input_tokens"), row.get("output_tokens")
            extras = [row.get("cache_creation_input_tokens", 0), row.get("cache_read_input_tokens", 0)]
        if (
            inp is not None
            and out is not None
            and all(type(n) is int and 0 <= n <= 10**10 for n in [inp, out, *extras])
        ):
            return int(inp) + sum(extras), int(out)
    return None


@dataclass
class Ticket:
    model: str
    prompt_bytes: int
    cap: int
    rate: Rate | None
    reserved: Decimal
    started: float
    observed: tuple[int, int] | None = None
    elapsed_ms: float | None = None
    status: str = "pending"

    def cost(self) -> Decimal | None:
        if self.observed is None or self.rate is None:
            return None
        return (self.observed[0] * self.rate[0] + self.observed[1] * self.rate[1]) / MILLION


class Ledger:
    def __init__(self, profile: str, limits: dict[str, Any] | None = None):
        if not isinstance(profile, str) or profile not in PROFILES:
            raise ValueError("Choose economy, balanced or deep")
        options = {} if limits is None else limits
        if not isinstance(options, dict) or set(options) - set(CAPS) - {"rates", "max_estimated_usd"}:
            raise ValueError("Unknown inference limit")
        self.profile = profile
        requests, context, *tokens = PROFILES[profile]
        self.sizes = dict(zip(("direct", "examples", "analysis", "synthesis", "code"), tokens, strict=True))
        self.limits = {
            "max_requests": requests,
            "max_prompt_bytes": 1_000_000,
            "max_output_tokens": requests * 8192,
            "max_context_bytes": context,
        }
        for key, (lo, hi) in CAPS.items():
            x = options.get(key, self.limits[key])
            if type(x) is not int or not lo <= x <= hi:
                raise ValueError(f"{key} must be an integer in [{lo},{hi}]")
            self.limits[key] = x
        rates = options.get("rates", {})
        if not isinstance(rates, dict) or len(rates) > 128:
            raise ValueError("Supply at most 128 per-model rates")
        self.rates: dict[str, Rate] = {}
        for model, rate in rates.items():
            if (
                not isinstance(model, str)
                or not model
                or len(model) > 256
                or not isinstance(rate, list)
                or len(rate) != 2
            ):
                raise ValueError("Use provider/model or * and [input, output] USD per million tokens")
            self.rates[model] = (_amount(rate[0]), _amount(rate[1]))
        self.ceiling = _amount(options["max_estimated_usd"]) if "max_estimated_usd" in options else None
        if self.ceiling is not None and not self.rates:
            raise ValueError("Provide rates when specifying max_estimated_usd")
        self.lock = threading.Lock()
        self.tickets: list[Ticket] = []
        self.blocked: Counter[str] = Counter()
        self.started = time.monotonic()
        self.closed = False
        self.local_only = False
        self.stage = "analysis"
        self._bytes = 0
        self._output = 0
        self._committed = Decimal(0)

    def seal(self) -> None:
        """Stop retries as soon as a winning program has passed public checks."""
        with self.lock:
            self.closed = True

    def slots(self, requested: int) -> int:
        """Preserve route order when only a prefix of a panel can run."""
        with self.lock:
            slots = max(0, min(requested, self.limits["max_requests"] - len(self.tickets)))
            if slots < requested:
                self.blocked["max_requests"] += requested - slots
            return slots

    def _deny(self, reason: str) -> None:
        self.blocked[reason] += 1
        raise Denied(reason)

    def reserve(self, model: str, prompt_bytes: int, requested: int) -> Ticket:
        with self.lock:
            if self.local_only or self.closed:
                self._deny("local_only" if self.local_only else "closed")
            if len(self.tickets) >= self.limits["max_requests"]:
                self._deny("max_requests")
            if self._bytes + prompt_bytes > self.limits["max_prompt_bytes"]:
                self._deny("max_prompt_bytes")
            cap = min(requested, self.limits["max_output_tokens"] - self._output)
            if cap < 128:
                self._deny("max_output_tokens")
            rate = self.rates.get(model, self.rates.get("*"))
            if rate is None and self.ceiling is not None:
                self._deny("unpriced")
            reserved = Decimal(0)
            if rate is not None:
                # Deliberately charge a byte per input token plus framing headroom
                # before the request. No tokenization or discount assumptions.
                base = rate[0] * (prompt_bytes + 64)
                if self.ceiling is not None:
                    room = (self.ceiling - self._committed) * MILLION - base
                    if room < rate[1] * 128:
                        self._deny("max_estimated_usd")
                    if rate[1] > 0:
                        cap = min(cap, int(room // rate[1]))
                reserved = (base + rate[1] * cap) / MILLION
            ticket = Ticket(model, prompt_bytes, cap, rate, reserved, time.monotonic())
            self._committed += reserved
            self._bytes += prompt_bytes
            self._output += cap
            self.tickets.append(ticket)
            return ticket

    def settle(self, ticket: Ticket, success: bool) -> None:
        with self.lock:
            if ticket.status != "pending":
                return
            ticket.status = "ok" if success else "error"
            ticket.elapsed_ms = round((time.monotonic() - ticket.started) * 1000, 2)
            cost = ticket.cost()
            if cost is not None:
                self._committed += cost - ticket.reserved

    def snapshot(self, *, final: bool = False) -> dict[str, Any]:
        with self.lock:
            if final:
                self.closed = True
            observed = [t.observed for t in self.tickets if t.observed is not None and t.status != "pending"]
            reported = [t.cost() for t in self.tickets if t.status != "pending"]
            known = len(reported) == len(self.tickets) and all(v is not None for v in reported)
            priced = all(t.rate is not None for t in self.tickets)
            return {
                "profile": self.profile,
                "requests": len(self.tickets),
                "blocked": dict(self.blocked),
                "prompt_bytes": self._bytes,
                "output_reserved": self._output,
                "input_tokens": sum(v[0] for v in observed),
                "output_tokens": sum(v[1] for v in observed),
                "usage_missing": len(self.tickets) - len(observed),
                "reported_cost_usd": float(sum(x for x in reported if x is not None)) if known else None,
                "projected_cost_usd": float(self._committed) if priced else None,
                "estimated_limit_exceeded": self.ceiling is not None and self._committed > self.ceiling,
                "elapsed_ms": round((time.monotonic() - self.started) * 1000, 2),
                "attempts": [
                    {
                        "model": t.model,
                        "prompt_bytes": t.prompt_bytes,
                        "max_tokens": t.cap,
                        "status": t.status,
                        "ms": t.elapsed_ms,
                    }
                    for t in self.tickets
                ],
            }


@contextmanager
def scope(ledger: Ledger) -> Iterator[None]:
    token = CURRENT.set(ledger)
    try:
        yield
    finally:
        CURRENT.reset(token)


@contextmanager
def attempt(model: str, prompt_bytes: int, requested: int) -> Iterator[int]:
    ledger = CURRENT.get()
    if ledger is None:
        yield requested
        return
    ticket = ledger.reserve(model, prompt_bytes, requested)
    token = ACTIVE.set(ticket)
    success = False
    try:
        yield ticket.cap
        success = True
    finally:
        ACTIVE.reset(token)
        ledger.settle(ticket, success)


def observe(usage: Any) -> None:
    ticket = ACTIVE.get()
    if ticket is not None:
        ticket.observed = counts(usage)


def profile() -> str:
    current = CURRENT.get()
    return current.profile if current else "deep"


def remember(row: dict[str, Any]) -> None:
    # Store only totals. Deliberately exclude prompt text, code, rates and model IDs.
    with HISTORY_LOCK:
        HISTORY.append(
            {
                k: row[k]
                for k in (
                    "requests",
                    "input_tokens",
                    "output_tokens",
                    "prompt_bytes",
                    "usage_missing",
                    "reported_cost_usd",
                    "elapsed_ms",
                )
            }
        )


def summary() -> dict[str, Any]:
    with HISTORY_LOCK:
        rows = list(HISTORY)
    times = sorted(r["elapsed_ms"] for r in rows)
    costs = [r["reported_cost_usd"] for r in rows]
    return {
        "scope": "last 128 completed adaptive_solve calls in this process",
        "solves": len(rows),
        "zero_request_solves": sum(r["requests"] == 0 for r in rows),
        **{
            k: sum(r[k] for r in rows)
            for k in ("requests", "prompt_bytes", "input_tokens", "output_tokens", "usage_missing")
        },
        "reported_cost_usd": round(sum(costs), 12) if all(c is not None for c in costs) else None,
        "p95_ms": times[math.ceil(0.95 * len(times)) - 1] if times else None,
    }
