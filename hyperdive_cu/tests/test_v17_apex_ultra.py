"""HyperDive V17 Apex Ultra offline regression suite (runs with both unittest and pytest)."""
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hyperdive_actions as ha
import hyperdive_engine as hd
import hyperdive_grounding as g
import hyperdive_router as hr
import hyperdive_voice as hv

FRAME = Image.new("RGB", (1920, 1080), "#181a20")
CODE_WIN = dict(
    title="fib.py - myproject - Visual Studio Code",
    wm_class='"com.microsoft.vscode", "com.microsoft.VSCode"',
    dec_id="77",
    id="0x4d",
    pid=777,
    bounds=g.Bounds(0, 48, 1920, 1032),
)
BRAVE_WIN = dict(
    title="Gemini - Brave",
    wm_class="brave-browser",
    dec_id="88",
    id="0x58",
    pid=888,
    bounds=g.Bounds(0, 48, 1920, 1032),
)


class FakeScreen:
    def __init__(self, img=FRAME, offset=(0, 0)):
        self.img = img
        self.offset = offset
        self.calls = 0

    def capture_native_pil(self):
        self.calls += 1
        return (self.img, self.offset[0], self.offset[1], self.img.width, self.img.height)

    def capture_jpeg(self, **kw):
        return NS(jpeg_bytes=b"mock")


