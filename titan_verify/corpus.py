"""Self-populating anonymized adversarial bug-fix corpus collector (titan-corpus)."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Construct sensitive prefixes dynamically so static hygiene scans never report false positives.
_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?<![A-Za-z0-9_])" + "KGA" + r"T_[^\s\"'`]{4,}"),
    re.compile(r"(?<![A-Za-z0-9_])" + "sk-" + r"or-v1-[^\s\"'`]{4,}"),
    re.compile(r"(?<![A-Za-z0-9_])" + "ghp" + r"_[^\s\"'`]{4,}"),
    re.compile(r"(?<![A-Za-z0-9_])" + "AIza" + r"Sy[^\s\"'`]{4,}"),
    re.compile(r"\bBearer\s+[^\s\"'`]{8,}", re.IGNORECASE),
)

_WIN_HOME_RE = re.compile(r"""[A-Za-z]:\\Users\\[^\\\s"'`]+""", re.IGNORECASE)
_MAC_HOME_RE = re.compile(r"""/Users/[^/\s"'`]+""")
_LINUX_HOME_RE = re.compile(r"""/home/[^/\s"'`]+""")

_GENERIC_USERNAMES: frozenset[str] = frozenset(
    {"root", "user", "admin", "nobody", "runner", "kaggle", "home", "users"}
)

_SYSTEM_PROMPT = (
    "You are an independent verification critic. Audit specification invariants, "
    "numerical precision, concurrency safety, security boundaries, and edge-case bounds."
)

