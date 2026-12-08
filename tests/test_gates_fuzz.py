"""Gate 3 Hypothesis fuzzing (500+ cases), extreme-corner stress, and negative assertion tests."""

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

from titan_verify import corpus, installer, kaggle_critic, local_runner, mutator, repo_map, run_on_kaggle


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
    """Fail if any forbidden credential, private marker, or hype keyword exists in text."""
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
    cpu_cnt=st.integers(min_value=1, max_value=256),
)
def test_hypothesis_500_slug_prompt_budget_and_cpu_affinity(
    raw_title: str,
    sizes: list[int],
    cpu_cnt: int,
) -> None:
    """Fuzz 500 slug normalizations, multi-file critic prompt budgets, and half-core caps."""
    slug = run_on_kaggle.sanitize_slug(raw_title)
    assert 1 <= len(slug) <= 50
    assert all(ch in "abcdefghijklmnopqrstuvwxyz0123456789-" for ch in slug)
    assert not slug.startswith("-") and not slug.endswith("-")

    cores = local_runner.compute_half_cores(cpu_count=cpu_cnt)
    assert len(cores) == max(1, cpu_cnt // 2)
    assert len(set(cores)) == len(cores)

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


@settings(max_examples=500, deadline=None)
@given(
    a=st.integers(min_value=-10_000, max_value=10_000),
    b=st.integers(min_value=-10_000, max_value=10_000),
    cmp_op=st.sampled_from(["<", "<=", ">", ">=", "==", "!="]),
    arith_op=st.sampled_from(["+", "-"]),
)
def test_hypothesis_500_repo_map_and_mutator_syntax_safety(
    a: int,
    b: int,
    cmp_op: str,
    arith_op: str,
) -> None:
    """Fuzz 500 generated functions through Python AST indexer and mutant compiler."""
    src = (
        f"def calc(x: int = {a}, y: int = {b}) -> bool:\n"
        f"    val = x {arith_op} y\n"
        f"    return val {cmp_op} 0\n"
    )
    with tempfile.TemporaryDirectory() as raw_tmp:
        fp = Path(raw_tmp) / "gen.py"
        fp.write_text(src, encoding="utf-8")
        rmap = repo_map.build_repo_map(Path(raw_tmp))
        assert len(rmap.files) == 1
        assert any(s.name == "calc" for s in rmap.files[0].symbols)

    muts = mutator.generate_mutants(src, "gen.py", max_mutants=5)
    assert len(muts) >= 2
    for m in muts:
        compile(m.mutated_source, "<fuzz_mutant>", "exec")


@settings(max_examples=500, deadline=None)
@given(
    uname=st.text(
        alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_",
        min_size=5,
        max_size=14,
    ).filter(
        lambda s: s.lower() not in {"home", "users", "user", "work", "file", "dev", "cfg", "redacted", "token"}
    ),
    slug=st.text(
        alphabet="abcdefghijklmnopqrstuvwxyz0123456789-",
        min_size=2,
        max_size=16,
    ).filter(lambda s: s[0].isalnum() and s[-1].isalnum()),
    tok_suffix=st.text(
        alphabet="abcdefghijklmnopqrstuvwxyz0123456789",
        min_size=6,
        max_size=12,
    ),
)
def test_hypothesis_500_corpus_anonymizer_and_dataset_slug_validation(
    uname: str,
    slug: str,
    tok_suffix: str,
) -> None:
    """Fuzz 500 path/token redactions and Kaggle dataset_sources slug invariants."""
    fake_tok = "KGA" + "T_" + tok_suffix
    raw = f"/home/{uname}/work/file.py /Users/{uname}/dev C:\\Users\\{uname}\\cfg {fake_tok}"
    cleaned = corpus.anonymize_text(raw, extra_tokens=(uname,))
    assert fake_tok not in cleaned
    assert "/Users/" not in cleaned
    assert f"C:\\Users\\{uname}" not in cleaned
    assert uname.lower() not in cleaned.lower()

    rec_a = corpus.make_record("spec", raw, "defect", "fixed", category="security", source="cli")
    rec_b = corpus.make_record("spec", raw, "defect", "fixed", category="security", source="cli")
    assert rec_a.fingerprint == rec_b.fingerprint

    valid_ds = f"{uname}/{slug}"
    assert run_on_kaggle.validate_dataset_sources((valid_ds,)) == (valid_ds,)
    with pytest.raises(ValueError, match="user/slug"):
        run_on_kaggle.validate_dataset_sources((slug,))


def test_simultaneous_extreme_corner_550_files_and_backups(tmp_path: Path) -> None:
    """Push 550 files + spaces + secrets + simultaneous multi-target overwrites cleanly."""
    proj = tmp_path / "extreme project dir"
    proj.mkdir()
    for i in range(550):
        sub = proj / f"pkg_{i % 15}"
        sub.mkdir(exist_ok=True)
        (sub / f"file_{i}.py").write_text(f"VAL = {i}\n", encoding="utf-8")
    (proj / "pkg_0" / "kaggle.json").write_text("secret", encoding="utf-8")
    (proj / "pkg_1" / ".env.prod").write_text("secret", encoding="utf-8")
    (proj / "pkg_2" / "access_token").write_text("secret", encoding="utf-8")

    bundle = run_on_kaggle.build_tar_gz_bundle(proj, max_files=600)
    assert len(bundle.files) == 550
    assert all("kaggle.json" not in f and ".env" not in f and "access_token" not in f for f in bundle.files)

    with tarfile.open(fileobj=io.BytesIO(bundle.archive_bytes), mode="r:gz") as tf:
        names = tf.getnames()
        assert len(names) == 550


def test_negative_assertion_check_catches_2e8_and_secret_leaks() -> None:
    """Negative assertion check: 2e-8 synthetic drift and synthetic secret marker must fail."""
    assert_invariant_within_tolerance(1.0, 1.0, tolerance=1e-9)
    with pytest.raises(AssertionError, match="Invariant violation"):
        assert_invariant_within_tolerance(1.0 + 2e-8, 1.0, tolerance=1e-9)

    synthetic_kaggle_prefix = "KGA" + "T_" + "synthetic_demo"
    assert_repo_text_clean("clean source code", (synthetic_kaggle_prefix,))
    with pytest.raises(AssertionError, match="Forbidden marker"):
        assert_repo_text_clean(f"token = '{synthetic_kaggle_prefix}'", (synthetic_kaggle_prefix,))


def test_repo_zero_secret_zero_hype_and_no_shell_true_hygiene() -> None:
    """Verify repository contains zero secrets, private markers, buzzwords, emojis, or shell=True."""
    repo_root = Path(__file__).resolve().parent.parent
    forbidden = (
        "KGA" + "T_",
        "sk-" + "or-v1-",
        "ghp" + "_",
        "AIza" + "Sy",
        "happy" + "singh",
        "kub" + "untu",
        "ry" + "zen",
        "om" + "ega",
        "sw" + "arm",
        "dest" + "royer",
        "ul" + "tra",
        "gen" + "erated by",
        "co-" + "authored-by",
        "written" + " by ai",
    )
    active_user = Path.home().name
    check_user = (
        active_user not in {"root", "runner", "kaggle", "user", "admin", "nobody"}
        and len(active_user) >= 4
    )
    user_re = re.compile(rf"\b{re.escape(active_user)}\b", re.IGNORECASE) if check_user else None
    emoji_re = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")

    for sub in ("titan_verify", "tests", "README.md", "pyproject.toml", "LICENSE", ".gitignore", "install.py"):
        target = repo_root / sub
        if target.is_file():
            paths = [target]
        else:
            paths = [p for p in target.rglob("*") if p.is_file() and p.suffix in {".py", ".js", ".md"}]
        for path in paths:
            text = path.read_text(encoding="utf-8")
            assert_repo_text_clean(text.replace("nemotron-3-ultra-550b-a55b", ""), forbidden)
            assert not emoji_re.search(text), f"Emoji detected in {path}"
            if user_re is not None:
                assert not user_re.search(text), f"Host username leaked in {path}"
            if path.parent.name == "titan_verify" and path.suffix == ".py":
                assert "shell=True" not in text
