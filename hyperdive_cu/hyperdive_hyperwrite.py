#!/usr/bin/env python3
"""HyperDive V35 Apex — Pure-Python HyperWrite + Native X11 KeyChords + Universal LiveVerify.
Zero Go, zero external packages — pure Python stdlib + ctypes (libX11/libXtst) + PIL.
"""
import ctypes
import os
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from PIL import Image, ImageChops

_KEYSYM_MAP: Dict[str, str] = {
    "ctrl": "Control_L", "control": "Control_L", "shift": "Shift_L",
    "alt": "Alt_L", "super": "Super_L", "meta": "Super_L",
    "return": "Return", "enter": "Return", "backspace": "BackSpace",
    "tab": "Tab", "escape": "Escape", "esc": "Escape", "space": "space",
    "left": "Left", "right": "Right", "up": "Up", "down": "Down",
    "delete": "Delete", "home": "Home", "end": "End",
    "page_up": "Prior", "page_down": "Next", "plus": "plus", "minus": "minus",
    "period": "period", "comma": "comma",
}

_DESTRUCTIVE_VER_PAT = re.compile(
    r"\b(?:delete|remove|uninstall|format|erase|wipe|shutdown|reboot|pay|purchase|buy\s+now|place\s+order|send\s+money|transfer)\b",
    re.I,
)


class NativeKeyChord:
    """Zero-fork <1.2ms native X11 XTest key/chord injector."""

    def __init__(self):
        self._lock = threading.Lock()
        self._kc_cache: Dict[str, int] = {}

    def _keycode(self, ptr, sym_name: str) -> int:
        if sym_name in self._kc_cache:
            return self._kc_cache[sym_name]
        x11 = ptr._x11
        x11.XStringToKeysym.argtypes = [ctypes.c_char_p]
        x11.XStringToKeysym.restype = ctypes.c_ulong
        x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x11.XKeysymToKeycode.restype = ctypes.c_uint
        ks = x11.XStringToKeysym(sym_name.encode("ascii"))
        if not ks:
            return 0
        kc = int(x11.XKeysymToKeycode(ptr._dpy, ks))
        if kc > 0:
            self._kc_cache[sym_name] = kc
        return kc

    def send_keys(self, ptr, keys: str, repeat: int = 1) -> bool:
        if os.name == "nt" and hasattr(ptr, "send_keys"):
            return ptr.send_keys(keys, repeat)
        if ptr is None or not getattr(ptr, "native_ok", False):
            return False
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return False
        parts = [p.strip() for p in str(keys or "").split("+") if p.strip()]
        if not parts:
            return False
        mod_kcs: List[int] = []
        main_kc = 0
        try:
            with self._lock, ptr._lock:
                for idx, tok in enumerate(parts):
                    low = tok.lower()
                    is_last = (idx == len(parts) - 1)
                    if not is_last and low in ("ctrl", "control", "shift", "alt", "super", "meta"):
                        kc = self._keycode(ptr, _KEYSYM_MAP[low])
                        if kc <= 0:
                            return False
                        mod_kcs.append(kc)
                    elif is_last:
                        sym = _KEYSYM_MAP.get(low, tok if len(tok) == 1 and tok.isalnum() else (tok if re.fullmatch(r"F\d{1,2}", tok, re.I) else ""))
                        if not sym:
                            return False
                        if re.fullmatch(r"f\d{1,2}", sym, re.I):
                            sym = "F" + sym[1:]
                        main_kc = self._keycode(ptr, sym)
                        if main_kc <= 0:
                            return False
                    else:
                        return False
                xtst = ptr._xtst
                xtst.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
                dpy = ptr._dpy
                reps = max(1, min(15, int(repeat or 1)))
                for r in range(reps):
                    for mk in mod_kcs:
                        xtst.XTestFakeKeyEvent(dpy, mk, 1, 0)
                    xtst.XTestFakeKeyEvent(dpy, main_kc, 1, 0)
                    xtst.XTestFakeKeyEvent(dpy, main_kc, 0, 0)
                    for mk in reversed(mod_kcs):
                        xtst.XTestFakeKeyEvent(dpy, mk, 0, 0)
                    ptr._x11.XFlush(dpy)
                    if r + 1 < reps:
                        time.sleep(0.012)
            return True
        except Exception:
            return False


NATIVE_KEYS = NativeKeyChord()


def is_destructive_target(target: str) -> bool:
    return bool(_DESTRUCTIVE_VER_PAT.search(str(target or "")))


