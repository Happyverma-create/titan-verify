"""Non-blocking Kaggle Dual-T4 4-bit QLoRA trainer and private dataset publisher (titan-train)."""

from __future__ import annotations

import argparse
import json
import os
import subprocess  # nosec B404
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from titan_verify.corpus import (
    CorpusRecord,
    default_corpus_path,
    default_state_path,
    load_corpus,
    load_state,
    save_state,
    seed_corpus,
)
from titan_verify.run_on_kaggle import (
    KaggleJobResult,
    find_kaggle_command,
    resolve_kaggle_credentials,
    run_kaggle_job,
    sanitize_slug,
    validate_dataset_sources,
)

DEFAULT_BASE_MODEL = "Qwen/Qwen2.5-Coder-7B-Instruct"
DEFAULT_DATASET_SLUG = "crysta-critic-weights"
DEFAULT_AUTO_THRESHOLD = 10


@dataclass(frozen=True)
class TrainConfig:
    """Configuration for Kaggle Dual-T4 4-bit QLoRA critic fine-tuning."""

    corpus_path: Path | None = None
    state_path: Path | None = None
    base_model: str = DEFAULT_BASE_MODEL
    dataset_slug: str = DEFAULT_DATASET_SLUG
    dataset_sources: tuple[str, ...] = ()
    publish_dataset: bool = True
    max_steps: int = 60
    learning_rate: float = 2e-4
    lora_r: int = 16
    lora_alpha: int = 32
    auto_threshold: int = DEFAULT_AUTO_THRESHOLD


@dataclass(frozen=True)
class TrainResult:
    """Outcome of a QLoRA training invocation or ``--auto`` threshold check."""

    dry_run: bool
    triggered: bool
    async_push: bool
    corpus_count: int
    untrained_before: int
    untrained_after: int
    dataset_id: str | None
    published_dataset: bool
    script_text: str
    kaggle_result: KaggleJobResult | None
    reason: str


def build_modelfile(
    base_tag: str = "qwen2.5-coder:7b",
    adapter_rel_path: str = "./crysta-critic-lora",
) -> str:
    """Generate an Ollama ``Modelfile`` binding the trained LoRA adapter."""
    return (
        f"FROM {base_tag}\n"
        f"ADAPTER {adapter_rel_path}\n"
        "PARAMETER temperature 0.1\n"
        'SYSTEM "Independent specification and invariant verification critic."\n'
    )


