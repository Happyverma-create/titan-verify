"""Titan-Verify (Crysta v6): verification protocol, AST indexer, local runner, mutator, and critic bridge."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

__version__ = "0.6.0"

_EXPORTS: dict[str, tuple[str, str]] = {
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
    "CRYSTA_V6_RULES": ("titan_verify.rules", "CRYSTA_V6_RULES"),
    "RULES_VERSION": ("titan_verify.rules", "RULES_VERSION"),
    "build_mcp_servers": ("titan_verify.rules", "build_mcp_servers"),
    "render_cursor_mdc": ("titan_verify.rules", "render_cursor_mdc"),
    "BundleResult": ("titan_verify.run_on_kaggle", "BundleResult"),
    "KaggleAuth": ("titan_verify.run_on_kaggle", "KaggleAuth"),
    "KaggleJobResult": ("titan_verify.run_on_kaggle", "KaggleJobResult"),
    "build_tar_gz_bundle": ("titan_verify.run_on_kaggle", "build_tar_gz_bundle"),
    "resolve_kaggle_credentials": ("titan_verify.run_on_kaggle", "resolve_kaggle_credentials"),
    "run_kaggle_job": ("titan_verify.run_on_kaggle", "run_kaggle_job"),
}

if TYPE_CHECKING:
    from titan_verify.installer import PlatformInfo, detect_platform, install_all
    from titan_verify.kaggle_critic import CriticResult, run_critic
    from titan_verify.local_runner import CheckStepResult, LocalRunReport, run_local_checks
    from titan_verify.mutator import MutantOutcome, MutantSpec, MutationReport, run_mutation_suite
    from titan_verify.repo_map import CallEdge, FileIndex, RepoMap, SymbolDef, build_repo_map
    from titan_verify.rules import (
        CRYSTA_V6_RULES,
        RULES_VERSION,
        build_mcp_servers,
        render_cursor_mdc,
    )
    from titan_verify.run_on_kaggle import (
        BundleResult,
        KaggleAuth,
        KaggleJobResult,
        build_tar_gz_bundle,
        resolve_kaggle_credentials,
        run_kaggle_job,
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
    "CRYSTA_V6_RULES",
    "RULES_VERSION",
    "BundleResult",
    "CallEdge",
    "CheckStepResult",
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
    "SymbolDef",
    "__version__",
    "build_mcp_servers",
    "build_repo_map",
    "build_tar_gz_bundle",
    "detect_platform",
    "install_all",
    "render_cursor_mdc",
    "resolve_kaggle_credentials",
    "run_critic",
    "run_kaggle_job",
    "run_local_checks",
    "run_mutation_suite",
]