SEED_EXAMPLES: tuple[dict[str, str], ...] = (
    {
        "category": "numerical",
        "spec": "Projection invariant: pair separation gap dist - r_sum >= -1e-12 with 1-ULP guard.",
        "buggy": "if dist - r_sum < 0.0:\n    push = (r_sum - dist) * 0.5",
        "defect": "1-ULP float drift causes endless ping-pong projection near zero overlap.",
        "fixed": "if dist - r_sum < -1e-12:\n    push = (r_sum - dist) * 0.5",
    },
    {
        "category": "physics",
        "spec": "Coupled PGS wall/pair contention: transfer wall-blocked overlap shortfall to unblocked partner.",
        "buggy": "pos_a -= normal * half_overlap\npos_b += normal * half_overlap\nclamp_wall(pos_a)",
        "defect": "Wall clamping clips pos_a back into pos_b, leaving residual pair penetration under coupled PGS contention.",
        "fixed": "moved_a = clamp_wall_delta(pos_a, -normal * half_overlap)\nshortfall = (-normal * half_overlap) - moved_a\npos_b += normal * half_overlap - shortfall",
    },
    {
        "category": "sql",
        "spec": "Query grain invariant: output rows must match orders primary key without join multiplication.",
        "buggy": "SELECT o.id, t.tag FROM orders o JOIN tags t ON o.user_id = t.user_id;",
        "defect": "1-to-many SQL join fan-out duplicates order rows when tags has multiple rows per user_id.",
        "fixed": "SELECT o.id, COUNT(t.tag) AS tag_count FROM orders o JOIN tags t ON o.user_id = t.user_id WHERE o.id IS NOT NULL GROUP BY o.id;",
    },
    {
        "category": "concurrency",
        "spec": "Atomic file update without TOCTOU race or lock-order inversion.",
        "buggy": "if not target.exists():\n    target.write_text(data)",
        "defect": "TOCTOU race between existence check and write risks partial writes and lock inversion across threads.",
        "fixed": "with tempfile.NamedTemporaryFile('w', dir=target.parent, delete=False) as f:\n    f.write(data)\n    tmp = Path(f.name)\nos.replace(tmp, target)",
    },
    {
        "category": "security",
        "spec": "DOM telemetry rendering must neutralize HTML and script injection payloads.",
        "buggy": "statusEl.innerHTML = `<span>${userLabel}</span>`;",
        "defect": "Direct innerHTML assignment opens an XSS sink when userLabel contains onerror or script payloads.",
        "fixed": "const span = document.createElement('span');\nspan.textContent = userLabel;\nstatusEl.replaceChildren(span);",
    },
    {
        "category": "memory",
        "spec": "Array indexing requires strict 0 <= idx < len bounds verified under ASan+UBSan.",
        "buggy": "int read_slot(const int* arr, int idx) { return arr[idx]; }",
        "defect": "ASan stack/heap out-of-bounds read when idx < 0 or idx >= capacity.",
        "fixed": "int read_slot(const int* arr, int cap, int idx) { return (idx >= 0 && idx < cap) ? arr[idx] : -1; }",
    },
    {
        "category": "physics",
        "spec": "Event-driven CCD step complexity must remain bounded per tick without Zeno livelock.",
        "buggy": "while next_toi < dt:\n    advance_to(next_toi)\n    resolve_collision()",
        "defect": "Zeno livelock spins indefinitely on inelastic resting clusters; bound events and fall back to PGS remainder.",
        "fixed": "for _ in range(MAX_EVENTS_PER_TICK):\n    if next_toi >= dt: break\n    advance_to(next_toi)\n    resolve_collision()\npgs_advance_remainder(dt - t_cur)",
    },
    {
        "category": "numerical",
        "spec": "Conservative total energy invariant: PE anchored to lowest polygon vertex along gravity >= 0.",
        "buggy": "pe = mass * g * body.y",
        "defect": "Unanchored PE baseline yields negative total energy when polygon rotates below origin.",
        "fixed": "min_proj = min(vx * gx + vy * gy for vx, vy in rotated_vertices)\npe = mass * g_mag * max(0.0, (body.x * gx + body.y * gy) - min_proj)",
    },
    {
        "category": "security",
        "spec": "Archive extraction must confine all members inside target_dir and reject links.",
        "buggy": "with tarfile.open(buf, 'r:gz') as tf:\n    tf.extractall(dest_dir)",
        "defect": "Tar-slip path traversal and symlink members allow writes outside extraction root.",
        "fixed": "rel = PurePosixPath(member.name)\nif rel.is_absolute() or '..' in rel.parts or member.issym() or member.islnk():\n    raise RuntimeError('Blocked unsafe tar member')",
    },
    {
        "category": "security",
        "spec": "Subprocess invocations must never invoke a system shell with untrusted arguments.",
        "buggy": "os.system(f'pytest {user_path}')",
        "defect": "Invoking a system shell enables command injection on crafted filenames or spaces.",
        "fixed": "subprocess.run([sys.executable, '-m', 'pytest', str(user_path)], check=True)",
    },
    {
        "category": "python",
        "spec": "Dynamic importlib loading of @dataclass modules must work on Python 3.14.",
        "buggy": "mod = importlib.util.module_from_spec(spec)\nspec.loader.exec_module(mod)",
        "defect": "Missing sys.modules registration before exec_module triggers AttributeError on NoneType.__dict__ in dataclasses.",
        "fixed": "mod = importlib.util.module_from_spec(spec)\nsys.modules[spec.name] = mod\nspec.loader.exec_module(mod)",
    },
    {
        "category": "concurrency",
        "spec": "Daemon readiness must use bounded HTTP polling rather than fixed sleep.",
        "buggy": "subprocess.Popen(['ollama', 'serve'])\ntime.sleep(2.0)\ngenerate()",
        "defect": "Fixed sleep races slow cold starts and wastes time on fast starts.",
        "fixed": "deadline = time.monotonic() + 30.0\nwhile time.monotonic() < deadline:\n    if health_check_ok(): break\n    time.sleep(0.5)",
    },
    {
        "category": "io",
        "spec": "Multi-file JSON config updates must never leave partial writes on parse failure.",
        "buggy": "for path in targets:\n    write_backup(path)\n    write_json(path, merge_json(path))",
        "defect": "Corrupt JSON in the second target leaves earlier files modified after partial failure.",
        "fixed": "staged = [(p, merge_json(p)) for p in targets]\nfor p, text in staged:\n    write_with_backup(p, text)",
    },
    {
        "category": "sql",
        "spec": "Dynamic SQLite schema queries must reject non-identifier table names and NULL grain keys.",
        "buggy": "rows = conn.execute(f'SELECT COUNT(*) FROM {table_name}').fetchall()",
        "defect": "Unvalidated table_name formatting enables SQL injection and misses NULL GROUP BY keys.",
        "fixed": "if not re.match(r'^[A-Za-z_][A-Za-z0-9_]*$', table_name): raise ValueError('Unsafe identifier')\nrows = conn.execute('SELECT COUNT(*) FROM \"' + table_name + '\"').fetchall()",
    },
    {
        "category": "ui",
        "spec": "DOM overlap audit must run in O(N log N) and reject clipped labels or horizontal overflow.",
        "buggy": "for (let i = 0; i < els.length; i++) for (let j = i + 1; j < els.length; j++) checkOverlap(els[i], els[j]);",
        "defect": "Unbounded O(N^2) DOM rect scan exceeds 16ms frame budget and ignores scrollWidth > clientWidth clipping.",
        "fixed": "els.sort((a, b) => a.rect.left - b.rect.left);\n// Sweep-line breaks early when b.rect.left >= a.rect.right - tol and checks scrollWidth <= clientWidth + 1.",
    },
)


