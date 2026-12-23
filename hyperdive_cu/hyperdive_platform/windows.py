"""Win32 bindings. Import-safe on Linux. No system calls until Windows() is constructed."""

from __future__ import annotations

import ctypes as c
import os
import shutil
import threading
import time
from contextlib import contextmanager
from pathlib import Path

INT, U, H = c.c_int32, c.c_uint32, c.c_void_p
CALL = getattr(c, "WINFUNCTYPE", c.CFUNCTYPE)


class Point(c.Structure):
    _fields_ = [("x", INT), ("y", INT)]


class Rect(c.Structure):
    _fields_ = [("left", INT), ("top", INT), ("right", INT), ("bottom", INT)]


class Cursor(c.Structure):
    _fields_ = [("size", U), ("flags", U), ("cursor", H), ("point", Point)]


class Mouse(c.Structure):
    _fields_ = [("x", INT), ("y", INT), ("data", U), ("flags", U), ("time", U), ("extra", c.c_size_t)]


class Key(c.Structure):
    _fields_ = [("vk", c.c_uint16), ("scan", c.c_uint16), ("flags", U), ("time", U), ("extra", c.c_size_t)]


class Payload(c.Union):
    _fields_ = [("mouse", Mouse), ("key", Key)]


class Input(c.Structure):
    _fields_ = [("kind", U), ("payload", Payload)]


KEYS = {
    "ctrl": 17,
    "control": 17,
    "shift": 16,
    "alt": 18,
    "super": 91,
    "win": 91,
    "meta": 91,
    "backspace": 8,
    "enter": 13,
    "return": 13,
    "esc": 27,
    "escape": 27,
    "tab": 9,
    "space": 32,
    "delete": 46,
    "insert": 45,
    "pageup": 33,
    "page_up": 33,
    "pagedown": 34,
    "page_down": 34,
    "home": 36,
    "end": 35,
    "left": 37,
    "up": 38,
    "right": 39,
    "down": 40,
    "equal": 187,
    "minus": 189,
    "plus": 187,
    "period": 190,
    "slash": 191,
    "comma": 188,
    "grave": 192,
    "bracketleft": 219,
    "bracketright": 221,
}
KEYS.update({f"f{i}": 111 + i for i in range(1, 25)})
KEYS.update({x: ord(x.upper()) for x in "abcdefghijklmnopqrstuvwxyz0123456789"})


def absolute(x, y, box):
    left, top, w, h = box
    if w <= 0 or h <= 0:
        raise ValueError("Empty virtual desktop")
    return tuple(
        round(65535 * max(0, min(v - origin, length - 1)) / max(1, length - 1))
        for v, origin, length in ((x, left, w), (y, top, h))
    )


def chord(keys, repeat=1):
    codes = [KEYS[k.strip().lower()] for k in keys.split("+")]
    return [
        Input(1, Payload(key=Key(v, 0, (1 if 33 <= v <= 46 else 0) | up, 0, 0)))
        for _ in range(repeat)
        for up, part in ((0, codes), (2, reversed(codes)))
        for v in part
    ]


def unicode_events(text):
    data = text.encode("utf-16-le")
    return [
        Input(1, Payload(key=Key(0, int.from_bytes(data[i : i + 2], "little"), flags, 0, 0)))
        for i in range(0, len(data), 2)
        for flags in (4, 6)
    ]


def mouse(flags, x=0, y=0, data=0):
    return Input(0, Payload(mouse=Mouse(x, y, data, flags, 0, 0)))


def bind(lib, name, ret, *args):
    func = getattr(lib, name)
    func.restype = ret
    func.argtypes = list(args)


def setup_ocr():
    target = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Tesseract-OCR"
    if not shutil.which("tesseract") and (target / "tesseract.exe").is_file():
        os.environ["PATH"] = str(target) + os.pathsep + os.environ.get("PATH", "")


