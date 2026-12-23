#!/usr/bin/env python3
"""HyperDive V34 Apex30Hz DualMode — Global Runtime Speed & Cursor Mode Controllers.
Speed Modes (`SPEED_CTRL`):
  - 'fast'      (⚡ Fast / HyperBlitz, DEFAULT): instant cursor warp, instant clipboard paste typing,
                CDP Direct DOM (<20ms), fast pixel-delta write verification, & 12ms click observation.
  - 'balanced'  (⚖️ Bal): smooth 45ms glide, paste for >=12 chars, standard verification.
  - 'precision' (🎯 Prec): smooth glide, full OCR verification on every click & write.

Cursor Modes (`CURSOR_CTRL`):
  - 'default'    (⚙️ Default, DEFAULT ON STARTUP): Normal Hybrid Mode — native shortcuts
                 for browser chrome/tabs + CDP DOMStrike + AT-SPI2 + 30Hz OCR/zoom + on-action AI cursor.
  - 'purecursor' (✨ Pure30Hz): Always-visible glowing AI cursor + true 30Hz live-screen hover-lock
                 micro-probe + high-res 2x micro-zoom vision refiner (shortcuts ONLY as fallback on failure).
"""
import json
import os
from pathlib import Path
import threading
from typing import Any, Callable, Dict, List

VALID_MODES = ("fast", "balanced", "precision")
MODE_LABELS = {
    "fast": "⚡ Hyper",
    "balanced": "⚖️ Bal",
    "precision": "🎯 Prec",
}

VALID_CURSOR_MODES = ("default", "purecursor")
CURSOR_MODE_LABELS = {
    "default": "⚙️ Default",
    "purecursor": "✨ Pure30Hz",
}


class SpeedModeController:
    def __init__(self, path: Path = None):
        self._lock = threading.RLock()
        self._listeners: List[Callable[[str], None]] = []
        env_p = os.environ.get("HYPERDIVE_SPEED_PATH")
        self._path = Path(path) if path is not None else (Path(env_p) if env_p else (Path.home() / ".hyperdive" / "speed_mode.json"))
        env_m = str(os.environ.get("HYPERDIVE_SPEED_MODE") or "").lower().strip()
        self._mode = env_m if env_m in VALID_MODES else self._load_saved()

    def _load_saved(self) -> str:
        try:
            if self._path.is_file():
                m = str(json.loads(self._path.read_text(encoding="utf-8")).get("mode") or "").lower().strip()
                if m in VALID_MODES:
                    return m
        except Exception:
            pass
        return "fast"

    def _save(self, m: str) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps({"mode": m}), encoding="utf-8")
        except Exception:
            pass

    @property
    def mode(self) -> str:
        with self._lock:
            return self._mode

    def is_fast(self) -> bool:
        return self.mode == "fast"

    def is_precision(self) -> bool:
        return self.mode == "precision"

    def label(self) -> str:
        return MODE_LABELS.get(self.mode, "⚡ Hyper")

    def register_listener(self, fn: Callable[[str], None]) -> None:
        with self._lock:
            if fn not in self._listeners:
                self._listeners.append(fn)

    def set_mode(self, mode: str) -> Dict[str, Any]:
        raw = str(mode or "").lower().strip()
        alias = {
            "fast": "fast", "turbo": "fast", "hyper": "fast", "hyperwrite": "fast", "hyperclick": "fast", "apex": "fast", "fastest": "fast", "intelligent": "fast", "hyperblitz": "fast", "blitz": "fast", "on": "fast", "max": "fast", "speed": "fast",
            "balanced": "balanced", "normal": "balanced", "default": "balanced", "standard": "balanced", "off": "balanced",
            "precision": "precision", "accurate": "precision", "safe": "precision", "strict": "precision", "slow": "precision",
        }.get(raw, raw)
        if alias not in VALID_MODES:
            return {"ok": False, "error": f"Unknown speed mode {mode!r}. Use 'fast', 'balanced', or 'precision'."}
        with self._lock:
            self._mode = alias
            cbs = list(self._listeners)
        self._save(alias)
        for cb in cbs:
            try:
                cb(alias)
            except Exception:
                pass
        return {
            "ok": True,
            "tier": "speed:mode",
            "mode": alias,
            "label": MODE_LABELS[alias],
            "summary": f"Speed mode set to {MODE_LABELS[alias]} ({alias}).",
        }

    def cycle(self) -> Dict[str, Any]:
        with self._lock:
            idx = VALID_MODES.index(self._mode) if self._mode in VALID_MODES else 0
            nxt = VALID_MODES[(idx + 1) % len(VALID_MODES)]
        return self.set_mode(nxt)


