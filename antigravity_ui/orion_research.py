"""Rank a caller-supplied text corpus locally. Evidence IDs are scoped to a single query."""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

STOP = set(
    [
        "a",
        "an",
        "at",
        "to",
        "in",
        "as",
        "or",
        "of",
        "is",
        "be",
        "we",
        "on",
        "by",
        "the",
        "how",
        "for",
        "and",
        "what",
        "which",
        "does",
        "are",
        "can",
        "please",
        "why",
        "do",
    ]
)
NEGATIVE = {"not", "never", "cannot", "no", "without", "disabled", "false"}
POSITIVE = {"enabled", "true"}
WORD = re.compile(r"[-+]?\d+(?:\.\d+)?%?|[^\W\d_]\w*", re.UNICODE)
ID = re.compile(r"\[(E[0-9]+)\]")


def terms(text: str) -> list[str]:
    return [w for w in WORD.findall(text.casefold()) if w not in STOP]


@dataclass
class Record:
    source: str
    line: int
    quote: str
    counts: Counter[str]
    score: float = 0


def _conflicts(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Flag comparable text only. Similar phrasing is a lead, never a proof."""
    pairs = []

    def features(text: str) -> tuple[set[str], tuple[str, ...], bool]:
        words = terms(text)
        numbers = tuple(w for w in words if re.search(r"\d", w) and w[0] in "+-0123456789")
        return set(words) - set(numbers) - NEGATIVE - POSITIVE, numbers, bool(NEGATIVE.intersection(words))

    for i, a in enumerate(hits):
        keys, x, neg = features(a["quote"])
        for b in hits[:i]:
            other, y, opposite = features(b["quote"])
            if not keys or len(keys & other) / len(keys | other) < 0.75:
                continue
            if neg != opposite or (x and y and x != y):
                pairs.append(
                    {"ids": [b["id"], a["id"]], "reason": "polarity" if neg != opposite else "different numbers"}
                )
    return pairs


def retrieve(query: str, sources: dict[str, str], limit: int = 8) -> dict[str, Any]:
    """BM25 shortlist, then marginal relevance and source diversity reranking."""
    if (
        not isinstance(query, str)
        or not query.strip()
        or len(query) > 24000
        or type(limit) is not int
        or not 1 <= limit <= 16
    ):
        raise ValueError("Supply a query and a limit from 1 to 16")
    if (
        not isinstance(sources, dict)
        or not 1 <= len(sources) <= 64
        or any(
            not isinstance(k, str) or not k.strip() or len(k) > 160 or not isinstance(v, str)
            for k, v in sources.items()
        )
        or sum(map(len, sources.values())) > 1_000_000
    ):
        raise ValueError("Supply up to 64 named text sources and 1,000,000 characters total")
    docs = []
    frequency: Counter[str] = Counter()
    found = set()
    hashes = {}
    total = 0
    for name, source in sorted(sources.items()):
        hashes[name] = hashlib.sha256(source.encode()).hexdigest()
        for line, quote in enumerate(source.splitlines(), 1):
            if len(quote) > 2000:
                raise ValueError("Split source lines longer than 2000 characters before retrieval")
            normalized = " ".join(quote.casefold().split())
            if not normalized or normalized in found:
                continue
            found.add(normalized)
            counts = Counter(terms(quote))
            if not counts:
                continue
            docs.append(Record(name, line, quote, counts))
            if len(docs) > 16000:
                raise ValueError("Limit corpus to 16000 distinct lines")
            total += counts.total()
            frequency.update(counts.keys())
    query_terms = set(terms(query)[:256])
    n = len(docs)
    average = total / max(n, 1)

    def idf(word: str) -> float:
        return math.log1p((n - frequency[word] + 0.5) / (frequency[word] + 0.5))

    for doc in docs:
        k = 1.35 * (0.25 + 0.75 * doc.counts.total() / average)
        doc.score = sum(
            idf(w) * doc.counts[w] * 2.35 / (doc.counts[w] + k) for w in sorted(query_terms & doc.counts.keys())
        )
    shortlist = sorted((doc for doc in docs if doc.score > 0), key=lambda d: -d.score)[:128]
    top = shortlist[0].score if shortlist else 1.0
    selected: list[Record] = []
    hits = []
    covered: set[str] = set()
    while shortlist and len(selected) < limit:

        def utility(doc: Record) -> float:
            tokens = doc.counts.keys()
            overlap = max(
                (len(tokens & d.counts.keys()) / len(tokens | d.counts.keys()) for d in selected), default=0.0
            )
            fresh = len((tokens & query_terms) - covered) / max(len(query_terms), 1)
            return (
                doc.score / top + 0.22 * fresh - 0.24 * overlap - 0.08 * sum(d.source == doc.source for d in selected)
            )

        winner = max(shortlist, key=utility)
        shortlist.remove(winner)
        selected.append(winner)
        covered.update(winner.counts)
        hits.append(
            {
                "id": f"E{len(selected)}",
                "source": winner.source,
                "line": winner.line,
                "quote": winner.quote,
                "source_sha256": hashes[winner.source],
                "score": round(winner.score, 6),
            }
        )
    return {
        "evidence": hits,
        "conflicts": _conflicts(hits),
        "unmatched_terms": sorted(query_terms - covered),
        "sources": len(sources),
        "indexed_lines": n,
        "model_calls": 0,
        "verified": False,
    }


def audit(answer: str, report: dict[str, Any]) -> dict[str, Any]:
    """Check IDs and numbers in cited sentences. No claim of semantic entailment."""
    by_id = {item["id"]: item["quote"] for item in report["evidence"]}
    citations = set(ID.findall(answer))
    flags = []
    polarity = []
    for line in re.split(r"(?<=[.!?])\s+|\n", answer[:60000]):
        used = [i for i in ID.findall(line) if i in by_id]
        if not used:
            continue

        def numbers(s: str) -> set[str]:
            return set(re.findall(r"(?<!\w)[+-]?\d+(?:\.\d+)?%?", s))

        statement = ID.sub("", line)
        if len(set(used)) == 1:
            claim = set(terms(statement))
            evidence = set(terms(by_id[used[0]]))
            overlap = (claim & evidence) - NEGATIVE - POSITIVE
            if overlap and bool(claim & NEGATIVE) != bool(evidence & NEGATIVE):
                polarity.append(used[0])
        absent = numbers(statement) - numbers(" ".join(by_id[i] for i in used))
        if absent:
            flags.append({"ids": used, "numbers": sorted(absent)[:12]})
    return {
        "used": sorted(citations & by_id.keys()),
        "unknown": sorted(citations - by_id.keys()),
        "missing_citations": not bool(citations & by_id.keys()),
        "unmatched_numbers": flags[:16],
        "polarity_flags": sorted(set(polarity)),
        "one_sided_conflicts": [
            p["ids"] for p in report.get("conflicts", []) if len(citations.intersection(p["ids"])) == 1
        ],
        "semantic_support_checked": False,
    }


def extract(report: dict[str, Any]) -> str:
    """Return exact text and citation keys, without inferring missing information."""
    if not report["evidence"]:
        return "No matching lines found in the supplied text."
    lines = ["Relevant excerpts from the supplied material"]
    if report["conflicts"]:
        lines.append("Potential conflicts require review.")
    for item in report["evidence"]:
        lines.append(f"[{item['id']}] {item['quote']}")
    return "\n".join(lines)