class Windows:
    native_ok = True

    def __init__(self, api=None):
        self._lock = threading.RLock()
        self._local = threading.local()
        if api is not None:
            self.u, self.k, self.d = api
            return
        if not hasattr(c, "windll"):
            raise OSError("Win32 required")
        self.u, self.k, self.d = c.windll.user32, c.windll.kernel32, c.windll.dwmapi
        bind(self.u, "SetProcessDpiAwarenessContext", INT, H)
        self.dpi()
        setup_ocr()
        for lib, name, result, args in (
            (self.u, "GetForegroundWindow", H, ()),
            (self.u, "GetClipboardData", H, (U,)),
            (self.u, "SetClipboardData", H, (U, H)),
            (self.u, "OpenClipboard", INT, (H,)),
            (self.k, "GlobalAlloc", H, (U, c.c_size_t)),
            (self.k, "GlobalLock", H, (H,)),
            (self.k, "GlobalFree", H, (H,)),
            (self.k, "GlobalUnlock", INT, (H,)),
            (self.k, "GlobalSize", c.c_size_t, (H,)),
            (self.u, "GetWindowTextW", INT, (H, c.c_wchar_p, INT)),
            (self.u, "GetClassNameW", INT, (H, c.c_wchar_p, INT)),
            (self.u, "GetWindowThreadProcessId", U, (H, c.POINTER(U))),
            (self.u, "GetWindowRect", INT, (H, c.POINTER(Rect))),
            (self.u, "ShowWindow", INT, (H, INT)),
            (self.u, "SetForegroundWindow", INT, (H,)),
            (self.u, "IsWindowVisible", INT, (H,)),
            (self.u, "IsIconic", INT, (H,)),
            (self.u, "PostMessageW", INT, (H, U, c.c_size_t, c.c_ssize_t)),
            (self.d, "DwmGetWindowAttribute", INT, (H, U, H, U)),
            (self.u, "SendInput", U, (U, c.POINTER(Input), INT)),
        ):
            bind(lib, name, result, *args)
        bind(self.u, "CreateWindowExW", H, U, c.c_wchar_p, c.c_wchar_p, U, INT, INT, INT, INT, H, H, H, H)
        bind(self.u, "DestroyWindow", INT, H)
        self.bounds = self.geometry()

    def dpi(self):
        return bool(self.u.SetProcessDpiAwarenessContext(H(-4)))

    def monitors(self):
        boxes = []

        @CALL(INT, H, H, c.POINTER(Rect), c.c_ssize_t)
        def visit(_mon, _dc, p, _user):
            r = p.contents
            boxes.append((r.left, r.top, r.right, r.bottom))
            return 1

        if not self.u.EnumDisplayMonitors(None, None, visit, 0) or not boxes:
            raise OSError("No monitors")
        return boxes

    def geometry(self):
        boxes = self.monitors()
        left = min(x[0] for x in boxes)
        t = min(x[1] for x in boxes)
        return left, t, max(x[2] for x in boxes) - left, max(x[3] for x in boxes) - t

    def capture(self, mss_factory):
        from PIL import Image

        loc = self._local
        if not hasattr(loc, "sct"):
            loc.sct = mss_factory()
            loc.camera = None
            if os.getenv("HYPERDIVE_DXGI", "1") == "1" and len(self.monitors()) == 1:
                try:
                    import dxcam

                    loc.camera = dxcam.create(output_color="RGB")
                except Exception:
                    loc.camera = None
        mon = loc.sct.monitors[0]
        im = None
        if loc.camera is not None:
            try:
                frame = loc.camera.grab()
                if frame is not None and frame.shape[:2] == (mon["height"], mon["width"]):
                    im = Image.fromarray(frame).copy()
            except Exception:
                loc.camera = None
        if im is None:
            raw = loc.sct.grab(mon)
            im = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        self.bounds = (mon["left"], mon["top"], *im.size)
        return im, *self.bounds

    def send(self, events):
        buf = (Input * len(events))(*events)
        with self._lock:
            if self.u.SendInput(len(events), buf, c.sizeof(Input)) != len(events):
                raise OSError("SendInput rejected")

    def send_keys(self, keys, repeat=1):
        try:
            batch = chord(keys, repeat)
        except KeyError as exc:
            raise ValueError(f"Unsupported Windows key {keys}") from exc
        self.send(batch)
        return True

    def get_pos(self):
        p = Point()
        if not self.u.GetCursorPos(c.byref(p)):
            raise OSError("No pointer position")
        return p.x, p.y

    def move_instant(self, x, y):
        self.send([mouse(0xC001, *absolute(x, y, self.bounds))])

    def cursor_shape(self):
        cur = Cursor()
        cur.size = c.sizeof(Cursor)
        if self.u.GetCursorInfo(c.byref(cur)) and cur.flags & 1:
            return cur.cursor
        return None

    def glide_to(self, tx, ty, on_visual_fx=None):
        from hyperdive_speed import SPEED_CTRL

        start = time.perf_counter()
        x, y = self.get_pos()
        steps = 1 if SPEED_CTRL.is_fast() else 9
        for i in range(1, steps + 1):
            t = i / steps
            t = t * t * (3 - 2 * t)
            a, b = round(x + (tx - x) * t), round(y + (ty - y) * t)
            self.move_instant(a, b)
            if on_visual_fx:
                on_visual_fx(a, b, "move")
            if i < steps:
                time.sleep(0.005)
        return (time.perf_counter() - start) * 1000

    def click_button(self, btn=1, repeat=1):
        if btn in (4, 5, 6, 7):
            self.send([mouse(0x800 if btn < 6 else 0x1000, data=120 if btn in (4, 7) else -120)] * repeat)
        else:
            down = {1: 2, 2: 32, 3: 8}[btn]
            self.send([mouse(down), mouse(down * 2)] * repeat)

    def drag_vertical(self, x, y, target, valid):
        self.send([mouse(2)])
        try:
            for i in range(1, 7):
                if not valid():
                    break
                self.move_instant(x, round(y + (target - y) * i / 6))
                time.sleep(0.009)
        finally:
            self.send([mouse(4)])

    @contextmanager
    def clipboard_owner(self):
        # The clipboard retains ownership of a successfully transferred HGLOBAL.
        hwnd = self.u.CreateWindowExW(0, "STATIC", "HyperWrite", 0, 0, 0, 0, 0, H(-3), None, None, None)
        if not hwnd:
            raise OSError("Clipboard owner unavailable")
        try:
            for _ in range(10):
                if self.u.OpenClipboard(hwnd):
                    break
                time.sleep(0.002)
            else:
                raise OSError("Clipboard busy")
            try:
                yield
            finally:
                self.u.CloseClipboard()
        finally:
            self.u.DestroyWindow(hwnd)

    def clipboard(self, action, text=""):
        if action not in ("get", "set", "clear"):
            return {"ok": False, "error": "Unknown clipboard action"}
        with self._lock, self.clipboard_owner():
            if action == "get":
                h = self.u.GetClipboardData(13)
                if not h:
                    return {"ok": False, "text": ""}
                size = self.k.GlobalSize(h)
                if not 2 <= size <= 16 * 1024 * 1024:
                    raise ValueError("Clipboard size")
                p = self.k.GlobalLock(h)
                if not p:
                    raise OSError("Cannot lock clipboard")
                try:
                    text = c.string_at(p, size - size % 2).decode("utf-16-le", "replace").split("\x00", 1)[0]
                finally:
                    self.k.GlobalUnlock(h)
            else:
                if "\x00" in text:
                    raise ValueError("NUL is not valid clipboard text")
                data = (text + "\x00").encode("utf-16-le")
                h = self.k.GlobalAlloc(2, len(data))
                if not h:
                    raise MemoryError()
                try:
                    p = self.k.GlobalLock(h)
                    if not p:
                        raise OSError("GlobalLock failed")
                    try:
                        c.memmove(p, data, len(data))
                    finally:
                        self.k.GlobalUnlock(h)
                    if not self.u.EmptyClipboard() or not self.u.SetClipboardData(13, h):
                        raise OSError("Clipboard rejected")
                    h = None
                finally:
                    if h:
                        self.k.GlobalFree(h)
        return {"ok": True, "text": text if action == "get" else "", "via": "CF_UNICODETEXT"}

    def info(self, hwnd):
        if not hwnd or not self.u.IsWindowVisible(hwnd):
            return None
        title, cls = c.create_unicode_buffer(1024), c.create_unicode_buffer(256)
        if not self.u.GetWindowTextW(hwnd, title, 1024):
            return None
        self.u.GetClassNameW(hwnd, cls, 256)
        pid = U()
        self.u.GetWindowThreadProcessId(hwnd, c.byref(pid))
        r = Rect()
        if self.d.DwmGetWindowAttribute(hwnd, 9, c.byref(r), c.sizeof(r)) != 0:
            self.u.GetWindowRect(hwnd, c.byref(r))
        return {
            "title": title.value,
            "id": hex(hwnd),
            "dec_id": str(hwnd),
            "pid": pid.value,
            "wm_class": cls.value,
            "hidden": bool(self.u.IsIconic(hwnd)),
            "x": r.left,
            "y": r.top,
            "w": r.right - r.left,
            "h": r.bottom - r.top,
            "width": r.right - r.left,
            "height": r.bottom - r.top,
            "_native": True,
            "ignored_type": False,
        }

    def windows(self, ignore, include_hidden, limit):
        result = []

        @CALL(INT, H, c.c_ssize_t)
        def each(hwnd, _):
            row = self.info(hwnd)
            if row and row["pid"] not in ignore and (include_hidden or not row["hidden"]):
                result.append(row)
            return int(len(result) < limit)

        self.u.EnumWindows(each, 0)
        return result

    def control(self, hwnd, act):
        if act == "close":
            return bool(self.u.PostMessageW(hwnd, 0x10, 0, 0))
        if act not in ("focus", "minimize", "maximize"):
            return False
        if act != "focus":
            self.u.ShowWindow(hwnd, 6 if act == "minimize" else 3)
            return True
        if self.u.IsIconic(hwnd):
            self.u.ShowWindow(hwnd, 9)
        if self.u.SetForegroundWindow(hwnd):
            return True
        thread = self.k.GetCurrentThreadId()
        target = self.u.GetWindowThreadProcessId(self.u.GetForegroundWindow(), None)
        if not target or target == thread or not self.u.AttachThreadInput(thread, target, True):
            return False
        try:
            return bool(self.u.SetForegroundWindow(hwnd))
        finally:
            self.u.AttachThreadInput(thread, target, False)


