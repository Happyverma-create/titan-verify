"""Titan Verify: zero-secret, cross-platform adversarial verification & cloud critic bridge."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

__version__ = "0.5.0"

_EXPORTS: dict[str, tuple[str, str]] = {
    "PlatformInfo": ("titan_verify.installer", "PlatformInfo"),
    "detect_platform": ("titan_verify.installer", "detect_platform"),
    "install_all": ("titan_verify.installer", "install_all"),
    "CriticResult": ("titan_verify.kaggle_critic", "CriticResult"),
    "run_critic": ("titan_verify.kaggle_critic", "run_critic"),
    "RULES_VERSION": ("titan_verify.rules", "RULES_VERSION"),
    "V5_OMEGA_RULES": ("titan_verify.rules", "V5_OMEGA_RULES"),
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
    from titan_verify.rules import (
        RULES_VERSION,
        V5_OMEGA_RULES,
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
    "RULES_VERSION",
    "V5_OMEGA_RULES",
    "BundleResult",
    "CriticResult",
    "KaggleAuth",
    "KaggleJobResult",
    "PlatformInfo",
    "__version__",
    "build_mcp_servers",
    "build_tar_gz_bundle",
    "detect_platform",
    "install_all",
    "render_cursor_mdc",
    "resolve_kaggle_credentials",
    "run_critic",
    "run_kaggle_job",
]
