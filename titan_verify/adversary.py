"""Hostile runtime probe (titan-adversary) for stateful & concurrent Python modules."""

from __future__ import annotations

import argparse
import gc
import importlib.util
import json
import sys
import threading
import time
import weakref
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class ProbeFinding:
    probe: str
    passed: bool
    detail: str


@dataclass
class AdversaryReport:
    target: str
    passed: bool
    findings: list[ProbeFinding] = field(default_factory=list)


def _load_module(module_path: Path) -> Any:
    resolved = module_path.resolve()
    parent_str = str(resolved.parent)
    if parent_str not in sys.path:
        sys.path.insert(0, parent_str)
    mod_name = f"_titan_adv_{resolved.stem}"
    spec = importlib.util.spec_from_file_location(mod_name, str(resolved))
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load module from {resolved}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    spec.loader.exec_module(module)
    return module


def _find_cache_like_class(module: Any) -> type[Any] | None:
    for attr_name in dir(module):
        obj = getattr(module, attr_name)
        if isinstance(obj, type) and "Cache" in attr_name:
            has_put = callable(getattr(obj, "put", None))
            has_get = callable(getattr(obj, "get", None))
            if has_put and has_get:
                return obj
    return None


def _probe_reentrancy_and_weakrefs(cls: type[Any]) -> ProbeFinding:
    events: list[str] = []
    alive_refs: list[weakref.ref[Any]] = []
    armed = False

    class HostileKey:
        def __init__(self, tag: str, on_eq: Any = None) -> None:
            self.tag = tag
            self.on_eq = on_eq

        def __hash__(self) -> int:
            return hash(self.tag)

        def __eq__(self, other: object) -> bool:
            if armed and callable(self.on_eq):
                self.on_eq()
            return isinstance(other, HostileKey) and self.tag == other.tag

        def __del__(self) -> None:
            events.append(f"del:{self.tag}")

    t_now = 100.0

    def clock() -> float:
        return t_now

    cache = cls(capacity=4, clock=clock)
    k1 = HostileKey("k_same")
    k2 = HostileKey("k_same")
    alive_refs.append(weakref.ref(k1))
    alive_refs.append(weakref.ref(k2))

    cache.put(k1, "v1", ttl=10.0)
    cache.put(k2, "v2", ttl=10.0)

    k_del = HostileKey("k_del")
    alive_refs.append(weakref.ref(k_del))
    cache.put(k_del, "temp", ttl=10.0)
    if callable(getattr(cache, "delete", None)):
        cache.delete(k_del)

    k_re = HostileKey("re_key", on_eq=lambda c=cache: c.clear() if callable(getattr(c, "clear", None)) else None)
    k_re_dup = HostileKey("re_key")
    cache.put(k_re, "r1", ttl=1.0)
    cache.put(k_re_dup, "r2", ttl=2.0)

    t_now = 105.0
    armed = True
    try:
        if callable(getattr(cache, "purge_expired", None)):
            cache.purge_expired()
    finally:
        armed = False

    del k1, k2, k_del, k_re, k_re_dup, cache
    gc.collect()

    leaked = sum(1 for r in alive_refs if r() is not None)
    if leaked > 0:
        return ProbeFinding("reentrancy_and_weakrefs", False, f"Leaked {leaked} strong key references after eviction/delete/GC")
    return ProbeFinding("reentrancy_and_weakrefs", True, f"Zero key leaks; {len(events)} finalizer callbacks observed cleanly")


