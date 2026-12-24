"""Offline Apex contracts. Run with .venv/bin/python -m pytest -q tests/test_skydive_v16.py."""
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hyperdive_engine as hd
import hyperdive_grounding as g
import hyperdive_router as router
import hyperdive_workspace as ws

APPS = ("Gemini", "ChatGPT", "Claude", "Perplexity", "WhatsApp", "Slack",
        "Discord", "GitHub", "Brave", "Konsole", "VS Code", "Kate")
ROLES = ("entry", "text", "textbox", "textarea", "combo box", "password text")
RESOLUTIONS = ((1920, 1080), (2560, 1440), (3840, 2160))
OFFSETS = ((0, 0), (-1920, 0), (2560, -320), (0, 1080))
SCALES = (1, 1.25, 1.5, 2)
FRAME = Image.new("RGB", (800, 500), "#20242a")
WIN = dict(title="Gemini - Brave", dec_id="9", id="0x9", wm_class="Brave", pid=99)
ORIGINAL_POPEN = subprocess.Popen


def forbidden(*args, **kwargs):
    pytest.fail("Unexpected live network, desktop, CLI or provider access")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def local_popen(args, *rest, **kw):
        worker = [sys.executable, "-I", "-u", str(Path(hd.__file__).with_name("hyperdive_ocr.py")), "--worker"]
        if args != worker and (not isinstance(args, list) or args[0] not in ("bash", "tesseract")):
            forbidden()
        return ORIGINAL_POPEN(args, *rest, **kw)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket.socket, "connect_ex", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(subprocess, "Popen", local_popen)
    for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "SANDBASE_API_KEY", "HYPERDIVE_THINK_MODE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(router, "_codex_logged_in", lambda: False)
    monkeypatch.setattr(router.ROUTER, "vision_json", forbidden)
    monkeypatch.setattr(router.ROUTER, "autopilot_step", forbidden)
    monkeypatch.setattr(hd, "get_real_foreground_window", lambda: dict(WIN))
    monkeypatch.setattr(hd, "ensure_real_window_focused", lambda: dict(WIN))
    monkeypatch.setattr(hd, "list_desktop_windows", lambda **kw: [dict(WIN)])
    monkeypatch.setattr(hd, "get_active_window_cwd", lambda: str(Path.cwd()))
    monkeypatch.setattr(hd, "ATSPI", NS(available=False))
    monkeypatch.setattr(hd, "SKILLS", NS(recall=lambda *a: None, invalidate=lambda *a: None, remember=lambda *a: None))
    monkeypatch.setattr(hd, "_GROUND_CACHE", {})
    monkeypatch.setattr(hd, "CLICK_GUARD", g.ClickStagnationGuard())
    monkeypatch.setattr(hd, "ACTION_LEDGER", hd.ActionLedger())


class Screen:
    def __init__(self, img=FRAME, offset=(0, 0)):
        self.img, self.offset, self.count = img, offset, 0

    def capture_native_pil(self):
        self.count += 1
        return (self.img, *self.offset, *self.img.size)

    def capture_jpeg(self, **kw):
        return NS(jpeg_bytes=b"mock")


class Node:
    def __init__(self, role, name, x, y, *states, children=(), visible=True, showing=True, value=""):
        self.role, self.name, self.children, self.value = role, name, children, value
        self.box = NS(x=x-40, y=y-10, width=80, height=20)
        self.states = set(states)
        if visible:
            self.states.add("VISIBLE")
        if showing:
            self.states.add("SHOWING")

    def get_child_count(self):
        return len(self.children)

    def get_child_at_index(self, i):
        return self.children[i]

    def get_state_set(self):
        return NS(contains=self.states.__contains__)

    def get_name(self):
        return self.name

    def get_role_name(self):
        return self.role

    def get_component_iface(self):
        return NS(get_extents=lambda coord: self.box)

    def get_text_iface(self):
        return NS(get_text=lambda a, b: self.value[a:], get_character_count=lambda: len(self.value))


def tree(*children):
    win = Node("frame", "Browser", 400, 250, "ACTIVE", children=children)
    app = Node("application", "Browser", 0, 0, children=(win,))
    desktop = Node("desktop", "desktop", 0, 0, children=(app,))
    states = "ACTIVE VISIBLE SHOWING FOCUSED FOCUSABLE EDITABLE READ_ONLY EXPANDABLE EXPANDED DEFUNCT"
    obj = g.LinuxATSPIInspector.__new__(g.LinuxATSPIInspector)
    obj._atspi = NS(get_desktop=lambda i: desktop, CoordType=NS(SCREEN=1),
                    StateType=NS(**{k: k for k in states.split()}))
    return obj


def grounder(words=(), text="", available=False):
    return NS(ocr=NS(available=available, words=lambda image: words, last_error="",
                     read_region_text=lambda image, max_chars=700: text))


class TestIntent:
    @pytest.mark.parametrize("app", APPS)
    @pytest.mark.parametrize("role", ROLES)
    @pytest.mark.parametrize("nav", ["link", "push button"])
    @pytest.mark.parametrize("layout", [(44, 35, 405, 435), (56, 295, 310, 414), (360, 25, 360, 275),
                                        (120, 70, 599, 380), (88, 420, 512, 455)])
    def test_identical_target_separate_caches(self, monkeypatch, app, role, nav, layout):
        x, y, cx, cy = layout
        controls = tree(Node(nav, app, x, y, "FOCUSABLE"),
                        Node("link", "New chat", 540, 210, "FOCUSABLE"),
                        Node("heading", app, 320, 223, "EDITABLE"),
                        Node("entry", "Search", 400, 35, "EDITABLE"),
                        Node(role, "Ask " + app, cx, cy, "FOCUSABLE", "EDITABLE"))
        monkeypatch.setattr(hd, "ATSPI", controls)
        screen = Screen()
        for mode, expected in (("click", (x, y)), ("type", (cx, cy)), ("click", (x, y)), ("type", (cx, cy))):
            result = hd._ground_click_v14(screen, grounder(), app, 30, 15, app, mode=mode)
            assert result["ok"] and (result["px"], result["py"]) == expected
        assert result["tier"] == "cache" and len(hd._GROUND_CACHE) == 2

    @pytest.mark.parametrize("app", APPS)
    @pytest.mark.parametrize("role", ("heading", "image", "push button", "link", "label", "logo"))
    def test_no_editable_no_blind_coordinates(self, monkeypatch, app, role):
        monkeypatch.setattr(hd, "ATSPI", tree(Node(role, app, 300, 240, "EDITABLE"),
                                               Node("button", "New chat", 310, 400, "FOCUSABLE")))
        monkeypatch.setattr(hd, "_fast_xy_vision_locate", lambda *a, **kw: None)
        loc = hd._ground_click_v14(Screen(), grounder(), app, 42, 10, mode="type")
        assert not loc["ok"] and "px" not in loc