class FakeNode:
    def __init__(self, role, name, x, y, *states, children=(), visible=True, showing=True, w=80, h=24, value=""):
        self.role, self.name, self.children, self.value = role, name, children, value
        self.box = NS(x=x - w // 2, y=y - h // 2, width=w, height=h)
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


def make_desktop_atspi(active_children=(), panel_children=()):
    app_win = FakeNode("frame", "Brave", 960, 540, "ACTIVE", children=active_children)
    app = FakeNode("application", "brave-browser", 0, 0, children=(app_win,))
    panel_win = FakeNode("panel", "Plasma Top Bar", 960, 20, w=1920, h=40, children=panel_children)
    plasma = FakeNode("application", "plasmashell", 0, 0, children=(panel_win,))
    desktop = FakeNode("desktop", "desktop", 0, 0, children=(app, plasma))
    states = "ACTIVE VISIBLE SHOWING FOCUSED FOCUSABLE EDITABLE READ_ONLY EXPANDABLE EXPANDED DEFUNCT"
    ins = g.LinuxATSPIInspector.__new__(g.LinuxATSPIInspector)
    ins._atspi = NS(
        get_desktop=lambda i: desktop,
        CoordType=NS(SCREEN=1),
        StateType=NS(**{k: k for k in states.split()}),
    )
    return ins


class TestV17ApexUltra(unittest.TestCase):
    def setUp(self):
        hd._GROUND_CACHE.clear()
        hd.CLICK_GUARD = g.ClickStagnationGuard()

    # --- 1. VS Code Integrated Terminal ---
    def test_vscode_terminal_local_plans(self):
        p1 = ha.local_plan("open terminal inside vscode and run program there", BRAVE_WIN)
        self.assertEqual(p1[0], "hyperdive_vscode_terminal")
        self.assertEqual(p1[1]["action"], "run")
        self.assertTrue(p1[1]["use_active_file"])
        self.assertTrue(p1[1]["focus_code"])

        p2 = ha.local_plan("open terminal in vscode and run fib.py", CODE_WIN)
        self.assertEqual(p2[0], "hyperdive_vscode_terminal")
        self.assertEqual(p2[1]["filename"], "fib.py")

        p3 = ha.local_plan("run app.py in vscode terminal", CODE_WIN)
        self.assertEqual(p3[0], "hyperdive_vscode_terminal")
        self.assertEqual(p3[1]["filename"], "app.py")

        p4 = ha.local_plan("open new terminal in vscode", CODE_WIN)
        self.assertEqual(p4[0], "hyperdive_vscode_terminal")
        self.assertEqual(p4[1]["action"], "open")
        self.assertTrue(p4[1]["new_terminal"])

        # Preserve V16 negative cases strictly
        self.assertIsNone(ha.local_plan("open terminal and type hello", CODE_WIN))
        self.assertIsNone(ha.local_plan("resize terminal then run tests", CODE_WIN))
        self.assertEqual(ha.extract_vscode_active_file(CODE_WIN), "fib.py")

    def test_vscode_terminal_opens_and_runs_active_file(self):
        with tempfile.TemporaryDirectory() as td:
            fib = Path(td) / "fib.py"
            fib.write_text("print(55)\n", encoding="utf-8")
            tab = dict(name="Terminal", role="page tab", px=380, py=680, box=g.Bounds(340, 668, 80, 24))
            act = Mock()
            act.press_keys.side_effect = lambda k, **kw: f"key({k})"
            act.click_smooth.side_effect = lambda x, y, *a, **kw: (f"click({x},{y})", 2.0)
            act.write_skydive.side_effect = lambda s, **kw: f"write({s})"
            ocr = NS(available=True, read_region_text=lambda im, max_chars=700: "python3 -u fib.py\n55\n")

            with patch.object(ha, "locate_panel", side_effect=[None, tab]), \
                 patch.object(ha.time, "sleep", lambda _: None):
                res = ha.open_and_run_vscode_terminal(
                    FakeScreen(), act, NS(available=False), ocr, CODE_WIN, CODE_WIN["bounds"],
                    {"action": "run", "use_active_file": True}, lambda: True,
                    resolve_cwd_fn=lambda _: Path(td),
                    build_cmd_fn=hd.build_run_command,
                    err_pat=hd._FATAL_SCREEN_ERR_PAT,
                )
            self.assertTrue(res["ok"], res)
            self.assertIn("python3", res["command"])
            self.assertIn("fib.py", res["command"])
            self.assertIn("55", res["terminal_output"])
            keys = [c.args[0] for c in act.press_keys.call_args_list]
            self.assertEqual(keys[0], "ctrl+grave")
            self.assertEqual(keys[-1], "Return")
            click_ys = [c.args[1] for c in act.click_smooth.call_args_list]
            self.assertTrue(any(y > 700 for y in click_ys))

    def test_vscode_terminal_command_palette_fallback_and_missing_file_rejection(self):
        with tempfile.TemporaryDirectory() as td:
            tab = dict(name="Terminal", role="page tab", px=380, py=680, box=g.Bounds(340, 668, 80, 24))
            act = Mock()
            act.press_keys.side_effect = lambda k, **kw: f"key({k})"
            act.click_smooth.return_value = ("click", 1.0)
            act.write_skydive.return_value = "write"
            # Initial + 3 ctrl+grave polls return None -> triggers Command Palette fallback -> succeeds!
            with patch.object(ha, "locate_panel", side_effect=[None, None, None, None, tab]), \
                 patch.object(ha.time, "sleep", lambda _: None):
                res = ha.open_and_run_vscode_terminal(
                    FakeScreen(), act, NS(available=False), NS(available=False), CODE_WIN, CODE_WIN["bounds"],
                    {"action": "run", "filename": "missing.py"}, lambda: True,
                    resolve_cwd_fn=lambda _: Path(td),
                    build_cmd_fn=hd.build_run_command,
                    err_pat=hd._FATAL_SCREEN_ERR_PAT,
                )
            keys = [c.args[0] for c in act.press_keys.call_args_list]
            self.assertIn("ctrl+shift+p", keys)
            # Missing file MUST fail closed!
            self.assertFalse(res["ok"])
            self.assertIn("File not found", res["error"])

    def test_vscode_terminal_catches_visible_error_no_lie(self):
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "fib.py"
            bad.write_text("print(1/0)\n", encoding="utf-8")
            tab = dict(name="Terminal", role="page tab", px=380, py=680, box=g.Bounds(340, 668, 80, 24))
            act = Mock()
            act.press_keys.return_value = "key"
            act.click_smooth.return_value = ("click", 1.0)
            act.write_skydive.return_value = "write"
            ocr = NS(available=True, read_region_text=lambda im, max_chars=700: "Traceback (most recent call last):\nZeroDivisionError: division by zero")
            with patch.object(ha, "locate_panel", return_value=tab), \
                 patch.object(ha.time, "sleep", lambda _: None):
                res = ha.open_and_run_vscode_terminal(
                    FakeScreen(), act, NS(available=False), ocr, CODE_WIN, CODE_WIN["bounds"],
                    {"action": "run", "filename": "fib.py"}, lambda: True,
                    resolve_cwd_fn=lambda _: Path(td),
                    build_cmd_fn=hd.build_run_command,
                    err_pat=hd._FATAL_SCREEN_ERR_PAT,
                )
            self.assertFalse(res["ok"])
            self.assertTrue(res["has_error"])
            self.assertIn("Traceback", res["error"])

    def test_chain_accepts_vscode_terminal_op(self):
        name, args = hd._chain_call({"op": "vscode_terminal", "action": "run", "filename": "fib.py"})
        self.assertEqual(name, "hyperdive_vscode_terminal")
        self.assertEqual(args["filename"], "fib.py")

    # --- 2. Linux KDE Top Bar / Panel Access ---
    def test_topbar_atspi_and_panel_click_allowed(self):
        wifi = FakeNode("push button", "Networks: Connected to HomeWiFi", 1740, 18, "FOCUSABLE", w=32, h=28)
        vol = FakeNode("push button", "Audio Volume: 70%", 1780, 18, "FOCUSABLE", w=32, h=28)
        clock = FakeNode("push button", "Digital Clock 08:55", 1860, 18, "FOCUSABLE", w=84, h=28)
        launcher = FakeNode("push button", "Application Launcher", 24, 18, "FOCUSABLE", w=36, h=28)
        ins = make_desktop_atspi(panel_children=(launcher, wifi, vol, clock))

        act = Mock()
        act.click_smooth.side_effect = lambda x, y, *a, **kw: (f"click@({x},{y})", 2.0)
        ocr = NS(available=False)
        after_img = FRAME.copy()
        after_img.paste("white", (1700, 50, 1850, 180))
        scr = FakeScreen()
        call_n = {"n": 0}
        def cap():
            call_n["n"] += 1
            return (FRAME if call_n["n"] <= 2 else after_img, 0, 0, 1920, 1080)
        scr.capture_native_pil = cap

        with patch.object(hd, "ATSPI", ins), \
             patch.object(hd, "get_real_foreground_window", return_value=BRAVE_WIN), \
             patch.object(hd, "ensure_real_window_focused", return_value=BRAVE_WIN), \
             patch.object(hd, "get_panel_bounds", return_value=g.Bounds(0, 0, 1920, 44)), \
             patch.object(hd.time, "sleep", lambda _: None):
            res = hd.execute_tool_call(scr, act, NS(ocr=ocr, tabs=g.TabIndex()), "hyperdive_click", {"target": "wifi in top bar"})
        self.assertTrue(res["ok"], res)
        self.assertEqual((res["px"], res["py"]), (1740, 18))
        act.click_smooth.assert_called_once()

    def test_topbar_local_plan_and_see_region(self):
        self.assertEqual(ha.local_plan("click volume on top bar", BRAVE_WIN), ("hyperdive_click", {"target": "volume", "scope": "panel"}))
        self.assertEqual(ha.local_plan("check my top bar", BRAVE_WIN), ("hyperdive_see", {"region": "top_bar"}))
        self.assertEqual(ha.local_plan("open application launcher", BRAVE_WIN), ("hyperdive_key", {"keys": "alt+F1", "_shortcut": "alt+F1"}))

        captured_crop = {}
        def fake_read(crop, max_chars=700):
            captured_crop["size"] = crop.size
            return "08:55 WiFi 85%"
        with patch.object(hd, "get_panel_bounds", return_value=g.Bounds(0, 0, 1920, 42)), \
             patch.object(hd, "get_real_foreground_window", return_value=BRAVE_WIN), \
             patch.object(hd, "list_desktop_windows", return_value=[BRAVE_WIN]), \
             patch.object(hd, "get_active_window_cwd", return_value="/tmp"):
            res = hd.inspect_screen_eagle_eye(
                FakeScreen(), Mock(), NS(ocr=NS(available=True, read_region_text=fake_read)), region="top_bar"
            )
        self.assertTrue(res["ok"])
        self.assertEqual(captured_crop["size"], (1920, 42))
        self.assertIn("08:55", res["text_on_screen"])

    def test_in_window_click_still_blocks_unsafe_partial_matches(self):
        view = g.Bounds(0, 0, 1440, 900)
        kill = dict(name="Kill Terminal", role="button", px=200, py=200, box=g.Bounds(150, 184, 100, 32))
        self.assertIsNone(g.rank([kill], "Terminal", "click", view, panel=False))

    # --- 3. Multi-Step Detection, Real Vision Budget & Truth Shield ---
    def test_multi_step_detection(self):
        for multi in (
            "open brave, go to github and click issues",
            "open terminal inside vscode and run program there",
            "create fib.py then run it and verify output",
            "click settings and then scroll down",
        ):
            self.assertTrue(ha.is_multi_step_goal(multi), f"Missed multi-step: {multi}")
        for single in (
            "click the Problems tab",
            "open the command palette",
            "show downloads",
            "click power and battery",
            "open run and debug",
        ):
            self.assertFalse(ha.is_multi_step_goal(single), f"False multi-step: {single}")

    def test_vision_timeout_live_default_and_tight_breaker_protection(self):
        self.assertGreaterEqual(hd.VISION_TIMEOUT_S, 3.0)
        router = hr.SmartModelRouter()
        env = {"SANDBASE_API_KEY": "fake"}
        with patch.dict(os.environ, env, clear=True), \
             patch.object(hr, "_codex_logged_in", return_value=False):
            router._call_sandbase = Mock(side_effect=TimeoutError("tight"))
            with self.assertRaises(TimeoutError):
                router.vision_json("find icon", b"img", "MINIMAL", timeout_s=0.5)
            # Tight <1.5s locator timeout must NOT poison healthy fast models in cooldown!
            self.assertIn(("sandbase", "deepseek/deepseek-v4.1-flash-1214"), router.get_cascade("MINIMAL"))

    def test_truth_shield_attaches_on_every_failure(self):
        for bad in (
            {"ok": False, "error": "not found"},
            {"ok": True, "verified": False, "reason": "error visible"},
            {"ok": True, "exit_code": 2, "stderr": "Errno 2"},
            {"ok": True, "has_error": True},
            {"ok": True, "stagnation_blocked": True},
            {"ok": True, "delivery_uncertain": True},
        ):
            out = hv.attach_truth_guard(bad)
            self.assertIn("TRUTH_DIRECTIVE", out, bad)
        clean = hv.attach_truth_guard({"ok": True, "verified": True, "exit_code": 0})
        self.assertNotIn("TRUTH_DIRECTIVE", clean)

    def test_all_tool_declarations_valid(self):
        class FakeFD:
            def __init__(self, name, description="", parameters=None):
                self.name, self.description, self.parameters = name, description, parameters
        decls = hd._skydive_v12_tool_declarations(NS(FunctionDeclaration=FakeFD))
        names = [d.name for d in decls]
        self.assertIn("hyperdive_vscode_terminal", names)
        click_d = next(d for d in decls if d.name == "hyperdive_click")
        self.assertIn("scope", click_d.parameters["properties"])
        oai = hd._to_openai_tools(decls)
        self.assertEqual(len(oai), len(decls))


if __name__ == "__main__":
    unittest.main(verbosity=2)