class CursorModeController:
    """Global Default (Normal Hybrid) vs PureCursor 30Hz toggle controller."""

    def __init__(self, path: Path = None):
        self._lock = threading.RLock()
        self._listeners: List[Callable[[str], None]] = []
        env_p = os.environ.get("HYPERDIVE_CURSOR_MODE_PATH")
        self._path = Path(path) if path is not None else (Path(env_p) if env_p else (Path.home() / ".hyperdive" / "cursor_mode.json"))
        env_m = str(os.environ.get("HYPERDIVE_CURSOR_MODE") or "").lower().strip()
        self._mode = env_m if env_m in VALID_CURSOR_MODES else self._load_saved()

    def _load_saved(self) -> str:
        try:
            if self._path.is_file():
                m = str(json.loads(self._path.read_text(encoding="utf-8")).get("mode") or "").lower().strip()
                if m in VALID_CURSOR_MODES:
                    return m
        except Exception:
            pass
        return "default"

    def _save(self, m: str) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps({"mode": m}), encoding="utf-8")
        except Exception:
            pass

    @property
    def mode(self) -> str:
        with self._lock:
            return self._mode

    def is_purecursor(self) -> bool:
        return self.mode == "purecursor"

    def is_default(self) -> bool:
        return self.mode == "default"

    def label(self) -> str:
        return CURSOR_MODE_LABELS.get(self.mode, "⚙️ Default")

    def register_listener(self, fn: Callable[[str], None]) -> None:
        with self._lock:
            if fn not in self._listeners:
                self._listeners.append(fn)

    def set_mode(self, mode: str) -> Dict[str, Any]:
        raw = str(mode or "").lower().strip().replace("-", "").replace("_", "").replace(" ", "")
        alias = {
            "default": "default", "normal": "default", "standard": "default", "hybrid": "default", "auto": "default", "off": "default",
            "purecursor": "purecursor", "pure": "purecursor", "cursor": "purecursor", "cursorfirst": "purecursor", "cursoronly": "purecursor", "30hz": "purecursor", "pure30hz": "purecursor", "on": "purecursor",
        }.get(raw, raw)
        if alias not in VALID_CURSOR_MODES:
            return {"ok": False, "error": f"Unknown cursor mode {mode!r}. Use 'default' or 'purecursor'."}
        with self._lock:
            self._mode = alias
            cbs = list(self._listeners)
        self._save(alias)
        for cb in cbs:
            try:
                cb(alias)
            except Exception:
                pass
        return {
            "ok": True,
            "tier": "cursor:mode",
            "mode": alias,
            "label": CURSOR_MODE_LABELS[alias],
            "summary": f"Cursor mode set to {CURSOR_MODE_LABELS[alias]} ({alias}).",
        }

    def cycle(self) -> Dict[str, Any]:
        with self._lock:
            nxt = "purecursor" if self._mode == "default" else "default"
        return self.set_mode(nxt)


SPEED_CTRL = SpeedModeController()
CURSOR_CTRL = CursorModeController()


VALID_CDP_MODES = ("default", "cdp")
CDP_MODE_LABELS = {
    "default": "🌐 Def",
    "cdp": "🔌 CDP",
}


class CdpModeController:
    """Opt-in Default (normal signed-in browser) vs Local CDP Mode toggle controller."""

    def __init__(self, path: Path = None):
        self._lock = threading.RLock()
        self._listeners: List[Callable[[str], None]] = []
        env_p = os.environ.get("HYPERDIVE_CDP_MODE_PATH")
        self._path = Path(path) if path is not None else (Path(env_p) if env_p else (Path.home() / ".hyperdive" / "cdp_mode.json"))
        env_m = str(os.environ.get("HYPERDIVE_CDP_MODE") or "").lower().strip()
        self._mode = env_m if env_m in VALID_CDP_MODES else self._load_saved()

    def _load_saved(self) -> str:
        try:
            if self._path.is_file():
                m = str(json.loads(self._path.read_text(encoding="utf-8")).get("mode") or "").lower().strip()
                if m in VALID_CDP_MODES:
                    return m
        except Exception:
            pass
        return "default"

    def _save(self, m: str) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps({"mode": m}), encoding="utf-8")
        except Exception:
            pass

    @property
    def mode(self) -> str:
        with self._lock:
            return self._mode

    def is_cdp(self) -> bool:
        return self.mode == "cdp"

    def is_default(self) -> bool:
        return self.mode == "default"

    def label(self) -> str:
        return CDP_MODE_LABELS.get(self.mode, "🌐 Def")

    def register_listener(self, fn: Callable[[str], None]) -> None:
        with self._lock:
            if fn not in self._listeners:
                self._listeners.append(fn)

    def set_mode(self, mode: str) -> Dict[str, Any]:
        raw = str(mode or "").lower().strip().replace("-", "").replace("_", "").replace(" ", "")
        alias = {
            "default": "default", "normal": "default", "off": "default", "disable": "default", "standard": "default", "signed": "default", "regular": "default",
            "cdp": "cdp", "cdpmode": "cdp", "on": "cdp", "enable": "cdp", "localcdp": "cdp", "debug": "cdp", "remotedebugging": "cdp",
        }.get(raw, raw)
        if alias not in VALID_CDP_MODES:
            return {"ok": False, "error": f"Unknown CDP mode {mode!r}. Use 'default' or 'cdp'."}
        with self._lock:
            self._mode = alias
            cbs = list(self._listeners)
        self._save(alias)
        for cb in cbs:
            try:
                cb(alias)
            except Exception:
                pass
        return {
            "ok": True,
            "tier": "cdp:mode",
            "mode": alias,
            "label": CDP_MODE_LABELS[alias],
            "summary": (
                "CDP Mode ON (127.0.0.1:9222). Close & reopen browser to attach local CDP with your cloned profile."
                if alias == "cdp"
                else "Default Browser Mode ON (CDP off; normal signed-in browser & zero CDP port polling)."
            ),
        }

    def cycle(self) -> Dict[str, Any]:
        with self._lock:
            nxt = "cdp" if self._mode == "default" else "default"
        return self.set_mode(nxt)


CDP_CTRL = CdpModeController()