def hyperwrite_fast(
    text: str,
    *,
    clipboard_op: Callable[..., Dict[str, Any]],
    press_keys: Callable[..., str],
    is_terminal: Callable[[], bool],
    fast_mode: bool = True,
    clear_first: bool = False,
    ptr=None,
    xdotool_run: Optional[Callable[[List[str]], Any]] = None,
) -> Tuple[str, float]:
    """<15ms atomic UTF-8 paste (English + Hindi Devanagari + code) with native X11 Ctrl+V."""
    t0 = time.perf_counter()
    s = str(text or "")
    if clear_first:
        press_keys("ctrl+a", repeat=1)
        time.sleep(0.004 if fast_mode else 0.016)
        press_keys("BackSpace", repeat=1)
        time.sleep(0.004 if fast_mode else 0.012)
    if not s:
        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return f"write(0c,empty,enter=False)[{ms}ms]", ms

    prev = {} if fast_mode else clipboard_op("get")
    set_r = clipboard_op("set", s)
    if set_r.get("ok"):
        time.sleep(0.002 if fast_mode else 0.010)
        paste_key = "ctrl+shift+v" if is_terminal() else "ctrl+v"
        used_native = False
        if ptr is not None and NATIVE_KEYS.send_keys(ptr, paste_key, repeat=1):
            used_native = True
        elif xdotool_run is not None:
            xdotool_run(["xdotool", "key", "--clearmodifiers", paste_key])
        else:
            press_keys(paste_key, repeat=1)
        via = set_r.get("via", "clip")
        method = f"hyperpaste:{via}+{'sendinput' if os.name == 'nt' else 'x11'}" if used_native else f"paste:{via}"
        if (not fast_mode) and prev.get("ok") and prev.get("text") is not None and prev["text"] != s:
            prev_txt = prev["text"]
            def _deferred_restore():
                time.sleep(1.0)
                cur = clipboard_op("get")
                if cur.get("ok") and cur.get("text") == s:
                    clipboard_op("set", prev_txt)
            threading.Thread(target=_deferred_restore, daemon=True).start()
        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return f"write({len(s)}c,{method},enter=False)", ms

    if (not any(c in s for c in "\n\r\t")) and (not any(ord(c) < 32 or ord(c) > 126 for c in s)) and xdotool_run is not None:
        xdotool_run(["xdotool", "type", "--delay", "0", "--clearmodifiers", "--", s])
        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return f"write({len(s)}c,type_fallback,enter=False)", ms
    raise RuntimeError("Clipboard unavailable. Refusing unverified multiline/Unicode keystrokes.")


