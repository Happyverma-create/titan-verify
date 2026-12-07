"""TDD tests for Kaggle Dual-T4 QLoRA trainer and private dataset publisher (titan-train)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from titan_verify import corpus, gpu_trainer, run_on_kaggle


def test_dry_run_generates_qlora_script_without_kaggle_calls(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """--dry-run emits a valid Dual-T4 QLoRA script + Modelfile export without hitting Kaggle."""
    corpus_file = tmp_path / "training_corpus.jsonl"
    corpus.seed_corpus(corpus_file)

    def fail_kaggle(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("Kaggle CLI/API must not run during --dry-run")

    monkeypatch.setattr(gpu_trainer, "run_kaggle_job", fail_kaggle)
    monkeypatch.setattr(gpu_trainer, "publish_kaggle_dataset", fail_kaggle)

    cfg = gpu_trainer.TrainConfig(
        corpus_path=corpus_file,
        dataset_sources=("alice/crysta-critic-weights",),
        publish_dataset=True,
    )
    res = gpu_trainer.run_qlora_training(cfg, dry_run=True, username="alice")
    assert res.dry_run is True
    assert res.corpus_count >= 15
    assert res.dataset_id == "alice/crysta-critic-weights"
    assert res.kaggle_result is None
    assert res.published_dataset is False

    compile(res.script_text, "<qlora_trainer>", "exec")
    assert "Qwen/Qwen2.5-Coder-7B-Instruct" in res.script_text
    assert "BitsAndBytesConfig" in res.script_text
    assert "load_in_4bit=True" in res.script_text
    assert "torch.float16" in res.script_text
    assert "LoraConfig" in res.script_text
    assert "SFTTrainer" in res.script_text
    assert "/kaggle/input" in res.script_text
    assert "crysta-critic-lora" in res.script_text
    assert "Modelfile" in res.script_text
    assert "shell=True" not in res.script_text

    # CLI --dry-run exits 0 even without Kaggle credentials.
    monkeypatch.delenv("KAGGLE_USERNAME", raising=False)
    monkeypatch.delenv("KAGGLE_KEY", raising=False)
    monkeypatch.delenv("KAGGLE_API_TOKEN", raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    rc = gpu_trainer.main(
        [
            "--corpus",
            str(corpus_file),
            "--dataset",
            "alice/crysta-critic-weights",
            "--dry-run",
        ]
    )
    assert rc == 0


def test_run_qlora_training_pushes_gpu_job_and_versions_private_dataset(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pushes GPU QLoRA job with dataset_sources and creates/versions a private Kaggle dataset."""
    corpus_file = tmp_path / "training_corpus.jsonl"
    corpus.seed_corpus(corpus_file)

    kaggle_dir = tmp_path / ".kaggle"
    kaggle_dir.mkdir()
    (kaggle_dir / "kaggle.json").write_text(
        json.dumps({"username": "alice", "key": "dummy-secret"}),
        encoding="utf-8",
    )

    out_dir = tmp_path / "kaggle_out"
    adapter_dir = out_dir / "crysta-critic-lora"
    adapter_dir.mkdir(parents=True)
    (adapter_dir / "adapter_config.json").write_text('{"peft_type":"LORA"}', encoding="utf-8")
    (out_dir / "Modelfile").write_text(gpu_trainer.build_modelfile(), encoding="utf-8")

    job_calls: list[dict[str, Any]] = []

    def fake_run_kaggle_job(**kwargs: Any) -> run_on_kaggle.KaggleJobResult:
        job_calls.append(kwargs)
        return run_on_kaggle.KaggleJobResult(
            returncode=0,
            status="complete",
            kernel_id="alice/titan-verify-qlora-trainer",
            output_dir=out_dir,
            log_text="Training complete. Saved crysta-critic-lora and Modelfile.",
        )

    cli_calls: list[list[str]] = []

    def fake_subprocess_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        cli_calls.append(cmd)
        if "status" in cmd:
            # First simulate dataset does not exist yet -> create
            return subprocess.CompletedProcess(cmd, returncode=1, stdout="", stderr="404")
        return subprocess.CompletedProcess(cmd, returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(gpu_trainer, "run_kaggle_job", fake_run_kaggle_job)
    monkeypatch.setattr(gpu_trainer, "find_kaggle_command", lambda: ["kaggle"])
    monkeypatch.setattr(subprocess, "run", fake_subprocess_run)

    cfg = gpu_trainer.TrainConfig(
        corpus_path=corpus_file,
        dataset_sources=("alice/crysta-critic-weights",),
        publish_dataset=True,
    )
    res = gpu_trainer.run_qlora_training(
        cfg,
        kaggle_dir=kaggle_dir,
        output_dir=out_dir,
    )
    assert res.dry_run is False
    assert res.published_dataset is True
    assert res.dataset_id == "alice/crysta-critic-weights"
    assert len(job_calls) == 1
    assert job_calls[0]["gpu"] is True
    assert job_calls[0]["dataset_sources"] == ("alice/crysta-critic-weights",)

    meta_file = out_dir / "dataset-metadata.json"
    assert meta_file.is_file()
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    assert meta["id"] == "alice/crysta-critic-weights"
    assert any("create" in c for c in cli_calls)
    assert all("--public" not in c for c in cli_calls)

    # Second run where dataset already exists -> versions instead of create.
    cli_calls.clear()

    def fake_subprocess_version(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        cli_calls.append(cmd)
        return subprocess.CompletedProcess(cmd, returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_subprocess_version)
    ds_id = gpu_trainer.publish_kaggle_dataset(
        out_dir,
        dataset_slug="crysta-critic-weights",
        kaggle_dir=kaggle_dir,
    )
    assert ds_id == "alice/crysta-critic-weights"
    assert any("version" in c for c in cli_calls)


def test_auto_train_threshold_async_push_and_state_reset(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """--auto skips below 10 untrained pairs, preserves state on --dry-run, and async-pushes at >=10 or --force."""
    corpus_file = tmp_path / ".titan-verify" / "training_corpus.jsonl"
    state_file = corpus_file.with_name("corpus_state.json")
    corpus.seed_corpus(corpus_file)

    assert json.loads(state_file.read_text(encoding="utf-8"))["untrained_count"] == 0

    kaggle_dir = tmp_path / ".kaggle"
    kaggle_dir.mkdir()
    (kaggle_dir / "kaggle.json").write_text(
        json.dumps({"username": "alice", "key": "dummy-secret"}),
        encoding="utf-8",
    )

    push_calls: list[dict[str, Any]] = []

    def fake_run_kaggle_job(**kwargs: Any) -> run_on_kaggle.KaggleJobResult:
        push_calls.append(kwargs)
        return run_on_kaggle.KaggleJobResult(
            returncode=0,
            status="pushed_async",
            kernel_id="alice/titan-verify-qlora-trainer",
            output_dir=tmp_path / "out",
            log_text="pushed asynchronously",
        )

    monkeypatch.setattr(gpu_trainer, "run_kaggle_job", fake_run_kaggle_job)

    # 9 records (below threshold 10) -> --auto must skip without pushing.
    for idx in range(9):
        rec = corpus.make_record(
            spec=f"Invariant {idx}",
            buggy_snippet=f"x = {idx}",
            defect_report=f"Defect {idx}",
            fixed_snippet=f"x = max(0, {idx})",
            category="logic",
            source="cli",
        )
        corpus.append_record(rec, corpus_file)

    assert json.loads(state_file.read_text(encoding="utf-8"))["untrained_count"] == 9
    cfg = gpu_trainer.TrainConfig(corpus_path=corpus_file, state_path=state_file)
    res_skip = gpu_trainer.run_qlora_training(cfg, auto=True, kaggle_dir=kaggle_dir)
    assert res_skip.triggered is False
    assert push_calls == []
    assert json.loads(state_file.read_text(encoding="utf-8"))["untrained_count"] == 9

    # 10th record hits threshold=10; --dry-run triggers generation but preserves state & makes zero Kaggle calls.
    rec10 = corpus.make_record(
        spec="Invariant 9",
        buggy_snippet="x = 9",
        defect_report="Defect 9",
        fixed_snippet="x = max(0, 9)",
        category="logic",
        source="cli",
    )
    corpus.append_record(rec10, corpus_file)
    assert json.loads(state_file.read_text(encoding="utf-8"))["untrained_count"] == 10

    res_dry = gpu_trainer.run_qlora_training(cfg, auto=True, dry_run=True, kaggle_dir=kaggle_dir)
    assert res_dry.triggered is True
    assert res_dry.dry_run is True
    assert push_calls == []
    assert json.loads(state_file.read_text(encoding="utf-8"))["untrained_count"] == 10

    # Live --auto pushes non-blocking Dual-T4 GPU job and resets untrained_count to 0.
    rc = gpu_trainer.main(
        [
            "--auto",
            "--corpus",
            str(corpus_file),
            "--kaggle-dir",
            str(kaggle_dir),
        ]
    )
    assert rc == 0
    assert len(push_calls) == 1
    assert push_calls[0]["gpu"] is True
    assert push_calls[0]["async_push"] is True
    assert json.loads(state_file.read_text(encoding="utf-8"))["untrained_count"] == 0
    assert json.loads(state_file.read_text(encoding="utf-8"))["trained_runs"] == 1

    # --force triggers async push even when untrained_count == 0 and increments trained_runs.
    res_force = gpu_trainer.run_qlora_training(
        cfg,
        auto=True,
        force=True,
        kaggle_dir=kaggle_dir,
    )
    assert res_force.triggered is True
    assert res_force.async_push is True
    assert len(push_calls) == 2
    assert json.loads(state_file.read_text(encoding="utf-8"))["trained_runs"] == 2

    # Pending async kernel completion syncs outputs and publishes private dataset.
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(gpu_trainer, "find_kaggle_command", lambda: ["kaggle"])
    published_calls: list[Path] = []

    def fake_publish(out_dir: Path, **kwargs: Any) -> str:
        published_calls.append(out_dir)
        return "alice/crysta-critic-weights"

    monkeypatch.setattr(gpu_trainer, "publish_kaggle_dataset", fake_publish)

    def fake_sync_subproc(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if "status" in cmd:
            return subprocess.CompletedProcess(cmd, returncode=0, stdout="complete", stderr="")
        out_p = Path(cmd[cmd.index("-p") + 1])
        (out_p / "Modelfile").write_text("FROM qwen2.5-coder:7b\n", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, returncode=0, stdout="downloaded", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_sync_subproc)
    pending_state = json.loads(state_file.read_text(encoding="utf-8"))
    assert gpu_trainer._try_sync_pending_kernel(
        pending_state,
        dataset_slug="crysta-critic-weights",
        kaggle_dir=kaggle_dir,
        username="alice",
    ) == "alice/crysta-critic-weights"
    assert len(published_calls) == 1
    assert pending_state["pending_kernel_id"] is None

    # Failed download returncode != 0 must not publish.
    pending_state["pending_kernel_id"] = "alice/titan-verify-qlora-trainer"
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(
            cmd,
            returncode=0 if "status" in cmd else 1,
            stdout="complete" if "status" in cmd else "",
            stderr="err",
        ),
    )
    assert (
        gpu_trainer._try_sync_pending_kernel(
            pending_state,
            dataset_slug="crysta-critic-weights",
            kaggle_dir=kaggle_dir,
            username="alice",
        )
        is None
    )
    assert len(published_calls) == 1