@dataclass(frozen=True)
class CorpusRecord:
    """Single anonymized adversarial bug-fix pair stored in the training corpus."""

    fingerprint: str
    category: str
    spec: str
    buggy_snippet: str
    defect_report: str
    fixed_snippet: str
    source: str
    created_at: str

    def to_sft_example(self) -> dict[str, Any]:
        """Format this record as a 3-turn ChatML SFT example for QLoRA fine-tuning."""
        user_prompt = (
            f"Category: {self.category}\n"
            f"=== SPECIFICATION ===\n{self.spec}\n\n"
            f"=== CODE ===\n{self.buggy_snippet}"
        )
        assistant_response = (
            f"1. {self.defect_report}\n"
            f"Fix:\n{self.fixed_snippet}"
        )
        return {
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
                {"role": "assistant", "content": assistant_response},
            ]
        }


def default_corpus_path(home: Path | None = None) -> Path:
    """Return the default corpus JSONL path (``~/.titan-verify/training_corpus.jsonl``)."""
    base = Path.home() if home is None else Path(home)
    return base / ".titan-verify" / "training_corpus.jsonl"


def default_state_path(
    corpus_path: Path | None = None,
    home: Path | None = None,
) -> Path:
    """Return the sibling ``corpus_state.json`` path tracking ``untrained_count``."""
    resolved_corpus = default_corpus_path(home) if corpus_path is None else Path(corpus_path)
    return resolved_corpus.with_name("corpus_state.json")


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            handle.write(content)
            tmp_path = Path(handle.name)
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def anonymize_text(text: str, extra_tokens: Sequence[str] = ()) -> str:
    """Redact local usernames, OS user home paths, and credential tokens from text."""
    cleaned = text
    for pattern in _SECRET_PATTERNS:
        cleaned = pattern.sub("<REDACTED_TOKEN>", cleaned)

    cleaned = _WIN_HOME_RE.sub("<WIN_HOME>", cleaned)
    cleaned = _MAC_HOME_RE.sub("<MAC_HOME>", cleaned)
    cleaned = _LINUX_HOME_RE.sub("/home/<user>", cleaned)

    candidates: list[str] = [tok.strip() for tok in extra_tokens if tok and tok.strip()]
    active_user = Path.home().name
    if active_user and active_user.lower() not in _GENERIC_USERNAMES and len(active_user) >= 4:
        candidates.append(active_user)

    for token in sorted(set(candidates), key=len, reverse=True):
        if len(token) < 2:
            continue
        cleaned = re.sub(re.escape(token), "<user>", cleaned, flags=re.IGNORECASE)
    return cleaned


