"""Argument parsing for trusted local checks, without implicit shell evaluation."""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess  # nosec B404
from pathlib import Path
from typing import Any


def arguments(command: str) -> list[str]:
    if "\n" in command or "\r" in command or "\0" in command:
        raise ValueError("Use one command or a trusted script.")
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|<>()")
    if os.name == "nt":
        lexer.escape = ""
    lexer.whitespace_split = True
    lexer.commenters = ""
    args = list(lexer)
    if not args or not args[0] or any(re.fullmatch(r"[;&|<>()]+", a) for a in args):
        raise ValueError("Use an executable and arguments. Put pipelines in a trusted script.")
    if os.name == "nt" and args[0].lower().endswith((".cmd", ".bat")):
        raise ValueError("Use an executable such as python for verification.")
    return args


def run(
    argv: list[str],
    *,
    cwd: Path | str | None = None,
    timeout: float = 120,
    text: bool = False,
    capture_output: bool = False,
    check: bool = False,
) -> subprocess.CompletedProcess[Any]:
    """Run a trusted local tool directly, resolving its executable before changing directory."""
    if not isinstance(argv, list) or not argv or not argv[0] or not 0 < timeout < float("inf"):
        raise ValueError("Expected executable arguments and a finite positive timeout")
    name = argv[0]
    if os.path.dirname(name) and not os.path.isabs(name):
        name = os.path.abspath(os.path.join(cwd or os.getcwd(), name))
    executable = shutil.which(name)
    if not executable:
        raise FileNotFoundError(f"Tool unavailable: {name}")
    if os.name == "nt" and executable.lower().endswith((".bat", ".cmd")):
        raise ValueError("Verification requires an executable, not a batch file")
    # A reviewed command is still required. Keep argument boundaries, a finite timeout and no shell.
    return subprocess.run(  # nosec B603
        [os.path.abspath(executable), *argv[1:]],
        cwd=cwd,
        timeout=timeout,
        text=text,
        capture_output=capture_output,
        check=check,
    )
