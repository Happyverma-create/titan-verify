"""Unit tests for specialist tiering, corpus scoring, repair prompts, and Kaggle cfg."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from titan_verify import fusion, kaggle_critic
from titan_verify.adaptive_routing import (
    DEFAULT_KAGGLE_CPU_MODEL,
    DEFAULT_KAGGLE_GPU_MODEL,
    ModelTier,
    build_redteam_repair_prompt,
    compute_corpus_scores,
    rank_candidates_for_role,
    resolve_kaggle_models,
    select_tier_for_role,
)


def test_role_tier_selection() -> None:
    assert select_tier_for_role("invariants") is ModelTier.HEAVY
    assert select_tier_for_role("arbiter") is ModelTier.HEAVY
    assert select_tier_for_role("red_team") is ModelTier.FAST_REDTEAM
    assert select_tier_for_role("boundaries") is ModelTier.FAST_REDTEAM


def test_corpus_scores_and_corrupt_jsonl_safety(tmp_path: Path) -> None:
    corpus = tmp_path / "training_corpus.jsonl"
    good_entry = {
        "critics": [
            {
                "provider": "cohere",
                "model": "command-a-plus-05-2026",
                "defects": [{"file": "a.go", "line": 10}],
                "elapsed_s": 8.0,
            },
            {
                "provider": "requesty",
                "model": "slow-model",
                "error": "read timeout",
                "elapsed_s": 75.0,
            },
        ],
        "red_team_results": [
            {
                "provider": "openrouter",
                "model": "recursive/flint-v1.1:free",
                "error": "",
            }
        ],
    }
    corpus.write_text(
        json.dumps(good_entry) + "\n{broken json\n" + json.dumps(good_entry) + "\n",
        encoding="utf-8",
    )
    scores = compute_corpus_scores(corpus)
    assert scores[("cohere", "command-a-plus-05-2026")] > scores[("requesty", "slow-model")]
    assert scores[("openrouter", "recursive/flint-v1.1:free")] >= 0.5


def test_rank_candidates_heavy_vs_redteam() -> None:
    pool = [
        ("openrouter", "recursive/flint-v1.1:free"),
        ("cohere", "command-a-plus-05-2026"),
        ("nvidia-nim", "moonshotai/kimi-k3.1-pro"),
        ("groq", "qwen/qwen3.8-27b"),
    ]
    heavy = rank_candidates_for_role(pool, "arbiter", adaptive=False)
    redteam = rank_candidates_for_role(pool, "red-team", adaptive=False)
    assert heavy[0] == ("cohere", "command-a-plus-05-2026")
    assert redteam[0] == ("groq", "qwen/qwen3.8-27b")


def test_build_redteam_repair_prompt_languages() -> None:
    go_p = build_redteam_repair_prompt("go", "package p", "imported and not used: bytes")
    py_p = build_redteam_repair_prompt("python", "def f(:", "SyntaxError")
    assert "*_test.go" in go_p and "bytes" in go_p
    assert "Python" in py_p and "SyntaxError" in py_p


def test_resolve_kaggle_models_precedence() -> None:
    assert resolve_kaggle_models(env={}) == (
        DEFAULT_KAGGLE_GPU_MODEL,
        DEFAULT_KAGGLE_CPU_MODEL,
    )
    assert resolve_kaggle_models(
        env={"TITAN_KAGGLE_GPU_MODEL": "gemma4:26b", "TITAN_KAGGLE_CPU_MODEL": "qwen3:8b"}
    ) == ("gemma4:26b", "qwen3:8b")
    assert resolve_kaggle_models(
        gpu_model="qwen3-coder:30b",
        env={"TITAN_KAGGLE_GPU_MODEL": "gemma4:26b"},
    ) == ("qwen3-coder:30b", DEFAULT_KAGGLE_CPU_MODEL)


def test_fusion_rotated_schedule_respects_role_tiers_and_rotation() -> None:
    by_provider = [
        [
            fusion.Candidate("openrouter", "u", "k", "recursive/flint-v1.1:free", 45),
            fusion.Candidate("openrouter", "u", "k", "nvidia/nemotron-3.5-super-vl:free", 45),
        ],
        [
            fusion.Candidate("nvidia-nim", "u", "k", "moonshotai/kimi-k3.1-pro", 90),
            fusion.Candidate("nvidia-nim", "u", "k", "nvidia/nemotron-3.5-lightning-30b-a3b", 90),
        ],
        [
            fusion.Candidate("cohere", "u", "k", "command-a-plus-05-2026", 75),
        ],
    ]
    heavy = fusion._build_rotated_schedule(by_provider, 0, role="invariants", adaptive=False)
    redteam = fusion._build_rotated_schedule(by_provider, 0, role="red_team", adaptive=False)
    redteam_shifted = fusion._build_rotated_schedule(by_provider, 1, role="red_team", adaptive=False)

    assert heavy[0].model == "command-a-plus-05-2026"
    assert redteam[0].model == "nvidia/nemotron-3.5-super-vl:free"
    assert redteam_shifted[0].provider != redteam[0].provider


def test_python_redteam_one_shot_syntax_repair(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "sample_mod.py").write_text("def ok():\n    return 1\n", encoding="utf-8")
    cand = fusion.Candidate("groq", "u", "k", "qwen/qwen3.8-27b", 30)
    calls = {"n": 0}

    def fake_post(**kwargs: Any) -> tuple[fusion.Candidate, str]:
        calls["n"] += 1
        if calls["n"] == 1:
            return cand, "```python\ndef broken(:\n    pass\n```"
        assert "invalid syntax" in str(kwargs["user_prompt"]).lower()
        return cand, "```python\nimport sample_mod\nassert sample_mod.ok() == 1\n```"

    monkeypatch.setattr(fusion, "_post_chat_with_failover", fake_post)
    res = fusion._run_red_team_attack(
        candidates=[cand],
        code_context="def ok(): return 1",
        spec="returns 1",
        workdir=tmp_path,
        target_module="sample_mod",
        target_language="python",
    )
    assert calls["n"] == 2
    assert not res.error
    assert res.exit_code == 0


def test_go_redteam_one_shot_compile_repair(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "go.mod").write_text("module example.com/demo\n\ngo 1.22\n", encoding="utf-8")
    target = tmp_path / "demo.go"
    target.write_text("package demo\n\nfunc Ok() int { return 1 }\n", encoding="utf-8")
    cand = fusion.Candidate("openrouter", "u", "k", "recursive/flint-v1.1:free", 45)
    calls = {"llm": 0, "sub": 0}

    def fake_post(**kwargs: Any) -> tuple[fusion.Candidate, str]:
        calls["llm"] += 1
        if calls["llm"] == 1:
            return cand, '```go\npackage demo\nimport "bytes"\nfunc TestRedTeamA(t *testing.T) {}\n```'
        assert "imported and not used" in str(kwargs["user_prompt"])
        return cand, '```go\npackage demo\nimport "testing"\nfunc TestRedTeamA(t *testing.T) {}\n```'

    def fake_sub(cmd: list[str], **kwargs: Any) -> SimpleNamespace:
        calls["sub"] += 1
        if "-c" in cmd and calls["sub"] == 1:
            return SimpleNamespace(returncode=1, stdout="", stderr='imported and not used: "bytes"')
        return SimpleNamespace(returncode=0, stdout="PASS", stderr="")

    monkeypatch.setattr(shutil, "which", lambda _name: "/usr/bin/go")
    monkeypatch.setattr(fusion, "_post_chat_with_failover", fake_post)
    monkeypatch.setattr(fusion, "_run_capped_subprocess", fake_sub)
    res = fusion._run_red_team_go(
        candidates=[cand],
        code_context=target.read_text(encoding="utf-8"),
        spec="returns 1",
        workdir=tmp_path,
        target_files=(target,),
    )
    assert calls["llm"] == 2
    assert calls["sub"] == 3
    assert not res.error


def test_kaggle_critic_cli_model_override_flags() -> None:
    args = kaggle_critic.build_parser().parse_args(
        ["sample.py", "--gpu-model", "gemma4:26b", "--cpu-model", "qwen3:8b"]
    )
    assert args.gpu_model == "gemma4:26b"
    assert args.cpu_model == "qwen3:8b"
