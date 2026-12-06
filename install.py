#!/usr/bin/env python3
"""Root cross-platform installer wrapper for Titan Verify."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from titan_verify.installer import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
