"""Argument parsing for trusted local checks, without implicit shell evaluation."""
from __future__ import annotations

import os
import re
import shlex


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