def _probe_cyclic_gc_and_concurrency(cls: type[Any]) -> ProbeFinding:
    errors: list[str] = []
    t_now = 0.0
    lock_t = threading.Lock()

    def clock() -> float:
        with lock_t:
            return t_now

    cache = cls(capacity=8, clock=clock)
    barrier = threading.Barrier(4)
    old_thresh = gc.get_threshold()

    class CycleNode:
        def __init__(self, payload: str) -> None:
            self.payload = payload
            self.peer: CycleNode | None = None

    def worker(tid: int) -> None:
        try:
            barrier.wait(timeout=5.0)
            for i in range(60):
                n1 = CycleNode(f"{tid}-{i}-a")
                n2 = CycleNode(f"{tid}-{i}-b")
                n1.peer = n2
                n2.peer = n1
                key = f"key-{tid}-{i % 12}"
                cache.put(key, n1, ttl=5.0)
                _ = cache.get(key)
                if i % 7 == 0 and callable(getattr(cache, "purge_expired", None)):
                    cache.purge_expired()
                del n1, n2
        except Exception as exc:  # pragma: no cover
            errors.append(f"tid={tid}: {type(exc).__name__}: {exc}")

    try:
        gc.set_threshold(3, 2, 2)
        threads = [threading.Thread(target=worker, args=(idx,)) for idx in range(4)]
        for th in threads:
            th.start()
        for idx in range(15):
            time.sleep(0.002)
            with lock_t:
                t_now = float(idx)
            gc.collect()
        for th in threads:
            th.join(timeout=10.0)
    finally:
        gc.set_threshold(*old_thresh)
        gc.collect()

    if errors:
        return ProbeFinding("cyclic_gc_and_concurrency", False, "; ".join(errors[:5]))
    return ProbeFinding("cyclic_gc_and_concurrency", True, "4-thread barrier + cyclic GC completed without crash or error")


def _probe_numeric_edge_inputs(cls: type[Any]) -> ProbeFinding:
    cache = cls(capacity=4)
    bad_capacities: list[Any] = [True, False, 0, -1, 1.5, "4"]
    for bad_cap in bad_capacities:
        try:
            cls(capacity=bad_cap)
            return ProbeFinding("numeric_edge_inputs", False, f"Accepted invalid capacity={bad_cap!r}")
        except (TypeError, ValueError):
            pass

    bad_ttls: list[Any] = [True, False, -0.01, float("nan")]
    for bad_ttl in bad_ttls:
        try:
            cache.put("edge", "val", ttl=bad_ttl)
            return ProbeFinding("numeric_edge_inputs", False, f"Accepted invalid ttl={bad_ttl!r}")
        except (TypeError, ValueError):
            pass

    # Signed zero & inf TTL should be accepted cleanly
    cache.put("neg_zero", -0.0, ttl=0.0)
    cache.put("inf_ttl", "forever", ttl=float("inf"))
    return ProbeFinding("numeric_edge_inputs", True, "Rejected bool/NaN/negative inputs; handled -0.0 and inf TTL")


def run_adversary_suite(target: Path) -> AdversaryReport:
    if not target.exists():
        return AdversaryReport(
            str(target),
            False,
            [ProbeFinding("target_exists", False, f"Target not found: {target}")],
        )
    py_file = next(iter(sorted(target.rglob("*.py"))), None) if target.is_dir() else target
    if py_file is None or py_file.suffix != ".py":
        return AdversaryReport(
            str(target),
            True,
            [ProbeFinding("non_python_target", True, "No Python file to probe; skipped")],
        )

    module = _load_module(py_file)
    cls = _find_cache_like_class(module)
    if cls is None:
        return AdversaryReport(
            str(py_file),
            True,
            [ProbeFinding("module_import", True, f"Loaded {py_file.name} cleanly (no cache-like class)")],
        )

    findings = [
        _probe_reentrancy_and_weakrefs(cls),
        _probe_cyclic_gc_and_concurrency(cls),
        _probe_numeric_edge_inputs(cls),
    ]
    return AdversaryReport(
        str(py_file),
        passed=all(item.passed for item in findings),
        findings=findings,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="titan-adversary",
        description="Hostile runtime probe for re-entrancy, weakref leaks, cyclic GC, and edge inputs.",
    )
    parser.add_argument("target", type=Path, help="Python file or directory to probe.")
    parser.add_argument("--json", action="store_true", help="Emit JSON report.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    report = run_adversary_suite(args.target)
    if args.json:
        print(json.dumps(asdict(report), indent=2))
    else:
        status = "PASSED" if report.passed else "FAILED"
        print(f"titan-adversary [{status}] target={report.target}")
        for item in report.findings:
            mark = "OK" if item.passed else "FAIL"
            print(f"  [{mark}] {item.probe}: {item.detail}")
    return 0 if report.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