class TestGeometry:
    @pytest.mark.parametrize("role", ROLES)
    @pytest.mark.parametrize("visible,showing", [(False, False), (True, False), (False, True), (True, True)])
    @pytest.mark.parametrize("ancestor", ("plain", "hidden", "offscreen", "collapsed", "expanded", "link", "defunct", "heading"))
    def test_real_tree_visibility(self, role, visible, showing, ancestor):
        n = Node(role, "Message", 900, 800, "EDITABLE", visible=visible, showing=showing)
        flags = {"collapsed": ["EXPANDABLE"], "expanded": ["EXPANDABLE", "EXPANDED"], "defunct": ["DEFUNCT"]}
        root = Node(ancestor if ancestor in ("link", "heading") else "panel", "", 600, 600,
                    *flags.get(ancestor, []), visible=ancestor != "hidden", showing=ancestor != "offscreen", children=(n,))
        c = tree(root).find_control(["Message"], mode="type")
        assert bool(c) == (visible and showing and ancestor in ("plain", "expanded"))

    @pytest.mark.parametrize("size", RESOLUTIONS)
    @pytest.mark.parametrize("origin", OFFSETS)
    @pytest.mark.parametrize("scale", SCALES)
    @pytest.mark.parametrize("point", [(0, 0), (1000, 1000), (432, 911), (931, 415), (510, 502)])
    def test_native_scale_roundtrip_and_crop(self, size, origin, scale, point):
        w, h = size
        left, top = origin
        bounds = g.Bounds(*origin, *size)
        act = hd.LinuxFastActuator.__new__(hd.LinuxFastActuator)
        act.screen = NS(screen_w=w, screen_h=h, mon_left=left, mon_top=top)
        x, y = act.denorm(*point)
        assert (x, y) == bounds.pixel(*point)
        assert left <= x < left + w and top <= y < top + h
        # Qt receives logical coordinates local to a monitor, anchored at the native origin.
        logical = ((x-left)/scale, (y-top)/scale)
        assert abs(logical[0] - point[0] * (w/scale) / 1000) <= 1
        assert abs(logical[1] - point[1] * (h/scale) / 1000) <= 1
        crop, sub = bounds.crop(NS(crop=lambda box: box), x, y, 420, 320)
        assert sub.contains(x, y) and crop[2]-crop[0] == 420 and crop[3]-crop[1] == 320
        assert sub.pixel(*(n*1000 for n in sub.unit(x, y))) == (x, y)

    @pytest.mark.parametrize("phrase", ("Ask Gemini", "Message...", "Type a message", "Reply to", "Write a message", "Search...", "Enter text"))
    @pytest.mark.parametrize("origin", OFFSETS)
    @pytest.mark.parametrize("size", RESOLUTIONS)
    def test_ocr_placeholder_wins(self, phrase, origin, size):
        w, h = size
        b = g.Bounds(*origin, w, h)
        words = [("Gemini", 5, 30, 105, 60), ("New chat", 200, 300, 320, 325),
                 (phrase, 10, h-110, 100, h-80), (phrase, w//2, h-135, w//2+80, h-105)]
        hit = g.rank(g.ocr_candidates(words, *origin), "Search" if phrase.startswith("Search") else "Gemini",
                     "type", b, hint=b.pixel(20, 30), ocr=True)
        assert (hit["px"], hit["py"]) == (origin[0]+w//2+40, origin[1]+h-120)

    @pytest.mark.parametrize("name", ["Gemini", "New chat", "Logo", "ChatGPT", "Sidebar", "Ask Gemini"])
    @pytest.mark.parametrize("x,y", [(770, 80), (20, 720), (17, 28)])
    def test_header_sidebar_exclusions(self, name, x, y):
        c = dict(name=name, role="ocr", px=x, py=y)
        assert g.score_control(c, "Gemini", "type", g.Bounds(0, 0, 1920, 1080), ocr=True) is None

    @pytest.mark.parametrize("offset", OFFSETS)
    @pytest.mark.parametrize("mode,desc,n", [("type", "Gemini", 1), ("click", "Send icon", 2),
                                           ("click", "Attach", 2), ("click", "Close", 2), ("click", "Preferences", 1)])
    def test_zoom_only_for_icons(self, monkeypatch, offset, mode, desc, n):
        calls = []
        def respond(**kw):
            calls.append((kw["prompt"], Image.open(io.BytesIO(kw["jpeg_bytes"])).size))
            return {"found": True, "x": 500, "y": 500}, "fake", 5
        monkeypatch.setattr(router.ROUTER, "vision_json", respond)
        loc = hd._ground_click_v14(Screen(offset=offset), grounder(), desc, mode=mode)
        assert (loc["px"], loc["py"]) == (offset[0]+400, offset[1]+250)
        assert len(calls) == n
        if mode == "type":
            assert g.TYPE_PROMPT in calls[0][0]
        if n == 2:
            assert calls[1][1] == (420, 320)


class TestRecovery:
    @pytest.mark.parametrize("dx,dy", [(0, 0), (45, 0), (46, 0), (27, 36), (28, 36), (-45, 0), (0, -44), (32, 32)])
    @pytest.mark.parametrize("title", ("Gemini", "Slack", "Konsole", "ChatGPT", "Discord", "Claude"))
    @pytest.mark.parametrize("changed,reset", [(True, False), (False, False), (True, True), (False, True)])
    def test_guard_at_second_click(self, dx, dy, title, changed, reset):
        guard = hd.CLICK_GUARD
        after = "New chat" if reset else title
        guard.record(-45, 67, changed, title, tool="hyperdive_write", control_name="Message",
                     frame_dhash="a", reset=reset, after_title=after)
        expected = dx**2 + dy**2 <= 45**2
        assert guard.is_dead_spot(-45+dx, 67+dy, after, "a" if not changed else "b") is expected
        assert not guard.is_dead_spot(-45, 67, "Unrelated")
        pivot = guard.pivot("test")
        assert pivot["state"] == "LOOP_BREAKER_PIVOT" and pivot["banned_region"] == [-45, 67, 45]
        guard.record(300, 200, True, after)
        assert guard.is_dead_spot(-45, 67, after, "a")
        assert guard.is_dead_spot(-45, 67, after, "b") == (not changed or reset)

    @pytest.mark.parametrize("app", APPS[:7])
    @pytest.mark.parametrize("after", ["New chat", "New conversation", "New thread", "Same", "Work notes"])
    @pytest.mark.parametrize("explicit", [False, True])
    def test_reset_or_intentional(self, app, after, explicit):
        assert g.unintended_reset(app, f"{after} - {app}", "New chat" if explicit else "Message") == (
            not explicit and after.startswith("New "))

    @pytest.mark.parametrize("n", range(1, 6))
    @pytest.mark.parametrize("old", [None, b"", b"old data", b"\xff\x00\n"])
    @pytest.mark.parametrize("conflict", [False, True])
    def test_rewind_file_stack(self, n, old, conflict, tmp_path):
        path = tmp_path / "old work"
        if old is not None:
            path.write_bytes(old)
        act = Mock()
        for step in range(n):
            res = hd.execute_tool_call(Screen(), act, None, "hyperdive_write_file",
                                       {"workdir": str(tmp_path), "filename": path.name, "content": str(step)})
            assert res["ok"]
        if conflict:
            path.write_bytes(b"later user edit")
        r = hd.ACTION_LEDGER.rewind(act, n)
        assert r["ok"] is not conflict
        if conflict:
            assert path.read_bytes() == b"later user edit" and not r["rewound"]
        else:
            assert (path.read_bytes() if path.exists() else None) == old
            assert len(r["rewound"]) == n
            assert not hd.ACTION_LEDGER.rewind(act)["ok"]
        act.press_keys.assert_not_called()

    @pytest.mark.parametrize("app", APPS[:7])
    @pytest.mark.parametrize("outcome", ["sent", "newline", "draft", "unknown", "no text", "misfocus", "lost", "draft only"])
    @pytest.mark.parametrize("method", ["instant", "auto"])
    def test_full_write_transaction(self, monkeypatch, app, outcome, method):
        win = {**WIN, "title": f"{app} - Brave"}
        monkeypatch.setattr(hd, "_window", lambda: win)
        monkeypatch.setattr(hd, "ensure_real_window_focused", lambda: win)
        monkeypatch.setattr(hd.time, "sleep", lambda t: None)
        node = Node("entry", "Message", 450, 411, "EDITABLE")
        monkeypatch.setattr(hd, "ATSPI", tree(Node("link", app, 20, 30), node))
        monkeypatch.setattr(hd, "_fast_xy_vision_locate", lambda *a, **kw: None)
        monkeypatch.setattr(router.ROUTER, "vision_json", lambda *a, **kw: ({"focused": False}, "test", 1))
        act = Mock()
        def click(x, y, *a, **kw):
            assert (x, y) == (450, 411)
            if outcome != "misfocus":
                node.states.add("FOCUSED")
            return "focus", 1
        def write(text, enter, clear, mode):
            assert enter is False and "FOCUSED" in node.states and mode == method
            if outcome != "no text":
                node.value = text
            if outcome == "lost":
                node.states.discard("FOCUSED")
            return "typed"
        act.click_smooth.side_effect = click
        act.write_skydive.side_effect = write
        act.press_keys.side_effect = lambda key: key
        states = ["newline", "sent"] if outcome == "newline" else [outcome]
        evidence = Mock(side_effect=states)
        monkeypatch.setattr(hd, "_delivery_state", evidence)
        goal = f"Send a message to {app}" if outcome != "draft only" else f"Draft only, do not send to {app}"
        args = hd.intent_args("hyperdive_write", {"text": "I am HyperDive", "target": app, "mode": method}, goal)
        result = hd._write(Screen(), act, grounder(), args, None, None)
        assert result["ok"] == (outcome in ("sent", "newline", "draft only"))
        assert bool(result.get("submitted")) == (outcome in ("sent", "newline"))
        assert act.click_smooth.call_count == 1
        assert act.write_skydive.call_count == (outcome != "misfocus")
        keys = [c.args[0] for c in act.press_keys.call_args_list]
        expected = {"newline": ["Return", "ctrl+Return"], "misfocus": ["Tab"], "lost": [],
                    "draft only": [], "no text": ["Tab"]}.get(outcome, ["Return"])
        assert keys == expected
        if outcome in ("no text", "misfocus"):
            assert result["state"] == "LOOP_BREAKER_PIVOT"
            assert hd.CLICK_GUARD.is_dead_spot(451, 412, win["title"])

    @pytest.mark.parametrize("value,expected", [("hello\n", "newline"), ("hello", "draft"), ("", "unknown")])
    def test_submission_requires_evidence(self, monkeypatch, value, expected):
        monkeypatch.setattr(hd.time, "sleep", lambda t: None)
        node = Node("entry", "Message", 450, 411, "EDITABLE", "FOCUSED", value=value)
        monkeypatch.setattr(hd, "ATSPI", tree(node))
        assert hd._delivery_state(Screen(), grounder().ocr, g.Bounds(0, 0, 800, 500), "Gemini", (450, 411),
                                  "hello", FRAME, WIN, "hello") == expected

    @pytest.mark.parametrize("lag", [1, 5, 12, 19, 25])
    def test_guard_expires(self, monkeypatch, lag):
        monkeypatch.setattr(g.time, "monotonic", lambda: 10)
        hd.CLICK_GUARD.record(10, 40, False, "Gemini")
        monkeypatch.setattr(g.time, "monotonic", lambda: 10+lag)
        assert hd.CLICK_GUARD.is_dead_spot(10, 40, "Gemini") == (lag <= 18)


FOLDERS = ("Project", "two words", "one-two", "v1.2", "हैलो", "notes (old)", "code_example", "x+y")


class TestWorkspace:
    @pytest.mark.parametrize("folder", FOLDERS)
    @pytest.mark.parametrize("kind", ["Konsole", "Dolphin", "Visual Studio Code", "Kate"])
    @pytest.mark.parametrize("mode", ["absolute", "project", "home", "editor"])
    def test_active_tab_not_last_child(self, folder, kind, mode, tmp_path):
        proc = tmp_path / "proc"
        wd = tmp_path / "Documents" / folder
        wd.mkdir(parents=True)
        sibling = tmp_path / "other"
        sibling.mkdir()
        file = wd / "work file.py"
        file.write_text("pass")
        for n, d in ((90, tmp_path), (101, wd), (113, sibling)):
            path = proc / str(n)
            task = path / "task" / str(n + 1000)
            task.mkdir(parents=True)
            (task / "children").write_text("101 113" if n == 90 else "")
            (path / "cwd").symlink_to(d, target_is_directory=True)
        title = {"absolute": str(wd), "project": folder, "home": f"~/Documents/{folder}", "editor": str(file)}[mode]
        if kind == "Visual Studio Code":
            title = "a.py - " + title
        win = {"title": f"{title} : bash — {kind}", "pid": 90}
        assert ws.active_directory(win, proc, tmp_path) == str(wd)

    @pytest.mark.parametrize("folder", FOLDERS)
    @pytest.mark.parametrize("filename", ["f.py", "data/file 2.txt", "नमस्ते", "a'b", "-dash", "c++/main.cpp"])
    @pytest.mark.parametrize("absolute", [True, False])
    def test_read_write_locked(self, tmp_path, folder, filename, absolute):
        wd = tmp_path / folder
        wd.mkdir()
        name = str(wd / filename) if absolute else filename
        s = f"{folder}\nΩ  {filename}\n"
        res = hd.write_file_in_cwd(name, s, wd)
        assert res["ok"] and res["bytes"] == len(s.encode())
        assert hd.read_file_in_cwd(name, wd)["content"] == s
        assert (wd / filename).read_text() == s

    @pytest.mark.parametrize("folder", FOLDERS)
    @pytest.mark.parametrize("escape", ["relative", "absolute", "symlink", "missing workdir"])
    def test_invalid_path_denied(self, tmp_path, folder, escape):
        wd = tmp_path / folder
        wd.mkdir()
        out = tmp_path / "outside"
        out.write_text("safe")
        (wd / "jump").symlink_to(out)
        filename = {"relative": "../outside", "absolute": str(out), "symlink": "jump", "missing workdir": "f"}[escape]
        if escape == "missing workdir":
            wd = wd / "missing"
        assert not hd.write_file_in_cwd(filename, "bad", wd)["ok"]
        assert not hd.read_file_in_cwd(filename, wd)["ok"]
        assert not hd._run_code_in_cwd_v15("pass", filename, workdir=wd, show_terminal=False)["ok"]
        assert out.read_text() == "safe"

    @pytest.mark.parametrize("folder", FOLDERS)
    @pytest.mark.parametrize("rc", [0, 1, 2, 42])
    @pytest.mark.parametrize("visible", [True, False])
    def test_code_once_real_exit(self, monkeypatch, tmp_path, folder, rc, visible):
        wd = tmp_path / folder
        wd.mkdir()
        mirror = Mock(return_value="konsole")
        monkeypatch.setattr(hd, "_mirror_result", mirror)
        code = ("import sys,os\nprint(os.getcwd())\nprint('oops',file=sys.stderr)\n"
                "with open('count','a') as f: f.write('1')\n" + f"sys.exit({rc})")
        result = hd._run_code_in_cwd_v15(code, "sub dir/one.py", workdir=wd, show_terminal=visible)
        assert result["ok"] == (rc == 0) and result["exit_code"] == rc
        assert result["stderr"] == "oops\n" and result["stdout"].strip() == str(wd)
        assert (wd / "count").read_text() == "1" and mirror.call_count == visible

    @pytest.mark.parametrize("app", APPS)
    @pytest.mark.parametrize("key", [None, "Return", "ctrl+Return"])
    @pytest.mark.parametrize("invalid", ["expiry", "miss", "corrupt"])
    def test_skill_lifetime(self, app, key, invalid, tmp_path, monkeypatch):
        win = {**WIN, "title": f"Private note - {app}", "wm_class": "Brave" if app == "Brave" else app}
        k = ws.skill_key(win, "address" if app == "Brave" else "composer")
        assert k and "Private" not in k
        path = tmp_path / "skills_cache.json"
        mem = ws.SkillMemory(path)
        mem.remember(k, g.Bounds(0, 0, 1000, 800), (500, 720), key)
        mem = ws.SkillMemory(path)
        b = g.Bounds(-1920, 300, 1920, 1080)
        assert mem.recall(k, b) == {"point": (-960, 1272), "key": key}
        assert path.stat().st_mode & 0o777 == 0o600
        if invalid == "expiry":
            now = ws.time.time()
            monkeypatch.setattr(ws.time, "time", lambda: now + mem.ttl + 1)
        elif invalid == "corrupt":
            path.write_text("{")
        else:
            mem.invalidate(k)
        assert ws.SkillMemory(path).recall(k, b) is None


ERRORS = ("[Errno 2]", "No such file or directory", "Traceback", "SyntaxError", "NameError", "TypeError",
          "ModuleNotFoundError", "command not found", "Permission denied", "Exited with code 2", "Exited with code 127",
          "ImportError", "IndentationError", "Segmentation fault", "FileNotFoundError", "ZeroDivisionError")
PASS = {"verified": True, "reason": "Visible in thread", "correct_window": True, "submitted": True}


class TestVerifier:
    @pytest.mark.parametrize("err", ERRORS)
    @pytest.mark.parametrize("where", ["top", "middle", "bottom", "only"])
    @pytest.mark.parametrize("style", [str.lower, str.upper, str.swapcase, str.title])
    def test_full_ocr_scan_blocks_audit(self, err, where, style):
        fill = "console output\n" * 240
        text = (fill if where in ("bottom", "middle") else "") + style(err) + "\n" + (
            fill if where in ("top", "middle") else "")
        scr = Screen()
        r = hd.verify_goal_on_screen(scr, None, "fix this error", trace=[{"ok": True, "exit_code": 0}],
                                     ocr_engine=grounder(text=text, available=True).ocr)
        assert r["verify_level"] == "DETERMINISTIC_OCR" and "Visible error" in r["reason"]
        assert not r["verified"] and scr.count == 1

    @pytest.mark.parametrize("rc", [-9, 1, 2, 42, 126, 127, 137, 255])
    @pytest.mark.parametrize("ok", [True, False, None])
    @pytest.mark.parametrize("tool", ["hyperdive_shell", "hyperdive_run_code", "hyperdive_chain"])
    def test_trace_preempts_capture(self, rc, ok, tool):
        scr = Screen()
        r = hd.verify_goal_on_screen(scr, None, "leave the error on screen",
                                     trace=[{"ok": True}, {"ok": ok, "exit_code": rc, "tool": tool}])
        assert not r["verified"] and r["verify_level"] == "DETERMINISTIC_TOOL" and scr.count == 0

    @pytest.mark.parametrize("rc", [0, None])
    def test_false_ok_always_rejected(self, rc):
        assert not hd.verify_goal_on_screen(None, None, "task", trace=[{"ok": False, "exit_code": rc}])["verified"]

    @pytest.mark.parametrize("app", APPS[:7])
    @pytest.mark.parametrize("failure", ("timeout", "http", "exception", "string", "int", "draft", "wrong",
                                        "no reason", "missing", "negative", "null", "malformed", "no submit"))
    @pytest.mark.parametrize("level", ["LOW", "HIGH"])
    def test_never_rubber_stamp(self, monkeypatch, app, failure, level):
        monkeypatch.setattr(hd, "_window", lambda: {"title": app})
        overrides = {"string": {"verified": "false"}, "int": {"verified": 1}, "draft": {"submitted": False},
                     "wrong": {"correct_window": False}, "no reason": {"reason": " "}, "negative": {"verified": False},
                     "null": {"verified": None}, "malformed": {"correct_window": "true"}}
        errors = {"timeout": TimeoutError(), "exception": ValueError(), "http": RuntimeError("HTTP 503")}
        def audit(**kw):
            if failure in errors:
                raise errors[failure]
            data = {**PASS, **overrides.get(failure, {}), "final_answer": "untrusted success"}
            if failure == "no submit":
                del data["submitted"]
            return ({} if failure == "missing" else data), "vision", 8
        critic = Mock(side_effect=audit)
        monkeypatch.setattr(router.ROUTER, "vision_json", critic)
        r = hd.verify_goal_on_screen(Screen(), None, f"Send a message to {app}", verify_level=level,
                                    candidate_summary="I already completed it!",
                                    ocr_engine=grounder(available=True, text="first\nlast sentence").ocr)
        critic.assert_called_once()
        kw = critic.call_args.kwargs
        assert kw["thinking_level"] == ("HIGH" if level == "HIGH" else "MEDIUM")
        assert "I already completed it!" not in kw["prompt"]
        assert "last sentence" in kw["prompt"]
        assert not r["verified"] and not r["final_answer"]

    @pytest.mark.parametrize("app", APPS[1:7])
    def test_wrong_tab(self, app):
        r = hd.verify_goal_on_screen(Screen(), None, f"Send a message to {app}", ocr_engine=grounder(available=True).ocr)
        assert "Wrong active chat" in r["reason"] and r["verified"] is False

    @pytest.mark.parametrize("message", ["run Python", "fix a bug", "compile this file", "send to Gemini"])
    def test_clean_high_resolution_gate(self, monkeypatch, message):
        proof = Mock(return_value=(dict(PASS), "vision", 11))
        monkeypatch.setattr(router.ROUTER, "vision_json", proof)
        screen = Screen(Image.new("RGB", (1920, 1080)))
        r = hd.verify_goal_on_screen(screen, None, message, "LOW", ocr_engine=grounder(available=True, text="ok").ocr)
        assert r["verified"] and r["verify_level"] == "MEDIUM"
        assert screen.count == 1
        assert Image.open(io.BytesIO(proof.call_args.kwargs["jpeg_bytes"])).size == (1600, 900)

    def test_error_exception_applies_only_to_requested_error(self, monkeypatch):
        proof = Mock(return_value=(dict(PASS), "fake", 1))
        monkeypatch.setattr(router.ROUTER, "vision_json", proof)
        for goal, ok in [("leave the error on screen", True), ("don't leave the error on screen", False),
                         ("fix the error", False)]:
            r = hd.verify_goal_on_screen(Screen(), None, goal, ocr_engine=grounder(available=True, text="[Errno 2]").ocr)
            assert r["verified"] is ok
        assert proof.call_count == 1

    def test_real_native_tesseract(self):
        img = Image.new("RGB", (1420, 240), "#121212")
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 26)
        ImageDraw.Draw(img).multiline_text((25, 50), "python3: can't open file '/tmp/hd_bug/fib.py'\n"
                                           "[Errno 2] No such file or directory\n--- Exited with code 2 ---",
                                           font=font, fill="white", spacing=12)
        r = hd.verify_goal_on_screen(Screen(img), None, "run fib.py", ocr_engine=hd.LocalCropOCR())
        assert not r["verified"] and "Visible error" in r["reason"]


LEVELS = ("MINIMAL", "LOW", "MEDIUM", "HIGH")
SB = ("sandbase", "deepseek/deepseek-v4.1-flash-1214")
FLASH = [("gemini", "gemini-3.5-flash-lite"), ("gemini", "gemini-3.8-flash")]
HELIUM = ("gemini", "gemini-helium")
DEEP = [("codex", name) for name in ("gpt-6.1-terra", "gpt-6.3-astra", "gpt-6.2-sol")]


@pytest.fixture
def brain(monkeypatch):
    monkeypatch.setattr(router, "httpx", None)
    return router.SmartModelRouter()


def providers(monkeypatch, mask=7):
    if mask & 1:
        monkeypatch.setenv("GEMINI_API_KEY", "offline")
    if mask & 2:
        monkeypatch.setenv("SANDBASE_API_KEY", "offline")
    monkeypatch.setattr(router, "_codex_logged_in", lambda: bool(mask & 4))


class TestRouter:
    @pytest.mark.parametrize("level", LEVELS)
    @pytest.mark.parametrize("mask", range(8))
    @pytest.mark.parametrize("primary", ["GPT", "DUAL"])
    def test_cascade(self, monkeypatch, brain, level, mask, primary):
        providers(monkeypatch, mask)
        monkeypatch.setenv("HYPERDIVE_PRIMARY", primary)
        if level in LEVELS[:2]:
            monkeypatch.setattr(router, "_codex_logged_in", forbidden)
        chain = FLASH + [SB, HELIUM] if level in LEVELS[:2] else DEEP + [HELIUM, SB]
        expected = [m for m in chain if mask & {"gemini": 1, "sandbase": 2, "codex": 4}[m[0]]]
        assert brain.get_cascade(level) == expected

    @pytest.mark.parametrize("pair", FLASH + [SB, HELIUM] + DEEP)
    @pytest.mark.parametrize("http,ttl", [(429, 65), (503, 30), (400, 300), (404, 300)])
    @pytest.mark.parametrize("when", [0, -0.01, 0.01, 10])
    def test_breaker_cooldown(self, monkeypatch, brain, pair, http, ttl, when):
        providers(monkeypatch)
        monkeypatch.setattr(router.time, "monotonic", lambda: 501)
        level = "HIGH" if pair in DEEP else "LOW"
        original = brain.get_cascade(level)
        brain._trip_breaker(*pair, f"HTTP {http}")
        monkeypatch.setattr(router.time, "monotonic", lambda: 501 + ttl + when)
        assert brain.get_cascade(level) == [p for p in original if p != pair or when >= 0]

    @pytest.mark.parametrize("model", DEEP)
    @pytest.mark.parametrize("image", [None, b"jpeg bytes"])
    @pytest.mark.parametrize("prompt", ["--flag", "one\ntwo", "Unicode Ω", "stdin with -i", 'nested {"k":1}'])
    def test_codex_stdin(self, monkeypatch, brain, model, image, prompt):
        paths = []
        def cli(args, **kw):
            assert kw["input"] == prompt and prompt not in args
            assert args[args.index("-m")+1] == model[1]
            if image:
                paths.append(Path(args[-1]))
                assert args[-2] == "-i" and paths[-1].read_bytes() == image
            else:
                assert "-i" not in args
            paths.append(Path(args[args.index("-o")+1]))
            paths[-1].write_text('{"done":true}')
            return NS(returncode=0, stdout="", stderr="")
        monkeypatch.setattr(router, "_codex_bin", lambda: "mock-codex")
        monkeypatch.setattr(subprocess, "run", cli)
        assert json.loads(brain._call_codex(model[1], prompt, image)) == {"done": True}
        assert paths and all(not p.exists() for p in paths)

    @pytest.mark.parametrize("model", FLASH + [HELIUM])
    @pytest.mark.parametrize("level", LEVELS)
    @pytest.mark.parametrize("cfg", [{}, {"thinking_config": "bad"}, {"thinkingConfig": "invalid"}])
    def test_gemini_options(self, monkeypatch, brain, model, level, cfg):
        from google import genai
        providers(monkeypatch)
        client = Mock()
        constructor = Mock(return_value=client)
        monkeypatch.setattr(genai, "Client", constructor)
        for _ in range(2):
            brain._call_gemini_safe(model[1], [], cfg, level)
        constructor.assert_called_once()
        opts = constructor.call_args.kwargs["http_options"]
        assert opts.timeout == 15000 and opts.retry_options.attempts == 1
        actual = client.models.generate_content.call_args.kwargs["config"].model_dump(exclude_none=True)
        if model == HELIUM:
            assert actual["thinking_config"]["thinking_level"] == level
        elif level in ("MINIMAL", "LOW"):
            assert actual["thinking_config"] == {"thinking_budget": 0}
        else:
            assert "thinking_config" not in actual

    @pytest.mark.parametrize("prefix", ["text", "{oops}", '{"stale":true}', "{}", "analysis {nested", chr(96)*3+"json\n"])
    @pytest.mark.parametrize("suffix", ["", "\n"+chr(96)*3, "noise", " {unfinished", "\nend."])
    @pytest.mark.parametrize("content", ["{}", '{"hello":42}', "}}{", "Ω"])
    def test_final_nested_object(self, prefix, suffix, content):
        plan = {"done": False, "tool_calls": [{"name": "hyperdive_write", "args": {"text": content}}]}
        assert router._extract_json_obj(prefix + json.dumps(plan) + suffix) == plan

    @pytest.mark.parametrize("tokens", [1, 64, 128, 256, 512, 1023, 1024, 4096])
    @pytest.mark.parametrize("tools", [None, [{"type": "function"}]])
    def test_sandbase_budget(self, monkeypatch, brain, tokens, tools):
        providers(monkeypatch)
        http = Mock()
        http.post.return_value = NS(status_code=200, json=lambda: {"ok": True})
        brain._http = http
        brain._call_sandbase(SB[1], [], max_tokens=tokens, tools=tools, json_mode=True)
        call = http.post.call_args
        assert call.args[0] == "https://api.sandbase.ai/v1/chat/completions"
        payload = call.kwargs["json"]
        assert payload["max_tokens"] == max(1024, tokens)
        assert ("tools" in payload) is bool(tools)
        assert ("response_format" in payload) is (not tools)

    @pytest.mark.parametrize("index", range(21))
    def test_real_declarations(self, index):
        from google.genai import types
        decl = hd._skydive_v12_tool_declarations(types)[index]
        item = hd._to_openai_tools([decl])[0]["function"]
        assert item["name"] == decl.name and item["parameters"]["type"] == "object"
        def check(schema):
            assert schema["type"] in ("object", "integer", "string", "number", "array", "boolean")
            if schema["type"] == "array":
                check(schema["items"])
            if schema["type"] == "object":
                assert set(schema.get("required", [])) <= schema["properties"].keys()
                for child in schema["properties"].values():
                    check(child)
        check(item["parameters"])
        assert types.FunctionDeclaration(**item).name == decl.name

    @pytest.mark.parametrize("level", LEVELS)
    def test_vision_failover(self, monkeypatch, brain, level):
        providers(monkeypatch)
        fast = level in LEVELS[:2]
        call = Mock(side_effect=RuntimeError("HTTP 503"))
        brain._call_codex = call
        brain._call_gemini_safe = Mock(side_effect=[RuntimeError("HTTP 429"), NS(text='{"x":1}')] if fast else [NS(text='{"x":1}')])
        obj, model, _ = brain.vision_json("test", b"image", level)
        assert obj == {"x": 1} and model == "gemini:" + (FLASH[1][1] if fast else HELIUM[1])
        assert call.call_count == (0 if fast else 3)
        assert brain.telemetry[0] == ("Fast" if fast else "Deep")


class TestIntegration:
    @pytest.mark.parametrize("failure", ("exit", "missing", "output", "cancel", "invalid", "success"))
    def test_chain_prerequisites(self, monkeypatch, tmp_path, failure):
        monkeypatch.setattr(hd, "get_active_window_cwd", lambda: str(tmp_path))
        cancel = threading.Event()
        script = "print('hello')\n" + ("raise SystemExit(9)" if failure == "exit" else "")
        steps = [{"op": "write_file", "filename": "run.py", "content": script},
                 {"op": "run_code", "filename": "missing.py" if failure == "missing" else "run.py", "in_terminal": False},
                 {"op": "verify", "expect_stdout": "other" if failure == "output" else "hello"},
                 {"op": "write_file", "filename": "last", "content": "complete"}]
        if failure == "invalid":
            steps[-1]["op"] = "unknown"
        if failure == "cancel":
            cancel.set()
        result = hd.execute_tool_call(Screen(), None, grounder(), "hyperdive_chain", {"steps": steps}, cancel)
        assert result["ok"] == (failure == "success")
        assert (tmp_path / "last").exists() == (failure == "success")
        if failure in ("cancel", "invalid"):
            assert not (tmp_path / "run.py").exists()
        if failure == "exit":
            assert result["exit_code"] == 9 and result["failed_step"] == 2
        if failure == "success":
            assert hd.ACTION_LEDGER.rewind(None, 2)["ok"]
            assert not (tmp_path / "run.py").exists() and not (tmp_path / "last").exists()

    @pytest.mark.parametrize("wrong", [True, False])
    def test_chain_open_wait_focus_send(self, monkeypatch, wrong):
        fg = {**WIN, "title": "start"}
        monkeypatch.setattr(hd, "_window", lambda: fg.copy())
        monkeypatch.setattr(hd.time, "sleep", lambda seconds: None)
        monkeypatch.setattr(hd, "list_desktop_windows", lambda **kw: [fg])
        def opened(url):
            fg.update(title="ChatGPT" if wrong else "Gemini")
            return {"ok": True, "opened_url": url}
        monkeypatch.setattr(hd, "open_app_or_url", opened)
        write = Mock(return_value={"ok": True, "typed": True, "submitted": True})
        monkeypatch.setattr(hd, "_write", write)
        steps = [{"op": "open", "target": "https://gemini.google.com/app"},
                 {"op": "wait_window", "title": "Gemini", "ms": 20},
                 {"op": "write", "text": "hello", "target": "Ask Gemini"}]
        result = hd.execute_tool_call(Screen(), None, grounder(), "hyperdive_chain",
                                      {"goal": "send a message to Gemini", "steps": steps})
        assert result["ok"] is not wrong and write.call_count == (not wrong)
        if not wrong:
            assert result["submitted"] and write.call_args.args[3]["send"]

    @pytest.mark.parametrize("target,shortcut", list(hd._BROWSER_KEYS.items()))
    def test_browser_shortcuts(self, target, shortcut):
        act = Mock()
        res = hd.execute_tool_call(Screen(), act, grounder(), "hyperdive_click", {"target": target})
        act.press_keys.assert_called_once_with(shortcut, repeat=1)
        act.click_smooth.assert_not_called()
        assert res["shortcut"] == shortcut

    @pytest.mark.parametrize("collision", [True, False])
    def test_concurrency_and_rollback(self, tmp_path, monkeypatch, collision):
        barrier = threading.Barrier(2, timeout=3)
        original = hd.write_file_in_cwd
        def write(*args, **kwargs):
            barrier.wait()
            return original(*args, **kwargs)
        monkeypatch.setattr(hd, "write_file_in_cwd", write)
        calls = [{"name": "hyperdive_write_file", "args": {"filename": path, "content": path, "workdir": tmp_path}}
                 for path in ("a", "./a" if collision else "b")]
        results = hd._parallel_file_batch(calls)
        if collision:
            assert results is None and not list(tmp_path.iterdir())
        else:
            assert all(r["ok"] for r in results) and (tmp_path / "b").read_text() == "b"
            assert hd.ACTION_LEDGER.rewind(None, 2)["ok"] and not list(tmp_path.iterdir())

    def test_planner_pivots_and_relaxes(self, monkeypatch):
        plans, levels = [], []
        def step(**kw):
            levels.append(kw["thinking_level"])
            plans.append(list(kw["history"]))
            if len(levels) <= 2:
                return "", [{"id": "c1", "name": "hyperdive_click", "args": {"target": "Message"}}], "test", 1
            return "I claim it worked", [], "test", 2
        monkeypatch.setattr(router.ROUTER, "autopilot_step", step)
        monkeypatch.setattr(hd, "execute_tool_call", Mock(side_effect=[hd.CLICK_GUARD.pivot("reset"), {"ok": True}]))
        monkeypatch.setattr(router.ROUTER, "vision_json", Mock(side_effect=[
            ({"verified": False, "reason": "wrong screen"}, "fake", 2), (PASS, "fake", 2)]))
        r = hd.run_autonomous_autopilot(Screen(), None, grounder(available=True), "click button", max_turns=4)
        assert levels == ["LOW", "MEDIUM", "LOW", "MEDIUM"] and r["verified"]
        assert plans[1][-1]["result"]["state"] == "LOOP_BREAKER_PIVOT"
        assert "wrong screen" in plans[3][-1]["text"]
        assert "claim" not in r["summary"]

    @pytest.mark.parametrize("app", APPS[:7])
    @pytest.mark.parametrize("verb", ["draft a message for", "do not send to", "type to", "send a message to"])
    def test_explicit_send_intent(self, app, verb):
        goal = f"{verb} {app}"
        assert hd._send_goal(goal) == verb.startswith("send")

    def test_ledger_refuses_changed_window(self, monkeypatch):
        ledger = hd.ACTION_LEDGER
        before = ledger.snapshot_before()
        now = {**WIN, "dec_id": "81", "pid": 88}
        monkeypatch.setattr(hd, "_window", lambda: now.copy())
        ledger.record("hyperdive_open", {}, before, {"ok": True})
        now.update(title="User document")
        assert not ledger.rewind(Mock())["ok"]
        assert len(ledger._stack) == 1

    @pytest.mark.parametrize("model", ["gemini-4-live", FLASH[0][1], FLASH[1][1]])
    def test_voice_schema(self, model):
        from google.genai import types
        from hyperdive_voice import SkydiveVoiceSession
        config = SkydiveVoiceSession(model=model)._build_live_config(types, {}, "offline")
        assert (config.thinking_config is None) == (model != "gemini-4-live")
        assert "hyperdive_chain" in [d.name for d in config.tools[0].function_declarations]

    def test_spreadsheet_and_chart(self, tmp_path, monkeypatch):
        from openpyxl import load_workbook
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        result = hd.create_pro_spreadsheet("Report", ["Month", "Units"], [["Jan", "20"], ["Feb", "30"]],
                                           filename="totals.xlsx", chart_category_col=1, chart_value_col=2,
                                           chart_title="Monthly", open_after=False)
        assert result["ok"] and Path(result["file_path"]) == tmp_path / "totals.xlsx"
        workbook = load_workbook(result["file_path"])
        sheet = workbook.active
        assert sheet._charts and sheet.freeze_panes and sheet.merged_cells.ranges
        assert any(cell.data_type == "f" for row in sheet.rows for cell in row)
        workbook.close()

    def test_real_shell_timeout(self, tmp_path):
        result = hd.run_shell_smart("sleep 10", timeout_sec=0.06, workdir=str(tmp_path))
        assert not result["ok"] and result["timed_out"] and result["exit_code"] != 0


class TestHardening:
    @pytest.mark.parametrize("origin", OFFSETS)
    def test_adjacent_window_excluded(self, monkeypatch, origin):
        left, top = origin
        viewport = g.Bounds(left+350, top, 450, 500)
        monkeypatch.setattr(hd, "ATSPI", tree(
            Node("entry", "Ask Gemini", left+200, top+430, "EDITABLE"),
            Node("entry", "Ask Gemini", left+390, top+30, "EDITABLE"),
            Node("entry", "Message", left+580, top+410, "EDITABLE")))
        r = hd._ground_click_v14(Screen(offset=origin), grounder(), "Gemini", mode="type", viewport=viewport)
        assert (r["px"], r["py"]) == (left+580, top+410)

    @pytest.mark.parametrize("app", APPS[:7])
    @pytest.mark.parametrize("op,field,value", [("key", "keys", "Return"), ("key", "keys", "ctrl+Enter"),
                                               ("click", "target", "Send"), ("click", "target", "paper plane")])
    def test_draft_cannot_be_submitted_separately(self, app, op, field, value):
        name = f"hyperdive_{op}"
        args = hd.intent_args(name, {field: value}, f"Draft only in {app}")
        act = Mock()
        r = hd.execute_tool_call(Screen(), act, None, name, args)
        assert r["ok"] is False and not act.mock_calls

    @pytest.mark.parametrize("app", APPS[:7])
    def test_prevent_planner_logo_click(self, app):
        args = hd.intent_args("hyperdive_click", {"target": app}, f"type to {app} that I am HyperDive")
        result = hd.execute_tool_call(Screen(), None, None, "hyperdive_click", args)
        assert result["state"] == "LOOP_BREAKER_PIVOT"

    @pytest.mark.parametrize("error", [TimeoutError, RuntimeError, ValueError])
    def test_strict_audit_no_fallback_approval(self, monkeypatch, brain, error):
        providers(monkeypatch)
        fake = Mock(side_effect=[error("failed"), NS(text=json.dumps(PASS))])
        monkeypatch.setattr(brain, "_call_gemini_safe", fake)
        monkeypatch.setattr(router, "ROUTER", brain)
        res = hd.verify_goal_on_screen(Screen(), None, "click save", "LOW", ocr_engine=grounder(available=True).ocr)
        assert fake.call_count == 1 and not res["verified"]

    def test_tesseract_worker_fallback(self, monkeypatch):
        ocr = hd.LocalCropOCR()
        monkeypatch.setattr(ocr._worker, "read", Mock(side_effect=BrokenPipeError()))
        img = Image.new("L", (900, 150), 255)
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 28)
        ImageDraw.Draw(img).text((100, 45), "Ask Gemini", font=font, fill=0)
        assert "ask gemini" in ocr.read_region_text(img)
        assert ocr._worker is None

    def test_browser_location_bar(self, monkeypatch):
        n = Node("entry", "Address bar", 410, 48, "EDITABLE")
        monkeypatch.setattr(hd, "ATSPI", tree(n))
        monkeypatch.setattr(hd.time, "sleep", lambda _: None)
        act = Mock()
        act.press_keys.side_effect = lambda k: n.states.add("FOCUSED") or k
        act.write_skydive.side_effect = lambda s, *args: setattr(n, "value", s) or "typed"
        r = hd._write(Screen(), act, grounder(), {"target": "address bar", "text": "https://example.org"}, None, None)
        assert r["ok"] and r["tier"] == "keyboard:ctrl+l"
        act.press_keys.assert_called_once_with("ctrl+l")
        act.click_smooth.assert_not_called()

    @pytest.mark.parametrize("present", [True, False])
    def test_delivery_thread_proof(self, monkeypatch, present):
        node = Node("entry", "Message", 450, 411, "EDITABLE", "FOCUSED", value="")
        monkeypatch.setattr(hd, "ATSPI", tree(node))
        monkeypatch.setattr(hd.time, "sleep", lambda _: None)
        after = FRAME.copy()
        after.paste("white", (175, 20, 240, 30))
        ocr = grounder(available=True).ocr
        ocr.read_region_text = Mock(side_effect=["my new message", "" if present else "my new message"])
        monkeypatch.setattr(router.ROUTER, "vision_json", Mock(return_value=({}, "fake", 1)))
        state = hd._delivery_state(Screen(after), ocr, g.Bounds(0, 0, 800, 500), "Gemini", (450, 411),
                                   "my new message", FRAME, WIN, "my new message")
        assert state == ("sent" if present else "unknown")

    def test_skill_submit_key_learned_only_after_delivery(self, monkeypatch, tmp_path):
        cache = ws.SkillMemory(tmp_path / "skills.json")
        monkeypatch.setattr(hd, "SKILLS", cache)
        monkeypatch.setattr(hd.time, "sleep", lambda _: None)
        n = Node("entry", "Message", 400, 375, "EDITABLE", "FOCUSED", value="")
        monkeypatch.setattr(hd, "ATSPI", tree(n))
        monkeypatch.setattr(hd, "_delivery_state", Mock(side_effect=["newline", "sent", "unknown"]))
        act = Mock()
        act.press_keys.side_effect = lambda k: k
        act.write_skydive.side_effect = lambda s, *args: setattr(n, "value", s) or "typed"
        args = {"target": "Gemini", "send": True, "text": "private"}
        result = hd._write(Screen(), act, grounder(), args, None, None)
        assert result["submitted"] and result["submit_key"] == "ctrl+Return"
        assert "private" not in cache.path.read_text()
        n.value = ""
        act.press_keys.reset_mock()
        result = hd._write(Screen(), act, grounder(), {**args, "text": "next"}, None, None)
        act.press_keys.assert_called_once_with("ctrl+Return")
        assert result["delivery_uncertain"] and not json.loads(cache.path.read_text())

    def test_qt_drawer_telemetry_and_hover(self, monkeypatch):
        monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
        from hyperdive_gui import QApplication, HyperDiveLogoWindow, QPoint, QPushButton, QCursor
        app = QApplication.instance() or QApplication([])
        logo = HyperDiveLogoWindow()
        try:
            logo.show()
            origin = logo.pos()
            drawer = logo.drawer
            drawer.slide_open()
            drawer._progress = 1
            drawer._position_and_clip()
            drawer.btn_ptt.show()
            drawer.btn_cancel.show()
            for button, label in [(drawer.btn_act, "Watch"), (drawer.btn_mic, "Muted"), (drawer.btn_echo, "PTT"),
                                  (drawer.btn_rewind, "Rewind"), (drawer.btn_ptt, "Talk")]:
                button.setText(label)
            drawer.lbl_state.setText("Acting")
            monkeypatch.setattr(router.ROUTER, "telemetry", ("Deep", "gpt-6.3-astra", 380))
            drawer.refresh_telemetry()
            logo._on_engine_event("user_text", {"text": "Hello HyperDive"})
            app.processEvents()
            assert drawer.telemetry.text() == "Deep · Astra 6.3 · 380ms"
            assert origin == logo.pos() and not drawer.grab().isNull()
            assert app.primaryScreen().geometry().contains(drawer.frameGeometry())
            assert not logo.caption.frameGeometry().intersects(drawer.frameGeometry())
            for b in drawer.card.findChildren(QPushButton):
                if b.isVisible():
                    assert b.sizeHint().width() <= b.width()
            drawer.txt_cmd.setFocus()
            monkeypatch.setattr(QCursor, "pos", lambda: QPoint(-800, -900))
            logo._hover_outside_since = hd.time.monotonic() - 1
            logo._poll_hover()
            assert drawer._anim_target_p == 0
        finally:
            logo._quit_all()

    @pytest.mark.parametrize("rc", [0, 2, 17])
    def test_visible_shell_not_replayed(self, monkeypatch, tmp_path, rc):
        popen = subprocess.Popen
        mirror = []
        def capture(args, **kw):
            if args[0] == "konsole":
                mirror.append(args)
                return Mock()
            return popen(args, **kw)
        monkeypatch.setattr(subprocess, "Popen", capture)
        monkeypatch.setattr(hd.shutil, "which", lambda exe: exe if exe == "konsole" else None)
        cmd = f"echo 1 >>times; echo stdout; echo stderr >&2; exit {rc}"
        r = hd.run_shell_smart(cmd, True, workdir=tmp_path)
        assert r["exit_code"] == rc and r["ok"] == (rc == 0)
        assert r["stdout"] == "stdout\n" and r["stderr"] == "stderr\n"
        assert (tmp_path / "times").read_text() == "1\n"
        assert len(mirror) == 1 and cmd not in " ".join(mirror[0])
        assert f"Exited with code {rc}" in mirror[0][-1]