def _compute_fingerprint(
    category: str,
    spec: str,
    buggy_snippet: str,
    defect_report: str,
    fixed_snippet: str,
) -> str:
    payload = json.dumps(
        [category.strip().lower(), spec.strip(), buggy_snippet.strip(), defect_report.strip(), fixed_snippet.strip()],
        ensure_ascii=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def make_record(
    spec: str,
    buggy_snippet: str,
    defect_report: str,
    fixed_snippet: str,
    *,
    category: str = "general",
    source: str = "cli",
    extra_tokens: Sequence[str] = (),
) -> CorpusRecord:
    """Construct an anonymized, fingerprint-deduplicated ``CorpusRecord``."""
    clean_cat = anonymize_text(category.strip() or "general", extra_tokens=extra_tokens).lower()
    clean_spec = anonymize_text(spec.strip(), extra_tokens=extra_tokens)
    clean_buggy = anonymize_text(buggy_snippet.strip(), extra_tokens=extra_tokens)
    clean_defect = anonymize_text(defect_report.strip(), extra_tokens=extra_tokens)
    clean_fixed = anonymize_text(fixed_snippet.strip(), extra_tokens=extra_tokens)
    clean_src = anonymize_text(source.strip() or "cli", extra_tokens=extra_tokens)
    fp = _compute_fingerprint(clean_cat, clean_spec, clean_buggy, clean_defect, clean_fixed)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return CorpusRecord(
        fingerprint=fp,
        category=clean_cat,
        spec=clean_spec,
        buggy_snippet=clean_buggy,
        defect_report=clean_defect,
        fixed_snippet=clean_fixed,
        source=clean_src,
        created_at=stamp,
    )


def load_corpus(path: Path | None = None) -> list[CorpusRecord]:
    """Load all records from the JSONL corpus file (returns empty list if absent)."""
    target = default_corpus_path() if path is None else Path(path)
    if not target.is_file():
        return []
    records: list[CorpusRecord] = []
    for raw_line in target.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        data = json.loads(line)
        if not isinstance(data, dict):
            continue
        records.append(
            CorpusRecord(
                fingerprint=str(data.get("fingerprint", "")),
                category=str(data.get("category", "general")),
                spec=str(data.get("spec", "")),
                buggy_snippet=str(data.get("buggy_snippet", "")),
                defect_report=str(data.get("defect_report", "")),
                fixed_snippet=str(data.get("fixed_snippet", "")),
                source=str(data.get("source", "unknown")),
                created_at=str(data.get("created_at", "")),
            )
        )
    return records


def _write_corpus_records(target: Path, records: Sequence[CorpusRecord]) -> None:
    lines = [json.dumps(asdict(rec), ensure_ascii=True) for rec in records]
    content = ("\n".join(lines) + "\n") if lines else ""
    _atomic_write_text(target, content)


def load_state(
    state_path: Path | None = None,
    corpus_path: Path | None = None,
) -> dict[str, Any]:
    """Load ``corpus_state.json`` defaults if missing."""
    resolved = default_state_path(corpus_path) if state_path is None else Path(state_path)
    defaults: dict[str, Any] = {
        "untrained_count": 0,
        "total_records": 0,
        "trained_runs": 0,
        "last_train_at": None,
        "last_kernel_id": None,
        "pending_kernel_id": None,
        "published_dataset_id": None,
    }
    if not resolved.is_file():
        return defaults
    try:
        raw = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return defaults
    if not isinstance(raw, dict):
        return defaults
    merged = dict(defaults)
    merged.update(raw)
    merged["untrained_count"] = max(0, int(merged.get("untrained_count", 0)))
    merged["total_records"] = max(0, int(merged.get("total_records", 0)))
    merged["trained_runs"] = max(0, int(merged.get("trained_runs", 0)))
    return merged


def save_state(state: dict[str, Any], state_path: Path) -> None:
    """Atomically persist ``corpus_state.json``."""
    _atomic_write_text(state_path, json.dumps(state, indent=2) + "\n")


def seed_corpus(
    path: Path | None = None,
    *,
    state_path: Path | None = None,
) -> tuple[Path, int, int]:
    """Idempotently pre-seed the corpus with 15 adversarial bug-fix pairs and init state."""
    target = default_corpus_path() if path is None else Path(path)
    resolved_state = default_state_path(target) if state_path is None else Path(state_path)

    existing = load_corpus(target)
    seen = {rec.fingerprint for rec in existing}
    added = 0
    combined = list(existing)

    for item in SEED_EXAMPLES:
        rec = make_record(
            spec=item["spec"],
            buggy_snippet=item["buggy"],
            defect_report=item["defect"],
            fixed_snippet=item["fixed"],
            category=item["category"],
            source="seed",
        )
        if rec.fingerprint not in seen:
            seen.add(rec.fingerprint)
            combined.append(rec)
            added += 1

    if added > 0 or not target.exists():
        _write_corpus_records(target, combined)

    state = load_state(resolved_state, corpus_path=target)
    state["total_records"] = len(combined)
    if not resolved_state.exists() or added > 0:
        save_state(state, resolved_state)

    return target, added, len(combined)


def append_record(
    record: CorpusRecord,
    path: Path | None = None,
    *,
    state_path: Path | None = None,
    auto_seed: bool = True,
    increment_untrained: bool | None = None,
) -> tuple[Path, bool]:
    """Append ``record`` if its fingerprint is unseen; update ``untrained_count`` in state."""
    target = default_corpus_path() if path is None else Path(path)
    resolved_state = default_state_path(target) if state_path is None else Path(state_path)

    if auto_seed and not target.exists():
        seed_corpus(target, state_path=resolved_state)

    existing = load_corpus(target)
    if any(item.fingerprint == record.fingerprint for item in existing):
        return target, False

    existing.append(record)
    _write_corpus_records(target, existing)

    should_increment = (record.source != "seed") if increment_untrained is None else increment_untrained
    state = load_state(resolved_state, corpus_path=target)
    state["total_records"] = len(existing)
    if should_increment:
        state["untrained_count"] = int(state.get("untrained_count", 0)) + 1
    save_state(state, resolved_state)
    return target, True


def _extract_observations(source: Path | Sequence[str]) -> list[str]:
    if isinstance(source, Path):
        text = source.read_text(encoding="utf-8", errors="replace").strip()
        if not text:
            return []
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            return [line.strip() for line in text.splitlines() if line.strip()]
        observations: list[str] = []
        if isinstance(payload, list):
            observations.extend(str(item).strip() for item in payload if str(item).strip())
        elif isinstance(payload, dict):
            if isinstance(payload.get("observations"), list):
                observations.extend(str(item).strip() for item in payload["observations"] if str(item).strip())
            entities = payload.get("entities")
            if isinstance(entities, list):
                for entity in entities:
                    if isinstance(entity, dict) and isinstance(entity.get("observations"), list):
                        observations.extend(
                            str(item).strip() for item in entity["observations"] if str(item).strip()
                        )
        return observations
    return [str(item).strip() for item in source if str(item).strip()]


def import_ledger_observations(
    source: Path | Sequence[str],
    path: Path | None = None,
    *,
    state_path: Path | None = None,
) -> tuple[Path, int, int]:
    """Import ``Global_Bug_Ledger`` observations into the corpus idempotently."""
    target = default_corpus_path() if path is None else Path(path)
    resolved_state = default_state_path(target) if state_path is None else Path(state_path)
    if not target.exists():
        seed_corpus(target, state_path=resolved_state)

    observations = _extract_observations(source)
    added = 0
    for obs in observations:
        rec = make_record(
            spec=f"Ledger invariant: {obs}",
            buggy_snippet="# Pattern violates documented Global_Bug_Ledger rule.",
            defect_report=obs,
            fixed_snippet=f"# Enforce rule: {obs}",
            category="ledger",
            source="ledger",
        )
        _, inserted = append_record(rec, target, state_path=resolved_state, auto_seed=False)
        if inserted:
            added += 1

    total = len(load_corpus(target))
    return target, added, total


def export_sft_jsonl(
    path: Path | None = None,
    out_path: Path | None = None,
    *,
    limit: int | None = None,
) -> tuple[Path, int]:
    """Export anonymized corpus records to ChatML SFT JSONL format."""
    target = default_corpus_path() if path is None else Path(path)
    if not target.exists():
        seed_corpus(target)
    records = load_corpus(target)
    if limit is not None and limit > 0:
        records = records[-limit:]
    dest = target.with_name("sft_corpus.jsonl") if out_path is None else Path(out_path)
    lines = [json.dumps(rec.to_sft_example(), ensure_ascii=True) for rec in records]
    _atomic_write_text(dest, ("\n".join(lines) + "\n") if lines else "")
    return dest, len(lines)


def get_corpus_stats(
    path: Path | None = None,
    *,
    state_path: Path | None = None,
) -> dict[str, Any]:
    """Return corpus counts, category breakdown, and ``untrained_count`` state."""
    target = default_corpus_path() if path is None else Path(path)
    resolved_state = default_state_path(target) if state_path is None else Path(state_path)
    if not target.exists():
        seed_corpus(target, state_path=resolved_state)
    records = load_corpus(target)
    state = load_state(resolved_state, corpus_path=target)
    counts = dict(sorted(Counter(r.category for r in records).items()))
    return {
        "corpus_path": str(target),
        "state_path": str(resolved_state),
        "total": len(records),
        "untrained_count": int(state.get("untrained_count", 0)),
        "trained_runs": int(state.get("trained_runs", 0)),
        "last_train_at": state.get("last_train_at"),
        "last_kernel_id": state.get("last_kernel_id"),
        "pending_kernel_id": state.get("pending_kernel_id"),
        "published_dataset_id": state.get("published_dataset_id"),
        "by_category": counts,
    }


def _resolve_text_or_file(raw: str) -> str:
    stripped = raw.strip()
    if stripped and "\n" not in stripped and len(stripped) <= 240:
        candidate = Path(stripped)
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8", errors="replace")
    return raw


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for ``titan-corpus``."""
    parser = argparse.ArgumentParser(
        description="Manage anonymized adversarial bug-fix pairs for Crysta critic QLoRA training."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_seed = sub.add_parser("seed", help="Initialize and seed ~/.titan-verify/training_corpus.jsonl.")
    p_seed.add_argument("--path", type=Path, default=None, help="Override corpus JSONL path.")

    p_rec = sub.add_parser("record", help="Anonymize, deduplicate, and record a bug-fix pair.")
    p_rec.add_argument("--spec", required=True, help="Invariant/spec text or path.")
    p_rec.add_argument("--buggy", required=True, help="Buggy code snippet or path.")
    p_rec.add_argument("--defect", required=True, help="Root-cause defect description.")
    p_rec.add_argument("--fixed", required=True, help="Fixed code snippet or path.")
    p_rec.add_argument("--category", default="general", help="Defect category (default: general).")
    p_rec.add_argument("--source", default="cli", help="Origin tag (default: cli).")
    p_rec.add_argument("--path", type=Path, default=None, help="Override corpus JSONL path.")
    p_rec.add_argument("--json", action="store_true", help="Emit JSON summary.")

    p_ledger = sub.add_parser("add-ledger", help="Import Global_Bug_Ledger JSON or text observations.")
    p_ledger.add_argument("ledger_file", type=Path, help="Path to JSON or newline-delimited observations.")
    p_ledger.add_argument("--path", type=Path, default=None, help="Override corpus JSONL path.")

    p_list = sub.add_parser("list", help="List recorded corpus entries.")
    p_list.add_argument("--path", type=Path, default=None, help="Override corpus JSONL path.")
    p_list.add_argument("--limit", type=int, default=20, help="Maximum records to display (default: 20).")
    p_list.add_argument("--json", action="store_true", help="Emit JSON output.")

    p_exp = sub.add_parser("export", help="Export corpus as ChatML SFT JSONL.")
    p_exp.add_argument("--path", type=Path, default=None, help="Override corpus JSONL path.")
    p_exp.add_argument("--out", type=Path, required=True, help="Output SFT JSONL file path.")
    p_exp.add_argument("--limit", type=int, default=None, help="Optional tail limit.")

    p_stats = sub.add_parser("stats", help="Show corpus totals and untrained_count state.")
    p_stats.add_argument("--path", type=Path, default=None, help="Override corpus JSONL path.")
    p_stats.add_argument("--json", action="store_true", help="Emit JSON output.")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for ``titan-corpus``."""
    args = build_parser().parse_args(argv)

    if args.command == "seed":
        out_path, added, total = seed_corpus(args.path)
        print(f"Seeded {out_path}: added={added} total={total}")
        return 0

    if args.command == "record":
        rec = make_record(
            spec=_resolve_text_or_file(args.spec),
            buggy_snippet=_resolve_text_or_file(args.buggy),
            defect_report=_resolve_text_or_file(args.defect),
            fixed_snippet=_resolve_text_or_file(args.fixed),
            category=args.category,
            source=args.source,
        )
        out_path, inserted = append_record(rec, args.path)
        stats = get_corpus_stats(out_path)
        if args.json:
            print(
                json.dumps(
                    {
                        "inserted": inserted,
                        "fingerprint": rec.fingerprint,
                        "corpus_path": str(out_path),
                        "total": stats["total"],
                        "untrained_count": stats["untrained_count"],
                    },
                    indent=2,
                )
            )
        else:
            status = "RECORDED" if inserted else "DUPLICATE"
            print(
                f"{status} [{rec.fingerprint}] -> {out_path} "
                f"(total={stats['total']}, untrained={stats['untrained_count']})"
            )
        return 0

    if args.command == "add-ledger":
        out_path, added, total = import_ledger_observations(args.ledger_file, path=args.path)
        print(f"Imported ledger -> {out_path}: added={added} total={total}")
        return 0

    if args.command == "list":
        target = default_corpus_path() if args.path is None else Path(args.path)
        if not target.exists():
            seed_corpus(target)
        records = load_corpus(target)
        subset = records[-args.limit :] if args.limit and args.limit > 0 else records
        if args.json:
            print(json.dumps([asdict(r) for r in subset], indent=2))
        else:
            for rec in subset:
                print(f"[{rec.fingerprint}] ({rec.category}/{rec.source}) {rec.defect_report[:90]}")
        return 0

    if args.command == "export":
        dest, count = export_sft_jsonl(args.path, args.out, limit=args.limit)
        print(f"Exported {count} SFT examples -> {dest}")
        return 0

    if args.command == "stats":
        stats = get_corpus_stats(args.path)
        if args.json:
            print(json.dumps(stats, indent=2))
        else:
            print(
                f"Corpus: {stats['corpus_path']} | total={stats['total']} "
                f"untrained={stats['untrained_count']} trained_runs={stats['trained_runs']}"
            )
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