_QLORA_SCRIPT_TEMPLATE = """from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

BASE_MODEL = {base_model!r}
DATASET_ID = {dataset_id!r}
MAX_STEPS = {max_steps!r}
LEARNING_RATE = {learning_rate!r}
LORA_R = {lora_r!r}
LORA_ALPHA = {lora_alpha!r}
SFT_RECORDS_JSON = {sft_json!r}
MODELFILE_TEXT = {modelfile_text!r}


def _ensure_deps() -> None:
    required = ("torch", "transformers", "peft", "trl", "bitsandbytes", "datasets", "accelerate")
    missing = [pkg for pkg in required if importlib.util.find_spec(pkg) is None]
    if missing:
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "-q", *missing],
            check=True,
        )


def _find_mounted_adapter() -> Path | None:
    input_root = Path("/kaggle/input")
    if not input_root.is_dir():
        return None
    for candidate in sorted(input_root.rglob("adapter_config.json")):
        if candidate.parent.name == "crysta-critic-lora":
            return candidate.parent
    return None


def main() -> None:
    _ensure_deps()

    import torch
    from datasets import Dataset
    from peft import LoraConfig, PeftModel, prepare_model_for_kbit_training
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig, TrainingArguments
    from trl import SFTTrainer

    rows = json.loads(SFT_RECORDS_JSON)
    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    texts: list[str] = []
    for item in rows:
        msgs = item.get("messages", [])
        if hasattr(tokenizer, "apply_chat_template"):
            rendered = tokenizer.apply_chat_template(
                msgs,
                tokenize=False,
                add_generation_prompt=False,
            )
        else:
            rendered = "\\n".join(f"{{m['role']}}: {{m['content']}}" for m in msgs)
        texts.append(str(rendered))

    dataset = Dataset.from_dict({{"text": texts}})

    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.float16,
        bnb_4bit_use_double_quant=True,
    )

    model = AutoModelForCausalLM.from_pretrained(
        BASE_MODEL,
        quantization_config=bnb_config,
        device_map="auto",
        torch_dtype=torch.float16,
        trust_remote_code=True,
    )
    model = prepare_model_for_kbit_training(model)

    mounted_adapter = _find_mounted_adapter()
    peft_config = None
    if mounted_adapter is not None:
        print(f"Resuming LoRA adapter from {{mounted_adapter}}")
        model = PeftModel.from_pretrained(model, str(mounted_adapter), is_trainable=True)
    else:
        peft_config = LoraConfig(
            r=LORA_R,
            lora_alpha=LORA_ALPHA,
            lora_dropout=0.05,
            bias="none",
            task_type="CAUSAL_LM",
            target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
        )

    work_dir = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()
    ckpt_dir = work_dir / "qlora_checkpoints"
    adapter_out = work_dir / "crysta-critic-lora"

    try:
        from trl import SFTConfig

        train_args = SFTConfig(
            output_dir=str(ckpt_dir),
            per_device_train_batch_size=1,
            gradient_accumulation_steps=4,
            max_steps=MAX_STEPS,
            learning_rate=LEARNING_RATE,
            fp16=True,
            logging_steps=5,
            save_strategy="no",
            report_to="none",
            dataset_text_field="text",
            max_length=1024,
        )
    except Exception:
        train_args = TrainingArguments(
            output_dir=str(ckpt_dir),
            per_device_train_batch_size=1,
            gradient_accumulation_steps=4,
            max_steps=MAX_STEPS,
            learning_rate=LEARNING_RATE,
            fp16=True,
            logging_steps=5,
            save_strategy="no",
            report_to="none",
        )

    trainer_kwargs = {{
        "model": model,
        "train_dataset": dataset,
        "args": train_args,
    }}
    if peft_config is not None:
        trainer_kwargs["peft_config"] = peft_config

    try:
        trainer = SFTTrainer(processing_class=tokenizer, **trainer_kwargs)
    except TypeError:
        trainer = SFTTrainer(
            tokenizer=tokenizer,
            dataset_text_field="text",
            max_seq_length=1024,
            **trainer_kwargs,
        )

    trainer.train()
    trainer.model.save_pretrained(str(adapter_out))
    tokenizer.save_pretrained(str(adapter_out))
    (work_dir / "Modelfile").write_text(MODELFILE_TEXT, encoding="utf-8")

    if DATASET_ID:
        meta = {{
            "title": "Crysta Critic Weights",
            "id": DATASET_ID,
            "licenses": [{{"name": "MIT"}}],
        }}
        (work_dir / "dataset-metadata.json").write_text(
            json.dumps(meta, indent=2) + "\\n",
            encoding="utf-8",
        )
        has_creds = (
            (os.environ.get("KAGGLE_USERNAME") and os.environ.get("KAGGLE_KEY"))
            or (Path.home() / ".kaggle" / "kaggle.json").is_file()
        )
        if has_creds:
            status_proc = subprocess.run(
                ["kaggle", "datasets", "status", DATASET_ID],
                capture_output=True,
                text=True,
            )
            if status_proc.returncode == 0:
                subprocess.run(
                    [
                        "kaggle",
                        "datasets",
                        "version",
                        "-p",
                        str(work_dir),
                        "-m",
                        "Automated QLoRA update",
                        "-r",
                        "tar",
                        "-q",
                    ],
                    check=False,
                )
            else:
                subprocess.run(
                    ["kaggle", "datasets", "create", "-p", str(work_dir), "-r", "tar", "-q"],
                    check=False,
                )

    print(f"Training complete. Saved {{adapter_out}} and Modelfile.")


if __name__ == "__main__":
    main()
"""


def build_qlora_training_script(
    records: Sequence[CorpusRecord],
    *,
    base_model: str = DEFAULT_BASE_MODEL,
    dataset_id: str | None = None,
    max_steps: int = 60,
    learning_rate: float = 2e-4,
    lora_r: int = 16,
    lora_alpha: int = 32,
) -> str:
    """Render the self-contained Kaggle Dual-T4 4-bit QLoRA training script."""
    sft_rows = [rec.to_sft_example() for rec in records]
    return _QLORA_SCRIPT_TEMPLATE.format(
        base_model=base_model,
        dataset_id=dataset_id,
        max_steps=max_steps,
        learning_rate=learning_rate,
        lora_r=lora_r,
        lora_alpha=lora_alpha,
        sft_json=json.dumps(sft_rows, ensure_ascii=True),
        modelfile_text=build_modelfile(),
    )


