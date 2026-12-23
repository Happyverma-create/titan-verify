"""HyperDive V27 NeuroCache 10x — Persistent Self-Learning Memory, Sub-200ms Clicks,
Same-Tab Navigation, Zero Unknown-Click-Type, Popup State Verification, & Truncated JSON Recovery."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import hyperdive_engine as hd
import hyperdive_grounding as g
import hyperdive_memory as hm
import hyperdive_router as hr


class TestV27NeuroCache10x(unittest.TestCase):
    def setUp(self):
        hd._GROUND_CACHE.clear()
        hd.CLICK_GUARD = g.ClickStagnationGuard()
        hd.LIVE_WATCHER.clear()

    # --- 1. Persistent Self-Learning NeuroCache (Learns, Saves to Disk, Recalls in <1ms, Self-Heals!) ---
    def test_neurocache_learns_persists_recalls_and_self_heals(self):
        with tempfile.TemporaryDirectory() as td:
            mpath = Path(td) / "neurocache.json"
            mem1 = hm.NeuroCacheMemory(path=mpath)
            b = g.Bounds(0, 0, 1920, 1080)
            img = Image.new("RGB", (1920, 1080), "#101622")
            ImageDraw.Draw(img).rectangle((1580, 610, 1660, 650), fill="#ef4444")
            phex = g.patch_hash(img, b, 1620, 630).hex()

            mem1.learn_element("Venom Tech - YouTube - Brave", "Subscribed", "click", b, 1620, 630, patch_hex=phex, tier="vision")
            mem1.learn_workflow("Venom Tech - YouTube - Brave", "unsubscribe", "Click Subscribed -> dropdown Unsubscribe -> popup Unsubscribe")
            self.assertTrue(mem1.save(force=True))
            self.assertTrue(mpath.is_file())

            # Reload from disk in a brand-new instance (simulates restart across days!)
            mem2 = hm.NeuroCacheMemory(path=mpath)
            hit = mem2.recall_element("Another Channel - YouTube - Brave", "Subscribed button", "click", b)
            self.assertIsNotNone(hit)
            self.assertEqual((hit["px"], hit["py"]), (1620, 630))
            self.assertEqual(hit["patch_hex"], phex)

            wfs = mem2.recall_workflows("Another Channel - YouTube - Brave", "unsubscribe channel")
            self.assertTrue(wfs and "popup Unsubscribe" in wfs[0]["lesson"])

            # Instant 0ms ground hit via NeuroCache patch match (NEVER calls full OCR or Vision!)
            scr = NS(capture_native_pil=lambda: (img, 0, 0, 1920, 1080))
            ocr_forbid = NS(available=True, words=Mock(side_effect=AssertionError("Must NOT run full OCR!")), last_error="")
            with patch.object(hd, "NEURO_MEMORY", mem2), \
                 patch.object(hd, "ATSPI", NS(available=False)), \
                 patch.object(hd, "_fast_xy_vision_locate", side_effect=AssertionError("Must NOT call Vision!")):
                loc = hd._ground_click_v14(scr, NS(ocr=ocr_forbid, tabs=g.TabIndex()), "Subscribed", mode="click", title="Channel - YouTube - Brave")
            self.assertTrue(loc["ok"], loc)
            self.assertEqual(loc["tier"], "memory:patch")
            self.assertLess(loc["grounding_ms"], 30.0)

            # Self-healing eviction after 2 misses
            mem2.record_element_miss("Channel - YouTube - Brave", "Subscribed", "click", b)
            mem2.record_element_miss("Channel - YouTube - Brave", "Subscribed", "click", b)
            self.assertIsNone(mem2.recall_element("Channel - YouTube - Brave", "Subscribed", "click", b))

    # --- 2. Same-Tab Navigation (ZERO Tab Spam When Browser Already Focused!) ---
    def test_hyperdive_open_navigates_same_tab_when_browser_focused(self):
        brave_win = dict(title="YouTube - Brave", wm_class="brave-browser", dec_id="10", pid=100)
        act = Mock()
        act.press_keys.side_effect = lambda k, **kw: f"key({k})"
        act.write_skydive.side_effect = lambda s, *a: f"write({s})"
        scr = NS(capture_jpeg=lambda **kw: NS(jpeg_bytes=b"jpg"))
        with patch.object(hd, "_window", return_value=brave_win), \
             patch.object(hd, "clipboard_op", return_value={"ok": False}), \
             patch.object(hd.actions.time, "sleep", lambda _: None), \
             patch.object(hd, "_wait_window", return_value=True):
            res = hd.execute_tool_call(scr, act, NS(), "hyperdive_open", {"target": "https://www.amazon.in/s?k=butter"})
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["tier"], "browser:same_tab")
        self.assertTrue(res["same_tab"])
        self.assertEqual([c.args[0] for c in act.press_keys.call_args_list], ["ctrl+l", "Return"])

    # --- 3. Zero "Unknown click type" Failures for Natural Verbs ---
    def test_click_accepts_natural_verbs_without_unknown_click_type(self):
        img = Image.new("RGB", (800, 600), "#10141e")
        img2 = img.copy()
        ImageDraw.Draw(img2).rectangle((100, 100, 300, 200), fill="#ffffff")
        frames = [img, img, img2, img2]
        idx = {"i": 0}
        def cap():
            im = frames[min(idx["i"], len(frames) - 1)]
            idx["i"] += 1
            return (im, 0, 0, 800, 600)
        scr = NS(capture_native_pil=cap)
        act = Mock()
        act.click_smooth.return_value = ("click@(400,300)[20ms]", 20.0)
        win = dict(title="Venom Tech - YouTube - Brave", wm_class="brave-browser", dec_id="1", pid=1)
        for verb in ("unsubscribe", "select", "left_button", "confirm", "right_button", "double_tap"):
            idx["i"] = 0
            hd.CLICK_GUARD = g.ClickStagnationGuard()
            with patch.object(hd, "_window", return_value=win), \
                 patch.object(hd, "ensure_real_window_focused", return_value=win), \
                 patch.object(hd, "ATSPI", NS(available=False)), \
                 patch.object(hd.time, "sleep", lambda _: None):
                r = hd._click(scr, act, NS(ocr=NS(available=False), tabs=g.TabIndex()), {"target": "Unsubscribe", "x": 500, "y": 500, "click_type": verb}, None, None)
            self.assertTrue(r["ok"], (verb, r))

    # --- 4. Post-Click Popup / Confirmation Detection (NEVER Lies Before Confirming!) ---
    def test_click_detects_confirmation_popup_and_attaches_follow_up_directive(self):
        before = Image.new("RGB", (800, 600), "#10141e")
        after = before.copy()
        # Draw a newly appeared confirmation modal in the center of the screen
        ImageDraw.Draw(after).rectangle((220, 180, 580, 420), fill="#1f2937")
        frames = [before, before, after, after]
        idx = {"i": 0}
        def cap():
            im = frames[min(idx["i"], len(frames) - 1)]
            idx["i"] += 1
            return (im, 0, 0, 800, 600)
        scr = NS(capture_native_pil=cap)
        act = Mock()
        act.click_smooth.return_value = ("click@(600,300)[18ms]", 18.0)
        win = dict(title="Venom Tech - YouTube - Brave", wm_class="brave-browser", dec_id="1", pid=1)
        def fake_read(im, limit=200):
            return "Cancel Unsubscribe from Venom Tech?" if im.size[0] >= 400 else "Subscribed"
        ocr = NS(available=True, words=lambda im: [("Subscribed", max(0, im.width // 2 - 40), max(0, im.height // 2 - 14), min(im.width, im.width // 2 + 40), min(im.height, im.height // 2 + 14))], read_region_text=fake_read, last_error="")
        with tempfile.TemporaryDirectory() as td:
            mem = hm.NeuroCacheMemory(path=Path(td) / "m.json")
            with patch.object(hd, "NEURO_MEMORY", mem), \
                 patch.object(hd, "_window", return_value=win), \
                 patch.object(hd, "ensure_real_window_focused", return_value=win), \
                 patch.object(hd, "ATSPI", NS(available=False)), \
                 patch.object(hd.time, "sleep", lambda _: None):
                r = hd._click(scr, act, NS(ocr=ocr, tabs=g.TabIndex()), {"target": "Subscribed", "x": 750, "y": 500}, None, None)
            self.assertTrue(r["ok"], r)
            self.assertTrue(r.get("popup_or_menu_opened"), r)
            self.assertIn("FOLLOW_UP_REQUIRED", r)
            # Also auto-learned the popup workflow in NeuroCache!
            self.assertTrue(len(mem.recall_workflows(win["title"], "subscribed")) >= 1)

    # --- 5. Truncated Coordinate JSON Recovery (Fixes gemini-helium Non-JSON Truncation!) ---
    def test_extract_json_obj_recovers_truncated_coordinate_json(self):
        self.assertEqual(hr._extract_json_obj('{"found":true,"x":453,"y":108'), {"found": True, "x": 453.0, "y": 108.0})
        self.assertEqual(hr._extract_json_obj('{"found":false'), {"found": False})
        # Still preserves exact V16 nested-object behavior!
        nested = {"done": False, "tool_calls": [{"name": "hyperdive_write", "args": {"text": "{hello}"}}]}
        self.assertEqual(hr._extract_json_obj("noise " + json.dumps(nested) + " tail"), nested)


if __name__ == "__main__":
    unittest.main(verbosity=2)
