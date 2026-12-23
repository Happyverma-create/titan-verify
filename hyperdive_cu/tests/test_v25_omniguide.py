"""HyperDive V25 OmniGuide 30Hz — Universal Zero-Hardcoding Intelligence,
Interactive Cloud HUD, Screen Markers, Full-Duplex Barge-In, & Concurrent Background Tasks."""
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import hyperdive_actions as ha
import hyperdive_cortex as hc
import hyperdive_engine as hd
import hyperdive_grounding as g
import hyperdive_hud_bus as hb
import hyperdive_watcher as hw


class TestV25OmniGuide(unittest.TestCase):
    def setUp(self):
        hd._GROUND_CACHE.clear()
        hd.CLICK_GUARD = g.ClickStagnationGuard()
        hd.LIVE_WATCHER.clear()
        hb.HUD_BUS.clear_markers()
        hb.HUD_BUS.update_hud({"action": "clear", "theme": "obsidian", "width": 440, "height": 0, "interactive": False, "position": "dock"})

    # --- 1. Zero-Hardcoding Architecture Audit ---
    def test_zero_hardcoding_in_v25_intelligence_layer(self):
        cortex_src = (ROOT / "hyperdive_cortex.py").read_text(encoding="utf-8").casefold()
        hud_src = (ROOT / "hyperdive_hud_bus.py").read_text(encoding="utf-8").casefold()
        forbidden = ("amazon.in", "amazon.com", "flipkart", "brownie", "youtube", "github.com", "netflix", "twitch")
        for token in forbidden:
            self.assertNotIn(token, cortex_src, f"Hardcoded token {token!r} found in hyperdive_cortex.py!")
            self.assertNotIn(token, hud_src, f"Hardcoded token {token!r} found in hyperdive_hud_bus.py!")

    # --- 2. 30Hz (33.3ms) Live Stream Cadence ---
    def test_30hz_watcher_default_interval(self):
        w = hw.LiveScreenWatcher()
        self.assertAlmostEqual(w.interval_s, 1.0 / 30.0, places=3)

    # --- 3. Universal MotionAwareStability (No App-Name Hardcoding!) ---
    def test_motion_aware_stability_distinguishes_hover_and_media_from_replacement(self):
        # Build a realistic button inside a 640x360 viewport
        base = Image.new("RGB", (640, 360), "#141820")
        d = ImageDraw.Draw(base)
        d.rectangle((280, 160, 360, 196), fill="#263244", outline="#e2e8f0", width=2)
        d.line((296, 178, 344, 178), fill="#ffffff", width=3)

        # (a) Static frame -> safe
        r_static = hc.MotionAwareStability.evaluate(base, base.copy(), 320, 178)
        self.assertFalse(r_static["abort"], r_static)

        # (b) In-place hover highlight (brighter fill, same edges) -> safe!
        hover = base.copy()
        dh = ImageDraw.Draw(hover)
        dh.rectangle((282, 162, 358, 194), fill="#3b4d68")
        dh.line((296, 178, 344, 178), fill="#ffffff", width=3)
        r_hover = hc.MotionAwareStability.evaluate(base, hover, 320, 178)
        self.assertFalse(r_hover["abort"], r_hover)

        # (c) Target completely replaced/disappeared on static page -> MUST abort!
        replaced = Image.new("RGB", (640, 360), "#141820")
        dr = ImageDraw.Draw(replaced)
        dr.rectangle((280, 160, 360, 196), fill="#facc15")
        r_rep = hc.MotionAwareStability.evaluate(base, replaced, 320, 178)
        self.assertTrue(r_rep["abort"], r_rep)

    # --- 4. Interactive Cloud HUD & Screen Markers (All Dynamic Controls) ---
    def test_hud_and_marker_tools_end_to_end(self):
        hud_events = []
        mark_events = []
        hb.HUD_BUS.register_hud_listener(hud_events.append)
        hb.HUD_BUS.register_marker_listener(mark_events.append)

        scr = NS(capture_native_pil=lambda: (Image.new("RGB", (1920, 1080), "#10141e"), 0, 0, 1920, 1080))
        gr = NS(ocr=NS(available=False), tabs=g.TabIndex())
        act = Mock()

        # Typewriter guide + arbitrary custom hex/RGB colors + resize + move + interactive
        r1 = hd.execute_tool_call(scr, act, gr, "hyperdive_hud", {
            "action": "type",
            "title": "Live Guide",
            "text": "Follow these steps",
            "bg_color": "rgb(12, 24, 36)",
            "border_color": "#ff00aa",
            "width": 540,
            "height": 220,
            "position": "top_right",
            "interactive": True,
        })
        self.assertTrue(r1["ok"], r1)
        self.assertEqual(r1["bg_color"], "#0c1824")
        self.assertEqual(r1["border_color"], "#ff00aa")
        self.assertEqual(r1["width"], 540)
        self.assertTrue(r1["interactive"])

        # Dynamic checklist + check off steps
        r2 = hd.execute_tool_call(scr, act, gr, "hyperdive_hud", {
            "action": "checklist",
            "title": "Dynamic Plan",
            "steps": ["Gather inputs", "Execute step A", "Verify final result"],
        })
        self.assertTrue(r2["ok"] and r2["steps_count"] == 3)
        r3 = hd.execute_tool_call(scr, act, gr, "hyperdive_hud", {"action": "check_step", "step_index": 1, "done": True})
        self.assertEqual(r3["steps_done"], 1)

        # Screen markers (normalized coords -> native pixels + clear)
        m1 = hd.execute_tool_call(scr, act, gr, "hyperdive_mark", {
            "action": "add", "shape": "arrow", "x": 500, "y": 500, "label": "Click here", "color": "#22d3ee", "number": 1,
        })
        self.assertTrue(m1["ok"], m1)
        self.assertEqual((m1["px"], m1["py"]), (960, 540))
        self.assertEqual(m1["active_markers"], 1)

        mlist = hd.execute_tool_call(scr, act, gr, "hyperdive_mark", {"action": "list"})
        self.assertEqual(mlist["count"], 1)

        mclr = hd.execute_tool_call(scr, act, gr, "hyperdive_mark", {"action": "clear"})
        self.assertTrue(mclr["ok"] and mclr["active_markers"] == 0)
        self.assertTrue(len(hud_events) >= 3 and len(mark_events) >= 2)

    # --- 5. Full-Duplex Self-Calibrating AdaptiveAudioGate ---
    def test_adaptive_audio_gate_full_duplex_barge_in_and_noise_calibration(self):
        gate = hc.AdaptiveAudioGate(initial_noise_floor=60.0)
        t = 100.0
        # Calibrate quiet room frames
        for i in range(10):
            r = gate.evaluate(45.0, t + i * 0.05, ai_speaking=False, spk_rms=0.0)
            self.assertTrue(r["allow_audio"] and not r["barge_in"])
        # Normal human voice while AI is speaking -> instant 1-frame barge-in!
        rb = gate.evaluate(380.0, t + 1.0, ai_speaking=True, spk_rms=500.0)
        self.assertTrue(rb["barge_in"] and rb["allow_audio"])
        # Follow-up quieter syllable within voice_hold_until -> stays open!
        rh = gate.evaluate(160.0, t + 1.25, ai_speaking=True, spk_rms=450.0)
        self.assertTrue(rh["allow_audio"])
        # Pure AI echo without user speech after hold expires -> shielded!
        recho = gate.evaluate(110.0, t + 3.0, ai_speaking=True, spk_rms=600.0)
        self.assertFalse(recho["allow_audio"])
        self.assertTrue(recho["shield_active"])

    # --- 6. Concurrent BackgroundTaskManager (Work While User Speaks + Steer + Cancel) ---
    def test_background_task_manager_lifecycle_and_steering(self):
        mgr = hc.BackgroundTaskManager()
        mt = mgr.create("hyperdive_autopilot", "Complex multi-app workflow")
        self.assertEqual(mgr.status(mt.task_id)["status"], "running")

        st = mgr.steer("Also include dark chocolate", mt.task_id)
        self.assertTrue(st["ok"])
        notes = mgr.drain_steering(mt.task_id)
        self.assertEqual(notes, ["Also include dark chocolate"])
        self.assertEqual(mgr.drain_steering(mt.task_id), [])

        mgr.update_progress(mt.task_id, "Step 3/18 · 1/5 done")
        self.assertIn("Step 3/18", mgr.status(mt.task_id)["progress"])

        done = mgr.finish(mt.task_id, {"ok": True, "summary": "All items complete"})
        self.assertEqual(done.status, "completed")
        self.assertEqual(mgr.list_all()["active"], 0)

        mt2 = mgr.create("hyperdive_autopilot", "Cancellable workflow")
        c = mgr.cancel(mt2.task_id)
        self.assertTrue(c["ok"] and mt2.cancel_evt.is_set())

    # --- 7. Dynamic Turn Budget, Working Memory, StrategyLadder, & Generic Multi-Step Detection ---
    def test_dynamic_budget_memory_ladder_and_generic_multi_step(self):
        self.assertGreaterEqual(hc.compute_turn_budget(16, checklist_total=8, checklist_done=1), 34)
        self.assertLessEqual(hc.compute_turn_budget(16, checklist_total=30, checklist_done=0, max_cap=64), 64)

        mem = hc.TaskWorkingMemory("Arbitrary workflow")
        mem.record_step(turn=1, tool="hyperdive_click", ok=True, window="App A", state_hash="h1", progressed=True)
        mem.record_step(turn=2, tool="hyperdive_click", ok=False, window="App A", state_hash="h1", error="offscreen target")
        snap = mem.compact_snapshot([{"text": "sub1", "done": True}, {"text": "sub2", "done": False}])
        self.assertEqual(snap["checklist_progress"], "1/2")
        self.assertEqual(snap["pending_subgoals"], ["sub2"])

        self.assertEqual(hc.StrategyLadder.recommend(1, last_error="Element offscreen")["rung"], "scroll_and_rescan")
        self.assertEqual(hc.StrategyLadder.recommend(1, last_error="Ambiguous label")["rung"], "anchor_zoom")

        # Generic multi-step across arbitrary domains!
        for prompt in (
            "Search for a brownie recipe and add the required ingredients to my shopping cart",
            "Find the Q4 metrics in Notion and paste them into Slack",
            "Open Blender, render the scene and upload the image",
            "Look up flight prices and save the cheapest option in a spreadsheet",
        ):
            self.assertTrue(ha.is_multi_step_goal(prompt), prompt)

    # --- 8. Unkillable Listen Box (Qt.WindowType.Tool Omitted From BottomSpeechCloud) ---
    def test_bottom_speech_cloud_omits_kde_hiding_tool_flag(self):
        gui_src = (ROOT / "hyperdive_gui.py").read_text(encoding="utf-8")
        idx = gui_src.index("def _apply_window_flags(")
        snippet = gui_src[idx:idx + 420]
        self.assertNotIn("Qt.WindowType.Tool", snippet)
        self.assertIn("WindowStaysOnTopHint", snippet)


if __name__ == "__main__":
    unittest.main(verbosity=2)
