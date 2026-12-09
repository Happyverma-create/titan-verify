"""TDD tests for in-memory AST mutation harness (titan-mutate)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from titan_verify import mutator


def test_generate_mutants_covers_operators_and_skips_annotations() -> None:
    """Generates up to 5 targeted boundary/operator/constant mutants without touching annotations."""
    source = (
        "def check(x: int, limit: int = 10) -> bool:\n"
        "    if x < limit:\n"
        "        y = x + 1\n"
        "        return y == 5\n"
        "    return False\n"
    )
    mutants = mutator.generate_mutants(source, "mod.py", max_mutants=5)
    assert 3 <= len(mutants) <= 5
    categories = {m.category for m in mutants}
    assert "compare_bound" in categories
    assert "arith" in categories
    assert "compare_eq" in categories
    for m in mutants:
        compile(m.mutated_source, "<mutant>", "exec")
        assert m.mutated_source != source


def test_mutation_harness_kills_strong_suite_and_flags_hollow_suite(tmp_path: Path) -> None:
    """Strong tests kill all mutants (exit 0); weak tests leave survivors (exit 1) without mutating workspace."""
    strong_dir = tmp_path / "strong"
    strong_dir.mkdir()
    orig_code = (
        "def in_bounds(x: int, hi: int) -> bool:\n"
        "    if x < hi:\n"
        "        return (x + 1) == 4\n"
        "    return False\n"
    )
    (strong_dir / "logic.py").write_text(orig_code, encoding="utf-8")
    (strong_dir / "test_logic.py").write_text(
        "from logic import in_bounds\n\n"
        "def test_in_bounds() -> None:\n"
        "    assert in_bounds(3, 5) is True\n"
        "    assert in_bounds(4, 5) is False\n"
        "    assert in_bounds(3, 3) is False\n"
        "    assert in_bounds(5, 5) is False\n",
        encoding="utf-8",
    )

    rep_strong = mutator.run_mutation_suite(strong_dir, count=5, timeout_secs=5.0)
    assert rep_strong.total >= 4
    assert rep_strong.survived == 0
    assert rep_strong.killed == rep_strong.total
    # Original workspace must remain untouched
    assert (strong_dir / "logic.py").read_text(encoding="utf-8") == orig_code

    weak_dir = tmp_path / "weak"
    weak_dir.mkdir()
    (weak_dir / "logic.py").write_text(orig_code, encoding="utf-8")
    (weak_dir / "test_logic.py").write_text(
        "from logic import in_bounds\n\n"
        "def test_hollow() -> None:\n"
        "    assert isinstance(in_bounds(10, 5), bool)\n",
        encoding="utf-8",
    )

    rep_weak = mutator.run_mutation_suite(weak_dir, count=5, timeout_secs=5.0)
    assert rep_weak.total >= 4
    assert rep_weak.survived > 0

    proc_ok = subprocess.run(
        [sys.executable, "-m", "titan_verify.mutator", str(strong_dir), "--count", "5"],
        capture_output=True,
        text=True,
    )
    assert proc_ok.returncode == 0

    proc_fail = subprocess.run(
        [sys.executable, "-m", "titan_verify.mutator", str(weak_dir), "--count", "5"],
        capture_output=True,
        text=True,
    )
    assert proc_fail.returncode == 1


def test_mutator_default_count_is_25() -> None:
    assert mutator.build_parser().parse_args([]).count == 25