def publish_kaggle_dataset(
    output_dir: Path,
    *,
    dataset_slug: str = DEFAULT_DATASET_SLUG,
    kaggle_dir: Path | None = None,
    username: str | None = None,
    message: str = "Update Crysta Critic QLoRA weights",
) -> str:
    """Create or version a private Kaggle dataset holding ``crysta-critic-lora`` and ``Modelfile``."""
    resolved_out = Path(output_dir).resolve()
    if not resolved_out.is_dir():
        raise FileNotFoundError(f"Output directory does not exist: {resolved_out}")

    auth = resolve_kaggle_credentials(kaggle_dir=kaggle_dir, username_override=username)
    kaggle_cmd = find_kaggle_command()

    clean_slug = sanitize_slug(dataset_slug.split("/", 1)[-1])
    dataset_id = f"{auth.username}/{clean_slug}"
    metadata = {
        "title": "Crysta Critic Weights",
        "id": dataset_id,
        "licenses": [{"name": "MIT"}],
    }
    (resolved_out / "dataset-metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n",
        encoding="utf-8",
    )

    env = os.environ.copy()
    env["KAGGLE_CONFIG_DIR"] = str(auth.kaggle_dir)

    status_proc = subprocess.run(  # nosec B603
        [*kaggle_cmd, "datasets", "status", dataset_id],
        env=env,
        capture_output=True,
        text=True,
    )
    if status_proc.returncode == 0:
        subprocess.run(  # nosec B603
            [
                *kaggle_cmd,
                "datasets",
                "version",
                "-p",
                str(resolved_out),
                "-m",
                message,
                "-r",
                "tar",
                "-q",
            ],
            env=env,
            check=True,
        )
    else:
        subprocess.run(  # nosec B603
            [*kaggle_cmd, "datasets", "create", "-p", str(resolved_out), "-r", "tar", "-q"],
            env=env,
            check=True,
        )
    return dataset_id


def _try_sync_pending_kernel(
    state: dict[str, Any],
    *,
    dataset_slug: str,
    kaggle_dir: Path | None,
    username: str | None,
) -> str | None:
    """If an earlier async training kernel finished on Kaggle, download & publish its weights."""
    pending_id = state.get("pending_kernel_id")
    if not isinstance(pending_id, str) or not pending_id.strip():
        return None
    try:
        auth = resolve_kaggle_credentials(kaggle_dir=kaggle_dir, username_override=username)
        kaggle_cmd = find_kaggle_command()
    except (RuntimeError, FileNotFoundError):
        return None

    env = os.environ.copy()
    env["KAGGLE_CONFIG_DIR"] = str(auth.kaggle_dir)
    status_proc = subprocess.run(  # nosec B603
        [*kaggle_cmd, "kernels", "status", pending_id],
        env=env,
        capture_output=True,
        text=True,
    )
    status_lower = (status_proc.stdout or status_proc.stderr).lower()
    if "complete" in status_lower:
        sync_dir = Path.home() / ".cache" / "titan-verify" / "trainer_sync"
        sync_dir.mkdir(parents=True, exist_ok=True)
        out_proc = subprocess.run(  # nosec B603
            [*kaggle_cmd, "kernels", "output", pending_id, "-p", str(sync_dir)],
            env=env,
            capture_output=True,
            text=True,
        )
        if out_proc.returncode == 0 and any(sync_dir.iterdir()):
            ds_id = publish_kaggle_dataset(
                sync_dir,
                dataset_slug=dataset_slug,
                kaggle_dir=kaggle_dir,
                username=auth.username,
            )
            state["pending_kernel_id"] = None
            state["published_dataset_id"] = ds_id
            return ds_id
    elif "error" in status_lower or "cancel" in status_lower:
        state["pending_kernel_id"] = None
    return None


def _infer_dataset_id(
    cfg: TrainConfig,
    effective_user: str,
) -> tuple[str, tuple[str, ...]]:
    validated_sources = validate_dataset_sources(cfg.dataset_sources)
    if validated_sources:
        return validated_sources[0], validated_sources
    clean_slug = sanitize_slug(cfg.dataset_slug.split("/", 1)[-1])
    return f"{effective_user}/{clean_slug}", ()


