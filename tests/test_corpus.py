"""TDD tests for anonymized adversarial bug-pair corpus collector (titan-corpus)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from titan_verify import corpus


def test_seed_corpus_contains_15_adversarial_examples_and_anonymizes(tmp_path: Path) -> None:
    """Seeds 15 high-signal examples into JSONL without duplicating or leaking user paths/secrets."""
    corpus_file = tmp_path / ".titan-verify" / "training_corpus.jsonl"
    out_path, added, total = corpus.seed_corpus(corpus_file)

    assert out_path == corpus_file
    assert added >= 15
    assert total >= 15

    records = corpus.load_corpus(corpus_file)
    assert len(records) == total
    joined = "\n".join(
        f"{r.category} {r.spec} {r.buggy_snippet} {r.defect_report} {r.fixed_snippet}"
        for r in records
    ).lower()
    for required_topic in ("ulp", "pgs", "join", "toctou", "innerhtml", "asan", "zeno"):
        assert required_topic in joined, f"Missing seed coverage for {required_topic}"

    # Re-seeding is idempotent and does not duplicate records.
    _, added_again, total_again = corpus.seed_corpus(corpus_file)
    assert added_again == 0
    assert total_again == total


def test_anonymize_and_append_record_deduplicates_and_scrubs_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Anonymizer scrubs user paths and synthetic credential tokens; append deduplicates."""
    fake_tok = "KGA" + "T_" + "abcdef123456"
    raw = f"Read /home/alice_dev/proj/app.py with token {fake_tok} and C:\\Users\\Bob\\cfg.json"
    cleaned = corpus.anonymize_text(raw, extra_tokens=("alice_dev", "xy", "z"))
    assert "alice_dev" not in cleaned
    assert fake_tok not in cleaned
    assert "/Users/" not in cleaned
    assert "C:\\Users\\Bob" not in cleaned

    # Boundary tests for active_user >= 4 and extra_token length < 2.
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "jdoe"))
    assert "jdoe" not in corpus.anonymize_text("path owned by jdoe")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "joe"))
    assert "joe" in corpus.anonymize_text("path owned by joe")
    assert "xy" not in corpus.anonymize_text("xy and z", extra_tokens=("xy", "z"))
    assert "z" in corpus.anonymize_text("xy and z", extra_tokens=("xy", "z"))

    corpus_file = tmp_path / "corpus.jsonl"
    rec = corpus.make_record(
        spec="Bound index < len(buf)",
        buggy_snippet="return buf[idx]  # from /home/alice_dev/app.py",
        defect_report="Out-of-bounds access when idx == len(buf)",
        fixed_snippet="return buf[idx] if 0 <= idx < len(buf) else None",
        category="memory",
        source="cli",
    )
    _, inserted_1 = corpus.append_record(rec, corpus_file)
    _, inserted_2 = corpus.append_record(rec, corpus_file)
    assert inserted_1 is True
    assert inserted_2 is False

    loaded = corpus.load_corpus(corpus_file)
    user_recs = [r for r in loaded if r.source == "cli"]
    assert len(user_recs) == 1
    assert "alice_dev" not in user_recs[0].buggy_snippet


def test_import_ledger_and_cli_workflow(tmp_path: Path) -> None:
    """CLI seeds, appends Global_Bug_Ledger JSON/text observations, lists, and exports SFT JSONL."""
    corpus_file = tmp_path / "training_corpus.jsonl"
    ledger_json = tmp_path / "ledger.json"
    ledger_json.write_text(
        json.dumps(
            {
                "entities": [
                    {
                        "name": "Global_Bug_Ledger",
                        "observations": [
                            "Always validate SQLite identifiers with regex before formatting queries.",
                            "Never call shell=True with user-supplied paths.",
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    rc_seed = corpus.main(["seed", "--path", str(corpus_file)])
    assert rc_seed == 0

    rc_ledger = corpus.main(["add-ledger", str(ledger_json), "--path", str(corpus_file)])
    assert rc_ledger == 0

    # Importing identical ledger twice must be idempotent.
    _, added_dup, total_after_dup = corpus.import_ledger_observations(
        ["Always validate SQLite identifiers with regex before formatting queries."],
        path=corpus_file,
    )
    assert added_dup == 0
    assert total_after_dup >= 17

    sft_out = tmp_path / "sft.jsonl"
    rc_exp = corpus.main(["export", "--path", str(corpus_file), "--out", str(sft_out)])
    assert rc_exp == 0
    lines = [json.loads(line) for line in sft_out.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == total_after_dup
    assert all("messages" in item and len(item["messages"]) == 3 for item in lines)

    proc = subprocess.run(
        [sys.executable, "-m", "titan_verify.corpus", "stats", "--path", str(corpus_file), "--json"],
        capture_output=True,
        text=True,
        check=True,
    )
    stats = json.loads(proc.stdout)
    assert stats["total"] == total_after_dup


def test_corpus_record_cli_and_untrained_state_tracking(tmp_path: Path) -> None:
    """titan-corpus record auto-seeds, redacts paths, deduplicates, and updates untrained_count."""
    corpus_file = tmp_path / ".titan-verify" / "training_corpus.jsonl"
    state_file = corpus_file.with_name("corpus_state.json")

    rc_rec = corpus.main(
        [
            "record",
            "--path",
            str(corpus_file),
            "--spec",
            "Anchor PE to lowest vertex in /home/alice_dev/sim.py",
            "--buggy",
            "pe = y - min_y_origin  # C:\\Users\\Alice\\sim.py",
            "--defect",
            "Negative total energy drift under rotating polygon",
            "--fixed",
            "pe = max(0.0, dot_gravity - min_vertex_proj)",
            "--category",
            "numerical",
        ]
    )
    assert rc_rec == 0
    assert state_file.is_file()
    state = json.loads(state_file.read_text(encoding="utf-8"))
    assert state["untrained_count"] == 1

    records = corpus.load_corpus(corpus_file)
    assert len(records) >= 16
    cli_recs = [r for r in records if r.source == "cli"]
    assert len(cli_recs) == 1
    assert "alice_dev" not in cli_recs[0].spec
    assert "Alice" not in cli_recs[0].buggy_snippet

    # Recording an identical bug pair must not increment untrained_count.
    rc_dup = corpus.main(
        [
            "record",
            "--path",
            str(corpus_file),
            "--spec",
            "Anchor PE to lowest vertex in /home/alice_dev/sim.py",
            "--buggy",
            "pe = y - min_y_origin  # C:\\Users\\Alice\\sim.py",
            "--defect",
            "Negative total energy drift under rotating polygon",
            "--fixed",
            "pe = max(0.0, dot_gravity - min_vertex_proj)",
            "--category",
            "numerical",
        ]
    )
    assert rc_dup == 0
    state_after_dup = json.loads(state_file.read_text(encoding="utf-8"))
    assert state_after_dup["untrained_count"] == 1

    proc = subprocess.run(
        [sys.executable, "-m", "titan_verify.corpus", "stats", "--path", str(corpus_file), "--json"],
        capture_output=True,
        text=True,
        check=True,
    )
    stats = json.loads(proc.stdout)
    assert stats["untrained_count"] == 1