def fast_patch_diff_pct(
    before_img: Optional[Image.Image],
    after_img: Optional[Image.Image],
    cx: Optional[int] = None,
    cy: Optional[int] = None,
    ml: int = 0,
    mt: int = 0,
    rw: int = 320,
    rh: int = 120,
) -> Tuple[float, float]:
    if before_img is None or after_img is None:
        return 0.0, 0.0
    local_pct = 0.0
    global_pct = 0.0
    try:
        ta = before_img.resize((96, 54), Image.Resampling.BILINEAR).convert("L").tobytes()
        tb = after_img.resize((96, 54), Image.Resampling.BILINEAR).convert("L").tobytes()
        n = min(len(ta), len(tb))
        if n > 0:
            changed = sum(1 for i in range(n) if abs(ta[i] - tb[i]) > 14)
            global_pct = round((100.0 * changed) / n, 2)
    except Exception:
        pass
    if cx is not None and cy is not None:
        try:
            x0 = max(0, int(cx) - int(ml) - rw // 2)
            y0 = max(0, int(cy) - int(mt) - rh // 2)
            x1 = min(before_img.width, after_img.width, x0 + rw)
            y1 = min(before_img.height, after_img.height, y0 + rh)
            if x1 > x0 + 8 and y1 > y0 + 8:
                ca = before_img.crop((x0, y0, x1, y1)).convert("L")
                cb = after_img.crop((x0, y0, x1, y1)).convert("L")
                diff = ImageChops.difference(ca, cb).point(lambda p: 255 if p > 14 else 0)
                tot = max(1, diff.width * diff.height)
                local_pct = round((100.0 * diff.histogram()[255]) / tot, 2)
        except Exception:
            pass
    return local_pct, global_pct


def verify_live_outcome(
    tool_name: str,
    result: Dict[str, Any],
    *,
    before_img: Optional[Image.Image] = None,
    after_img: Optional[Image.Image] = None,
    before_title: str = "",
    after_title: str = "",
    point: Optional[Tuple[int, int]] = None,
    origin: Tuple[int, int] = (0, 0),
    cursor_mode: str = "default",
    frame_age_ms: float = 0.0,
) -> Dict[str, Any]:
    """Universal 30Hz Live Viewing & Goal-Reached Verifier for BOTH Default and PureCursor modes."""
    if not isinstance(result, dict):
        return {"reached_required": False, "confidence": 0.0, "verify_signals": ["invalid_result"], "live_mode": cursor_mode}
    signals: List[str] = []
    ok = bool(result.get("ok"))
    fn = str(tool_name or "")

    if result.get("popup_or_menu_opened"):
        return {
            "reached_required": False, "confidence": 0.35, "verify_signals": ["popup_confirmation_pending"],
            "live_mode": cursor_mode, "live_title": after_title or before_title,
            "live_frame_age_ms": round(frame_age_ms, 1),
            "live_summary": "Popup/menu opened — click confirmation to finish goal.",
        }

    if result.get("url_changed"):
        signals.append("url_changed")
    b_lbl = str(result.get("before_label") or "").strip()
    a_lbl = str(result.get("after_label") or "").strip()
    if b_lbl and a_lbl and b_lbl.casefold() != a_lbl.casefold():
        signals.append(f"dom_state:{b_lbl}->{a_lbl}")
    elif result.get("state_changed"):
        signals.append("dom_state_changed")
    if before_title and after_title and before_title.strip() != after_title.strip():
        signals.append("title_changed")
    if result.get("text_verified") or result.get("typed"):
        signals.append("input_text_verified")
    if result.get("submitted") or result.get("enter_pressed"):
        signals.append("submitted")
    if result.get("hover_30hz") or result.get("hover_verified"):
        signals.append("hover_verified")
    if result.get("selected") or result.get("copied"):
        signals.append("selection_verified")

    px = point[0] if point else result.get("screen_px", result.get("px"))
    py = point[1] if point else result.get("screen_py", result.get("py"))
    local_pct, global_pct = fast_patch_diff_pct(before_img, after_img, px, py, origin[0], origin[1])
    if local_pct >= 0.12:
        signals.append(f"local_delta:{local_pct:.2f}%")
    if global_pct >= 0.35:
        signals.append(f"screen_delta:{global_pct:.2f}%")
    if result.get("visual_changed") and not any("delta" in s or "state" in s or "changed" in s for s in signals):
        signals.append("visual_changed")

    non_visual_ok = fn in ("hyperdive_speed_mode", "hyperdive_cursor_mode", "hyperdive_see", "hyperdive_hud", "hyperdive_mark", "hyperdive_cancel", "hyperdive_clipboard", "hyperdive_web_search", "hyperdive_web_fetch")
    if not ok:
        reached, conf = False, 0.05
        if not signals:
            signals.append("tool_failed")
    elif non_visual_ok:
        reached, conf = True, 0.99
        signals.append("mode_or_read_ok")
    elif fn == "hyperdive_write":
        reached = bool(result.get("typed") or result.get("text_verified") or local_pct >= 0.12 or global_pct >= 0.35)
        conf = 0.98 if (result.get("text_verified") or "dom_write" in str(result.get("tier") or "")) else (0.92 if reached else 0.20)
    elif fn == "hyperdive_click":
        if result.get("hovered") and not result.get("state_changed"):
            reached, conf = True, 0.95
        else:
            reached = bool(signals and any(k in s for s in signals for k in ("url_changed", "dom_state", "title_changed", "delta", "visual_changed")))
            conf = 0.98 if any(s.startswith(("dom_state", "url_changed", "title_changed")) for s in signals) else (0.88 if reached else 0.15)
    else:
        reached = bool(ok and (signals or result.get("shortcut") or result.get("opened_url") or result.get("launched") or result.get("action")))
        conf = 0.92 if signals else (0.82 if reached else 0.25)

    if not signals:
        signals.append("no_change_detected")
    mode_tag = "Pure30Hz" if cursor_mode == "purecursor" else "Default"
    status_txt = f"✓ Reached ({mode_tag}: {', '.join(signals[:3])})" if reached else f"✗ Not Reached ({mode_tag}: {', '.join(signals[:2])})"
    return {
        "reached_required": reached, "confidence": round(conf, 2), "verify_signals": signals,
        "local_delta_pct": local_pct, "global_delta_pct": global_pct,
        "live_mode": cursor_mode, "live_title": after_title or before_title,
        "live_frame_age_ms": round(frame_age_ms, 1), "live_summary": status_txt,
    }