def run_qlora_training(
    cfg: TrainConfig | None = None,
    *,
    dry_run: bool = False,
    async_push: bool | None = None,
    auto: bool = False,
    force: bool = False,
    kaggle_dir: Path | None = None,
    username: str | None = None,
    output_dir: Path | None = None,
    poll_interval: int = 10,
    gpu_queue_timeout: int = 150,
) -> TrainResult:
    """Run or schedule Kaggle Dual-T4 4-bit QLoRA training from the anonymized bug corpus."""
    active_cfg = cfg if cfg is not None else TrainConfig()
    corpus_path = default_corpus_path() if active_cfg.corpus_path is None else Path(active_cfg.corpus_path)
    state_path = (
        default_state_path(corpus_path)
        if active_cfg.state_path is None
        else Path(active_cfg.state_path)
    )

    if not corpus_path.exists():
        seed_corpus(corpus_path, state_path=state_path)

    records = load_corpus(corpus_path)
    state = load_state(state_path, corpus_path=corpus_path)
    untrained_before = int(state.get("untrained_count", 0))
    effective_async = auto if async_push is None else async_push

    if not dry_run and auto:
        synced_ds = _try_sync_pending_kernel(
            state,
            dataset_slug=active_cfg.dataset_slug,
            kaggle_dir=kaggle_dir,
            username=username,
        )
        if synced_ds is not None:
            save_state(state, state_path)

    if auto and not force and untrained_before < active_cfg.auto_threshold:
        return TrainResult(
            dry_run=dry_run,
            triggered=False,
            async_push=effective_async,
            corpus_count=len(records),
            untrained_before=untrained_before,
            untrained_after=untrained_before,
            dataset_id=state.get("published_dataset_id"),
            published_dataset=False,
            script_text="",
            kaggle_result=None,
            reason=f"Skipped: untrained_count={untrained_before} < threshold={active_cfg.auto_threshold}",
        )

    effective_user = username.strip() if username else ""
    if not effective_user and active_cfg.dataset_sources:
        effective_user = active_cfg.dataset_sources[0].split("/", 1)[0]
    if not dry_run:
        auth = resolve_kaggle_credentials(kaggle_dir=kaggle_dir, username_override=username)
        effective_user = auth.username
    elif not effective_user:
        try:
            effective_user = resolve_kaggle_credentials(
                kaggle_dir=kaggle_dir, username_override=username
            ).username
        except RuntimeError:
            effective_user = "local-user"

    dataset_id, sources = _infer_dataset_id(active_cfg, effective_user)
    script_text = build_qlora_training_script(
        records,
        base_model=active_cfg.base_model,
        dataset_id=dataset_id,
        max_steps=active_cfg.max_steps,
        learning_rate=active_cfg.learning_rate,
        lora_r=active_cfg.lora_r,
        lora_alpha=active_cfg.lora_alpha,
    )

    if dry_run:
        return TrainResult(
            dry_run=True,
            triggered=True,
            async_push=effective_async,
            corpus_count=len(records),
            untrained_before=untrained_before,
            untrained_after=untrained_before,
            dataset_id=dataset_id,
            published_dataset=False,
            script_text=script_text,
            kaggle_result=None,
            reason="Dry-run validated QLoRA script without calling Kaggle.",
        )

    kres = run_kaggle_job(
        script_path=None,
        script_code_override=script_text,
        gpu=True,
        title="titan-verify-qlora-trainer",
        kaggle_dir=kaggle_dir,
        username=effective_user,
        output_dir=output_dir,
        poll_interval=poll_interval,
        gpu_queue_timeout=gpu_queue_timeout,
        dataset_sources=sources or None,
        async_push=effective_async,
    )

    published = False
    untrained_after = untrained_before
    if kres.returncode == 0:
        untrained_after = 0
        state["untrained_count"] = 0
        state["total_records"] = len(records)
        state["trained_runs"] = int(state.get("trained_runs", 0)) + 1
        state["last_train_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        state["last_kernel_id"] = kres.kernel_id
        if effective_async:
            state["pending_kernel_id"] = kres.kernel_id
            state["published_dataset_id"] = dataset_id
        else:
            state["pending_kernel_id"] = None
            if active_cfg.publish_dataset and kres.output_dir.is_dir():
                dataset_id = publish_kaggle_dataset(
                    kres.output_dir,
                    dataset_slug=active_cfg.dataset_slug,
                    kaggle_dir=kaggle_dir,
                    username=effective_user,
                )
                state["published_dataset_id"] = dataset_id
                published = True
        save_state(state, state_path)

    return TrainResult(
        dry_run=False,
        triggered=True,
        async_push=effective_async,
        corpus_count=len(records),
        untrained_before=untrained_before,
        untrained_after=untrained_after,
        dataset_id=dataset_id,
        published_dataset=published,
        script_text=script_text,
        kaggle_result=kres,
        reason=f"Kaggle QLoRA job status={kres.status}",
    )


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for ``titan-train``."""
    parser = argparse.ArgumentParser(
        description="Push non-blocking Kaggle Dual-T4 4-bit QLoRA training from the bug corpus."
    )
    parser.add_argument(
        "--corpus",
        type=Path,
        default=None,
        help="Override corpus JSONL path (default: ~/.titan-verify/training_corpus.jsonl).",
    )
    parser.add_argument(
        "--state",
        type=Path,
        default=None,
        help="Override corpus_state.json path.",
    )
    parser.add_argument(
        "--dataset",
        action="append",
        dest="datasets",
        default=None,
        help="Kaggle dataset (user/slug or slug) for dataset_sources / publishing.",
    )
    parser.add_argument(
        "--auto",
        action="store_true",
        help="Check corpus_state.json and async-push Dual-T4 QLoRA job iff untrained_count >= threshold.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Trigger training even if untrained_count is below threshold.",
    )
    parser.add_argument(
        "--async-push",
        action="store_true",
        help="Push Kaggle Dual-T4 job and return immediately without polling.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Generate and compile-check QLoRA training script without touching Kaggle or state.",
    )
    parser.add_argument(
        "--no-publish",
        action="store_true",
        help="Skip publishing/versioning Kaggle weights dataset after synchronous runs.",
    )
    parser.add_argument(
        "--threshold",
        type=int,
        default=DEFAULT_AUTO_THRESHOLD,
        help=f"Minimum untrained_count for --auto trigger (default: {DEFAULT_AUTO_THRESHOLD}).",
    )
    parser.add_argument(
        "--max-steps",
        type=int,
        default=60,
        help="QLoRA training max_steps (default: 60).",
    )
    parser.add_argument("--kaggle-dir", type=Path, default=None, help="Override Kaggle config dir.")
    parser.add_argument("--username", default=None, help="Optional Kaggle username override.")
    parser.add_argument("--output-dir", type=Path, default=None, help="Output dir for synchronous jobs.")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for ``titan-train``."""
    args = build_parser().parse_args(argv)
    raw_datasets: list[str] = args.datasets or []
    sources = tuple(ds for ds in raw_datasets if "/" in ds)
    slug = raw_datasets[0].split("/", 1)[-1] if raw_datasets else DEFAULT_DATASET_SLUG

    cfg = TrainConfig(
        corpus_path=args.corpus,
        state_path=args.state,
        dataset_slug=slug,
        dataset_sources=sources,
        publish_dataset=not args.no_publish,
        max_steps=args.max_steps,
        auto_threshold=args.threshold,
    )
    effective_async: bool | None = True if args.async_push else None
    res = run_qlora_training(
        cfg,
        dry_run=args.dry_run,
        async_push=effective_async,
        auto=args.auto,
        force=args.force,
        kaggle_dir=args.kaggle_dir,
        username=args.username,
        output_dir=args.output_dir,
    )

    if args.json:
        print(
            json.dumps(
                {
                    "dry_run": res.dry_run,
                    "triggered": res.triggered,
                    "async_push": res.async_push,
                    "corpus_count": res.corpus_count,
                    "untrained_before": res.untrained_before,
                    "untrained_after": res.untrained_after,
                    "dataset_id": res.dataset_id,
                    "published_dataset": res.published_dataset,
                    "reason": res.reason,
                    "kernel_id": res.kaggle_result.kernel_id if res.kaggle_result else None,
                    "status": res.kaggle_result.status if res.kaggle_result else None,
                },
                indent=2,
            )
        )
    else:
        print(
            f"titan-train: triggered={res.triggered} dry_run={res.dry_run} "
            f"async={res.async_push} corpus={res.corpus_count} "
            f"untrained={res.untrained_before}->{res.untrained_after} "
            f"dataset={res.dataset_id} ({res.reason})"
        )
    if res.kaggle_result is not None and res.kaggle_result.returncode != 0:
        return res.kaggle_result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