def open_target(target):
    import subprocess
    import webbrowser
    from urllib.parse import urlsplit

    text = str(target or "").strip()
    apps = {
        "notepad": "notepad.exe",
        "calculator": "calc.exe",
        "explorer": "explorer.exe",
        "paint": "mspaint.exe",
        "file explorer": "explorer.exe",
    }
    links = {
        "youtube": "https://www.youtube.com",
        "github": "https://github.com",
        "google": "https://www.google.com",
        "gmail": "https://mail.google.com",
        "whatsapp": "https://web.whatsapp.com",
    }
    name = text.casefold()
    if name in apps:
        path = Path(os.environ["SYSTEMROOT"]) / "System32" / apps[name]
        if name in ("explorer", "file explorer"):
            path = path.parent.parent / apps[name]
        subprocess.Popen([str(path)])
        return {"ok": True, "launched": name}
    text = links.get(name, text)
    if name in ("browser", "chrome", "brave", "edge", "vivaldi", "opera"):
        if name != "browser":
            run_browser(name, "")
            return {"ok": True, "launched": name}
        text = "https://www.google.com"
    if urlsplit(text).scheme in ("https", "http") and urlsplit(text).hostname:
        return {"ok": bool(webbrowser.open(text)), "opened_url": text}
    return {"ok": False, "error": "Unsupported target. Use an HTTP(S) URL or a supported desktop app."}


def run_browser(browser, url):
    import subprocess
    from urllib.parse import urlsplit

    if url and (urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).hostname):
        raise ValueError("Unsupported browser URL")
    script = Path(__file__).resolve().parents[2] / "scripts" / "cdp_browser_win.ps1"
    args = [
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(script),
        "-Browser",
        browser,
    ]
    if url:
        args.extend(["-Url", url])
    subprocess.run(args, check=True, timeout=8, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def launch_cdp(window, url):
    import subprocess

    title = window.get("title", "").lower()
    browser = next((b for b in ("brave", "edge", "vivaldi", "opera", "chrome") if b in title), None)
    if browser is None:
        return None
    try:
        run_browser(browser, url)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return {
        "ok": True,
        "tier": "cdp:launch",
        "summary": "Requested a browser window. Verify the new tab before acting.",
    }
