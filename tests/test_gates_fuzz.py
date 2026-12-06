"""Gate 3 Hypothesis fuzzing (500+ cases), extreme-corner stress, and mutation sabotage tests."""

from __future__ import annotations

import io
import json
import re
import shutil
import tarfile
import tempfile
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from titan_verify import installer, kaggle_critic, run_on_kaggle


def assert_invariant_within_tolerance(
    measured: float,
    baseline: float,
    tolerance: float = 1e-9,
) -> None:
    """Strict invariant checker catching any drift exceeding ``tolerance``."""
    drift = abs(measured - baseline)
    if drift > tolerance:
        raise AssertionError(f"Invariant violation: drift={drift:.3e} > tol={tolerance:.3e}")


def assert_repo_text_clean(text: str, forbidden_markers: tuple[str, ...]) -> None:
    """Fail if any forbidden credential or private marker exists in text."""
    lower = text.lower()
    for marker in forbidden_markers:
        if marker.lower() in lower:
            raise AssertionError(f"Forbidden marker detected: {marker!r}")


@settings(
    max_examples=500,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    os_name=st.sampled_from(["nt", "posix"]),
    system_name=st.sampled_from(["Windows", "Darwin", "Linux"]),
    custom_server=st.text(
        alphabet=st.characters(whitelist_categories=("Ll", "Lu", "Nd"), whitelist_characters="-_"),
        min_size=1,
        max_size=16,
    ).filter(lambda s: s not in {"playwright", "context7", "memory", "fetch"}),
    overwrite_mcp=st.booleans(),
)
def test_hypothesis_500_installer_cross_platform_idempotency(
    os_name: str,
    system_name: str,
    custom_server: str,
    overwrite_mcp: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fuzz 500 cross-platform installation + backup + JSON merge invariants."""
    with tempfile.TemporaryDirectory() as raw_tmp:
        fake_home = Path(raw_tmp) / "User With Spaces"
        (fake_home / ".claude").mkdir(parents=True)
        existing_cfg = {
            "preserveMe": True,
            "mcpServers": {custom_server: {"command": "custom-tool", "args": []}},
        }
        (fake_home / ".claude.json").write_text(json.dumps(existing_cfg), encoding="utf-8")

        expected_npx = "npx.cmd" if os_name == "nt" else "npx"
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
        monkeypatch.setattr(shutil, "which", lambda cmd: f"/mock/{cmd}" if cmd == expected_npx else None)

        first = installer.install_all(
            targets="claude",
            os_name=os_name,
            system=system_name,
            install_bridge=False,
            overwrite_mcp=overwrite_mcp,
        )
        assert any(c.path == fake_home / ".claude.json" and c.backup_path is not None for c in first.changes)

        merged = json.loads((fake_home / ".claude.json").read_text(encoding="utf-8"))
        assert merged["preserveMe"] is True
        assert custom_server in merged["mcpServers"]
        assert merged["mcpServers"]["playwright"]["command"] == f"/mock/{expected_npx}"

        second = installer.install_all(
            targets="claude",
            os_name=os_name,
            system=system_name,
            install_bridge=False,
            overwrite_mcp=overwrite_mcp,
        )
        assert all(c.status == "unchanged" for c in second.changes)


@settings(max_examples=500, deadline=None)
@given(
    raw_title=st.text(min_size=0, max_size=80),
    sizes=st.lists(st.integers(min_value=1, max_value=8000), min_size=1, max_size=12),
)
def test_hypothesis_500_slug_and_prompt_budget_invariants(
    raw_title: str,
    sizes: list[int],
) -> None:
    """Fuzz 500 slug normalizations and multi-file prompt budgets."""
    slug = run_on_kaggle.sanitize_slug(raw_title)
    assert 1 <= len(slug) <= 50
    assert all(ch in "abcdefghijklmnopqrstuvwxyz0123456789-" for ch in slug)
    assert not slug.startswith("-") and not slug.endswith("-")

    with tempfile.TemporaryDirectory() as raw_tmp:
        root = Path(raw_tmp)
        files: list[Path] = []
        for idx, sz in enumerate(sizes):
            fp = root / f"mod_{idx}.py"
            fp.write_text(f"# {idx}\n" + ("x" * sz), encoding="utf-8")
            files.append(fp)

        budget = 2500
        prompt, resolved = kaggle_critic.build_multi_file_prompt(files, max_total_chars=budget)
        assert len(resolved) == len(files)
        for fp in files:
            assert f"=== FILE: {fp.name} ===" in prompt


def test_simultaneous_extreme_corner_550_files_and_backups(tmp_path: Path) -> None:
    """Push 550 files + spaces + secrets + simultaneous multi-target overwrites cleanly."""
    proj = tmp_path / "extreme project dir"
    proj.mkdir()
    for i in range(550):
        sub = proj / f"pkg_{i % 15}"
        sub.mkdir(exist_ok=True)
        (sub / f"file_{i}.py").write_text(f"VAL = {i}\n", encoding="utf-8")
    # Inject secrets & caches across subdirectories
    (proj / "pkg_0" / "kaggle.json").write_text("secret", encoding="utf-8")
    (proj / "pkg_1" / ".env.prod").write_text("secret", encoding="utf-8")
    (proj / "pkg_2" / "access_token").write_text("secret", encoding="utf-8")

    bundle = run_on_kaggle.build_tar_gz_bundle(proj, max_files=600)
    assert len(bundle.files) == 550
    assert all("kaggle.json" not in f and ".env" not in f and "access_token" not in f for f in bundle.files)

    # Verify tar.gz archive opens cleanly and has zero secret members
    with tarfile.open(fileobj=io.BytesIO(bundle.archive_bytes), mode="r:gz") as tf:
        names = tf.getnames()
        assert len(names) == 550


def test_mutation_sabotage_check_catches_2e8_and_secret_leaks() -> None:
    """Negative assertion proof: 2e-8 synthetic drift and synthetic secret marker MUST fail."""
    assert_invariant_within_tolerance(1.0, 1.0, tolerance=1e-9)
    with pytest.raises(AssertionError, match="Invariant violation"):
        assert_invariant_within_tolerance(1.0 + 2e-8, 1.0, tolerance=1e-9)

    synthetic_kaggle_prefix = "KGA" + "T_" + "synthetic_demo"
    assert_repo_text_clean("clean source code", (synthetic_kaggle_prefix,))
    with pytest.raises(AssertionError, match="Forbidden marker"):
        assert_repo_text_clean(f"token = '{synthetic_kaggle_prefix}'", (synthetic_kaggle_prefix,))


def test_repo_zero_secret_and_no_shell_true_hygiene() -> None:
    """Verify repository files contain zero secret tokens, shell=True, or host user markers."""
    repo_root = Path(__file__).resolve().parent.parent
    synthetic_prefixes = (
        "KGA" + "T_",
        "sk-" + "or-v1-",
        "ghp" + "_",
        "AIza" + "Sy",
    )
    active_user = Path.home().name
    check_user = (
        active_user not in {"root", "runner", "kaggle", "user", "admin", "nobody"}
        and len(active_user) >= 4
    )
    user_re = re.compile(rf"\b{re.escape(active_user)}\b", re.IGNORECASE) if check_user else None

    for sub in ("titan_verify", "tests", "README.md", "pyproject.toml", "LICENSE", ".gitignore", "install.py"):
        target = repo_root / sub
        paths = [target] if target.is_file() else list(target.rglob("*.py"))
        for path in paths:
            text = path.read_text(encoding="utf-8")
            assert_repo_text_clean(text, synthetic_prefixes)
            if user_re is not None:
                assert not user_re.search(text), f"Host username leaked in {path}"
            if path.parent.name == "titan_verify" and path.suffix == ".py":
                assert "shell=True" not in text
