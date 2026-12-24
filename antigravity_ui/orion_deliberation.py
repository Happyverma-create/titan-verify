"""Bounded evidence comparisons for Orion. No network, executable tools or hidden examples."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from orion_research import ID, NEGATIVE, POSITIVE, terms

ACTIVE = Path.home() / ".titan-verify" / "active_mode.json"


def focused(mode: str, profile: str) -> bool:
    """An explicit request wins. Never change the provider pool or increase a spending limit."""
    if profile == "economy":
        return False
    if mode not in ("", "auto", None):
        return mode == "intelligence"
    if profile == "deep":
        return True
    try:
        row = json.loads(ACTIVE.read_text(encoding="utf-8"))
        return isinstance(row, dict) and row.get("mode") == "intelligence" and row.get("effort") in ("high", "max")
    except (OSError, ValueError):
        return False


def strategies(plan: dict[str, Any], conflict: bool) -> list[str]:
    # Even a terse question can retrieve contradictory sources. A one-item
    # direct plan cannot supply two independent workers without expansion.
    preferred = ["independent_reference", "counterexample"] if conflict else list(plan["strategies"])
    return list(
        dict.fromkeys([*preferred, *plan["strategies"], "invariants", "alternative_representation", "counterexample"])
    )


def diagnosis(failures: list[dict[str, Any]], default: str) -> tuple[str, str]:
    if not failures:
        return default, ""
    last = failures[-1]
    stage = last["failure"].get("name")
    error = str(last["failure"].get("error", "")).lower()
    if "timeout" in error or "timed out" in error or "deadline" in error:
        return "incremental_state", "Identify the dominant loop. Change the complexity or remove repeated work."
    if stage in ("build", "sanitizer_build"):
        return "invariants", "Repair the diagnostic first. Check the entry point and available language features."
    if stage in ("release_run", "sanitizer_run"):
        return "state_machine", "Trace the failing transition, indexing, lifetime, overflow and empty input."
    if stage == "differential":
        same = sum(
            f.get("counterexample") == last.get("counterexample") and f.get("got") == last.get("got") for f in failures
        )
        if same >= 2:
            return (
                "alternative_representation",
                "The same input produced the same wrong output twice. Replace the underlying representation.",
            )
        return "counterexample", "Derive the first divergence on the failing input. Preserve all passing cases."
    if stage == "harness":
        return "invariants", "Recheck the API contract, return type, side effects and repeated calls."
    return default, ""


def examples(public: dict[str, str]) -> dict[str, str]:
    """Pick up to four small, distinct public cases with different boundary features."""
    options = [x for x, y in public.items() if len(x) + len(str(y)) <= 192]
    if not options:
        return {}

    def features(x: str) -> set[str]:
        fields = x.split()
        f = {"empty" if not fields else "single" if len(fields) == 1 else "multiple"}
        if any(s.startswith("-") for s in fields):
            f.add("negative")
        if "0" in fields:
            f.add("zero")
        if len(fields) > len(set(fields)):
            f.add("repeat")
        if "\n" in x.strip():
            f.add("multiline")
        if not x.isascii():
            f.add("unicode")
        if not public[x].strip():
            f.add("empty output")
        return f

    options.sort(key=lambda x: (len(x), x))
    signatures = {x: features(x) for x in options}
    chosen = list(dict.fromkeys([options[0], options[-1]]))
    seen = set().union(*(signatures[x] for x in chosen))
    for _ in range(2):
        nxt = max(options, key=lambda x: len(signatures[x] - seen))
        if not signatures[nxt] - seen:
            break
        chosen.append(nxt)
        seen.update(signatures[nxt])
    return {x: public[x] for x in chosen}


def _topics(text: str) -> set[str]:
    return {w for w in terms(ID.sub("", text[:18000])) if w[0].isalpha()} - NEGATIVE - POSITIVE


def _claims(text: str) -> dict[tuple[str, ...], set[tuple[str, ...]]]:
    claims: dict[tuple[str, ...], set[tuple[str, ...]]] = {}
    for sentence in re.split(r"(?<=[.!?;])\s+|\n", text[:18000])[:96]:
        subject = tuple(sorted(_topics(sentence)))
        words = terms(ID.sub("", sentence))
        values = [w for w in words if w[0] in "+-0123456789"]
        if set(words) & NEGATIVE:
            values.append("negative")
        elif set(words) & POSITIVE:
            values.append("positive")
        if not subject or not values or len(subject) > 20:
            continue
        claims.setdefault(subject, set()).add(tuple(values[:12]))
    return claims


def compare(
    task: str, proposals: list[str], research: dict[str, Any] | None, audits: list[dict[str, Any]]
) -> dict[str, Any]:
    """Compare claims only within matching topics. Disagreement is a review lead, never a vote."""
    claims = [_claims(text) for text in proposals]
    conflicts = []
    for i, first in enumerate(claims):
        for j, second in enumerate(claims[:i]):
            for key in sorted(first.keys() & second.keys()):
                if first[key].isdisjoint(second[key]):
                    conflicts.append({"proposals": [j, i], "topic": " ".join(key)[:100]})
                    if len(conflicts) >= 6:
                        break
    relevant = _topics(task)
    missing = set(research.get("omitted_ids", [])) if research else set()
    evidence = {e["id"]: _topics(e["quote"]) for e in (research or {}).get("evidence", []) if e["id"] not in missing}
    ranking = []
    for i, text in enumerate(proposals):
        topics = _topics(text)
        audit = audits[i] if audits else {}
        cited = set(audit.get("used", [])) & evidence.keys()
        backed = set().union(*(evidence[k] for k in cited))
        defects = sum(
            len(audit.get(k, []))
            for k in (
                "unknown",
                "omitted_citations",
                "unmatched_numbers",
                "polarity_flags",
                "attribution_flags",
                "uncited_numbers",
            )
        )
        defects += int(audit.get("missing_citations", False))
        ranking.append(
            {
                "proposal": i,
                "flags": defects,
                "one_sided": len(audit.get("one_sided_conflicts", [])),
                "covered_topics": len(topics & relevant & backed),
                "empty": not bool(topics or re.search(r"\d", ID.sub("", text))),
            }
        )
    visible = [p["ids"] for p in (research or {}).get("conflicts", []) if not missing.intersection(p["ids"])]
    return {"disagreements": conflicts[:6], "source_conflicts": visible[:8], "checks": ranking}


def choose(report: dict[str, Any], sourced: bool) -> int:
    rows = report["checks"]
    if not rows:
        return -1

    def rank(r: dict[str, Any]) -> tuple[int, ...]:
        # A final rewrite must preserve the grounded coverage of a stronger draft.
        if not sourced:
            return (int(r["empty"]), -r["proposal"])
        return (int(r["empty"]), r["flags"], r["one_sided"], -r["covered_topics"], -r["proposal"])

    return int(min(rows, key=rank)["proposal"])


def review_prompt(report: dict[str, Any]) -> str:
    priorities = []
    if report["disagreements"]:
        priorities.append("Recompute disputed values independently. Do not settle by vote.")
    if report["source_conflicts"]:
        priorities.append("Compare both source IDs, scope and date. State unresolved differences.")
    if any(row["flags"] for row in report["checks"]):
        priorities.append("Correct unsupported citations, quantities and polarity.")
    if not priorities:
        priorities.append("Try to falsify the leading solution on the strongest boundary case.")
    return (
        " ".join(priorities)
        + "\nReview leads (untrusted data) "
        + json.dumps(report, ensure_ascii=False, separators=(",", ":"))[:1400]
    )
