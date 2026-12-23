"""Offline import and Win32 structure smoke test. No screen sampling, mic or input."""

import ctypes
import importlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hyperdive_cu"))
import hyperdive_platform
from hyperdive_platform.windows import Input


def main():
    if sys.platform != "win32" or hyperdive_platform.WIN is None:
        raise SystemExit("Windows required")
    if ctypes.sizeof(Input) != (40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28):
        raise RuntimeError("Unexpected INPUT layout")
    for name in (
        "mss",
        "PyQt6.QtWidgets",
        "PIL.Image",
        "google.genai",
        "numpy",
        "pyaudiowpatch",
        "uiautomation",
        "rapidocr_onnxruntime",
        "hyperdive_engine",
        "hyperdive_gui",
    ):
        importlib.import_module(name)
    print("Windows bindings and HyperDive imports passed.")


if __name__ == "__main__":
    main()
