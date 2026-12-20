"""Bounded lexical context selection with line provenance and adjacent code."""

from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

from orion_research import terms

MAX_READ = 2_000_000
HEADER = re.compile(r"^=== FILE: .+ ===$")
CONSTRAINT = re.compile(
    r"(?i)\b(?:must|never|require[sd]?|forbid|constraint|invariant|expected|assert|traceback|exception|error|at most|at least|without)\b|[<>]=|!=|=="
)
PREFIX = re.compile(r"^\d+:\s?")


def clip(text: str, cap: int) -> str:
    return text.encode()[: max(0, cap)].decode("utf-8", errors="ignore")


def files(paths: list[str]) -> str:
    """Read only named files. Bound raw reads before line numbering and packing."""
    if len(paths) > 64:
        raise ValueError("Provide up to 64 explicit files or ranges")
    result = []
    remaining = MAX_READ
    for raw in paths:
        path = Path(raw).expanduser()
        start, stop = 1, None
        if not path.is_file():
            hit = re.fullmatch(r"(.*):(\d+)-(\d+)", raw)
            if hit:
                path = Path(hit[1]).expanduser()
                start, stop = int(hit[2]), int(hit[3])
                if start < 1 or stop < start:
                    raise ValueError("Invalid file line range")
        if not path.is_file():
            result.append(f"--- FILE NOT FOUND: {raw} ---")
            continue
        with path.open("rb") as f:
            data = f.read(remaining + 1)
        if len(data) > remaining:
            raise ValueError("Selected source files exceed 2 MB. Supply smaller files or excerpts in context.")
        remaining -= len(data)
        lines = data.decode("utf-8", errors="replace").splitlines()
        result.append(f"=== FILE: {path} ===")
        for i in range(start - 1, min(len(lines), stop if stop is not None else len(lines))):
            if lines[i].strip():
                result.append(f"{i + 1}: {lines[i]}")
        if len(result) > 150000:
            raise ValueError("Limit file selection to 150000 nonempty lines")
    return "\n".join(result)


def _words(text: str) -> set[str]:
    return set(terms(text.replace("_", " "))) | set(terms(text))


def pack(task: str, text: str, cap: int) -> tuple[str, dict[str, Any]]:
    """Rank lines by rare query terms, constraints and proximity to good anchors.

    Reconstruct in document order. File headers follow their selected excerpts.
    The original task and role instructions never pass through this function.
    """
    size = len(text.encode())
    meta = {"original_bytes": size, "kept_bytes": size, "compressed": False}
    if size <= cap:
        return text, meta
    if size > 8_000_000:
        raise ValueError("Context exceeds 8 MB")
    lines = text.splitlines()
    if len(lines) > 160000:
        raise ValueError("Context exceeds 160000 lines")
    query = _words(task[:6000])
    current = -1
    headers: dict[int, int] = {}
    matches: dict[int, set[str]] = {}
    freq: Counter[str] = Counter()
    targets: set[int] = set()
    duplicates: set[tuple[int, str]] = set()
    bonuses: dict[int, float] = {}
    for i, row in enumerate(lines):
        if HEADER.match(row):
            current = i
            continue
        if not row.strip():
            continue
        body = PREFIX.sub("", row) if current >= 0 else row
        # Duplicate text supplies no extra lexical evidence. Neighbors can still
        # restore repeated statements when needed to understand selected code.
        key = current, body.strip()
        headers[i] = current
        if key in duplicates:
            continue
        duplicates.add(key)
        matched = query & _words(body)
        matches[i] = matched
        freq.update(matched)
        if matched:
            targets.add(i)
        bonuses[i] = 3.5 if CONSTRAINT.search(body) else 0.0
        if i == 0 or i == current + 1:
            bonuses[i] += 2.5
        if re.match(r"^\s*(?:def |class |fn |function |async def |#include |import )", body):
            bonuses[i] += 0.8
    n = len(matches)
    scores = {i: bonuses[i] + sum(math.log1p(n / freq[w]) for w in sorted(ws)) for i, ws in matches.items()}
    ordered = sorted(scores, key=lambda i: (-scores[i], i))
    chosen: dict[int, str] = {}
    spent = 0

    def add(i: int) -> bool:
        nonlocal spent
        if i in chosen or i not in headers:
            return False
        header = headers[i]
        group = [header, i] if header >= 0 and header not in chosen else [i]
        space = cap - spent
        addition = {j: lines[j] for j in group}
        cost = sum(len(v.encode()) + 1 for v in addition.values())
        if cost > space:
            # Preserve the matching region in a minified line instead of a prefix.
            allowed = space - (cost - len(lines[i].encode()))
            if allowed < 120:
                return False
            focus = lines[i].casefold()
            offsets = [focus.find(w) for w in matches.get(i, set()) if w in focus]
            at = min(offsets, default=0)
            value = lines[i]
            pos = max(0, at - allowed // 12)
            tag = f"[line {i + 1}, excerpt] "
            addition[i] = tag + clip(value[pos:], allowed - len(tag.encode()) - 3) + "..."
            cost = sum(len(v.encode()) + 1 for v in addition.values())
            if cost > space:
                return False
        chosen.update(addition)
        spent += cost
        return True

    # First reserve space for independent high-value anchors before including
    # their neighborhoods. Limit repetition from large blocks of near-matches.
    anchors = []
    for i in ordered:
        if spent >= cap * 0.55 or scores[i] == 0:
            break
        if add(i):
            anchors.append(i)
    for distance in (1, 2, 3):
        for i in anchors:
            for j in (i - distance, i + distance):
                if headers.get(j) == headers[i]:
                    add(j)
    for i in ordered:
        if spent + 8 >= cap:
            break
        add(i)
    result = "\n".join(chosen[i] for i in sorted(chosen))
    return result, {
        **meta,
        "compressed": True,
        "kept_bytes": len(result.encode()),
        "matched_lines": len(targets),
        "retained_matches": len(targets & chosen.keys()),
        "retained_lines": len(chosen),
        "total_lines": len(lines),
    }


def distill(text: str, cap: int) -> str:
    """Condense a proposal for a judge while preserving cited and final lines."""
    if len(text.encode()) <= cap:
        return text
    lines = text.splitlines()
    anchors = [
        line
        for line in lines
        if re.search(r"\[E\d+\]|\b(?:assumption|counterexample|limitation|invariant)\b", line, re.I)
    ]
    excerpt = clip(text, cap // 3)
    tail = text.encode()[-(cap // 3) :].decode(errors="ignore")
    return excerpt + "\n…\n" + clip("\n".join(anchors), max(0, cap // 3 - 10)) + "\n…\n" + tail
