"""Titan-Verify (VINCE V8): verification protocol, AST indexer, local runner, mutator, critic, corpus, and QLoRA trainer."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

__version__ = "15.1.0"

_EXPORTS: dict[str, tuple[str, str]] = {
    "CorpusRecord": ("titan_verify.corpus", "CorpusRecord"),
    "anonymize_text": ("titan_verify.corpus", "anonymize_text"),
    "append_record": ("titan_verify.corpus", "append_record"),
    "make_record": ("titan_verify.corpus", "make_record"),
    "seed_corpus": ("titan_verify.corpus", "seed_corpus"),
    "TrainConfig": ("titan_verify.gpu_trainer", "TrainConfig"),
    "TrainResult": ("titan_verify.gpu_trainer", "TrainResult"),
    "publish_kaggle_dataset": ("titan_verify.gpu_trainer", "publish_kaggle_dataset"),
    "run_qlora_training": ("titan_verify.gpu_trainer", "run_qlora_training"),
    "PlatformInfo": ("titan_verify.installer", "PlatformInfo"),
    "detect_platform": ("titan_verify.installer", "detect_platform"),
    "install_all": ("titan_verify.installer", "install_all"),
    "CriticResult": ("titan_verify.kaggle_critic", "CriticResult"),
    "run_critic": ("titan_verify.kaggle_critic", "run_critic"),
    "CheckStepResult": ("titan_verify.local_runner", "CheckStepResult"),
    "LocalRunReport": ("titan_verify.local_runner", "LocalRunReport"),
    "run_local_checks": ("titan_verify.local_runner", "run_local_checks"),
    "MutantOutcome": ("titan_verify.mutator", "MutantOutcome"),
    "MutantSpec": ("titan_verify.mutator", "MutantSpec"),
    "MutationReport": ("titan_verify.mutator", "MutationReport"),
    "run_mutation_suite": ("titan_verify.mutator", "run_mutation_suite"),
    "CallEdge": ("titan_verify.repo_map", "CallEdge"),
    "FileIndex": ("titan_verify.repo_map", "FileIndex"),
    "RepoMap": ("titan_verify.repo_map", "RepoMap"),
    "SymbolDef": ("titan_verify.repo_map", "SymbolDef"),
    "build_repo_map": ("titan_verify.repo_map", "build_repo_map"),
    "CRYSTA_V6_2_RULES": ("titan_verify.rules", "CRYSTA_V6_2_RULES"),
    "CRYSTA_V6_RULES": ("titan_verify.rules", "CRYSTA_V6_RULES"),
    "RULES_VERSION": ("titan_verify.rules", "RULES_VERSION"),
    "SKILL_MAP": ("titan_verify.rules", "SKILL_MAP"),
    "SkillSpec": ("titan_verify.rules", "SkillSpec"),
    "TITAN_END_MARKER": ("titan_verify.rules", "TITAN_END_MARKER"),
    "TITAN_START_MARKER": ("titan_verify.rules", "TITAN_START_MARKER"),
    "VINCE_V8_RULES": ("titan_verify.rules", "VINCE_V8_RULES"),
    "VINCE_V8_SKILLS": ("titan_verify.rules", "VINCE_V8_SKILLS"),
    "build_mcp_servers": ("titan_verify.rules", "build_mcp_servers"),
    "merge_fenced_rules": ("titan_verify.rules", "merge_fenced_rules"),
    "render_cursor_mdc": ("titan_verify.rules", "render_cursor_mdc"),
    "render_fenced_rules": ("titan_verify.rules", "render_fenced_rules"),
    "render_skill_md": ("titan_verify.rules", "render_skill_md"),
    "render_stop_hook_script": ("titan_verify.rules", "render_stop_hook_script"),
    "BundleResult": ("titan_verify.run_on_kaggle", "BundleResult"),
    "KaggleAuth": ("titan_verify.run_on_kaggle", "KaggleAuth"),
    "KaggleJobResult": ("titan_verify.run_on_kaggle", "KaggleJobResult"),
    "build_tar_gz_bundle": ("titan_verify.run_on_kaggle", "build_tar_gz_bundle"),
    "resolve_kaggle_credentials": ("titan_verify.run_on_kaggle", "resolve_kaggle_credentials"),
    "run_kaggle_job": ("titan_verify.run_on_kaggle", "run_kaggle_job"),
    "validate_dataset_sources": ("titan_verify.run_on_kaggle", "validate_dataset_sources"),
}

if TYPE_CHECKING:
    from titan_verify.corpus import (
        CorpusRecord,
        anonymize_text,
        append_record,
        make_record,
        seed_corpus,
    )
    from titan_verify.gpu_trainer import (
        TrainConfig,
        TrainResult,
        publish_kaggle_dataset,
        run_qlora_training,
    )
    from titan_verify.installer import PlatformInfo, detect_platform, install_all
    from titan_verify.kaggle_critic import CriticResult, run_critic
    from titan_verify.local_runner import CheckStepResult, LocalRunReport, run_local_checks
    from titan_verify.mutator import MutantOutcome, MutantSpec, MutationReport, run_mutation_suite
    from titan_verify.repo_map import CallEdge, FileIndex, RepoMap, SymbolDef, build_repo_map
    from titan_verify.rules import (
        CRYSTA_V6_2_RULES,
        CRYSTA_V6_RULES,
        RULES_VERSION,
        SKILL_MAP,
        TITAN_END_MARKER,
        TITAN_START_MARKER,
        VINCE_V8_RULES,
        VINCE_V8_SKILLS,
        SkillSpec,
        build_mcp_servers,
        merge_fenced_rules,
        render_cursor_mdc,
        render_fenced_rules,
        render_skill_md,
        render_stop_hook_script,
    )
    from titan_verify.run_on_kaggle import (
        BundleResult,
        KaggleAuth,
        KaggleJobResult,
        build_tar_gz_bundle,
        resolve_kaggle_credentials,
        run_kaggle_job,
        validate_dataset_sources,
    )


def __getattr__(name: str) -> Any:
    """Lazily load public symbols so ``python -m titan_verify.<mod>`` avoids runpy warnings."""
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_name, attr_name = target
    module = importlib.import_module(mod_name)
    value = getattr(module, attr_name)
    globals()[name] = value
    return value


__all__ = [
    "CRYSTA_V6_2_RULES",
    "CRYSTA_V6_RULES",
    "RULES_VERSION",
    "SKILL_MAP",
    "TITAN_END_MARKER",
    "TITAN_START_MARKER",
    "VINCE_V8_RULES",
    "VINCE_V8_SKILLS",
    "BundleResult",
    "CallEdge",
    "CheckStepResult",
    "CorpusRecord",
    "CriticResult",
    "FileIndex",
    "KaggleAuth",
    "KaggleJobResult",
    "LocalRunReport",
    "MutantOutcome",
    "MutantSpec",
    "MutationReport",
    "PlatformInfo",
    "RepoMap",
    "SkillSpec",
    "SymbolDef",
    "TrainConfig",
    "TrainResult",
    "__version__",
    "anonymize_text",
    "append_record",
    "build_mcp_servers",
    "build_repo_map",
    "build_tar_gz_bundle",
    "detect_platform",
    "install_all",
    "make_record",
    "merge_fenced_rules",
    "publish_kaggle_dataset",
    "render_cursor_mdc",
    "render_fenced_rules",
    "render_skill_md",
    "render_stop_hook_script",
    "resolve_kaggle_credentials",
    "run_critic",
    "run_kaggle_job",
    "run_local_checks",
    "run_mutation_suite",
    "run_qlora_training",
    "seed_corpus",
    "validate_dataset_sources",
]
