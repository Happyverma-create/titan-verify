"""HyperDive V35 Apex — HyperWrite, HyperClick & DualMode LiveVerify Test Suite."""
from pathlib import Path
import sys
import unittest
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import hyperdive_hyperwrite as hw


class TestV35Apex(unittest.TestCase):
    def test_hyperwrite_fast_skips_blocking_pre_read_and_writes_hindi_atomically(self):
        calls, pasted = [], []
        def fake_clip(action="get", text=""):
            calls.append((action, text))
            return {"ok": True, "via": "xclip", "text": text}
        out, ms = hw.hyperwrite_fast(
            "नमस्ते HyperWrite", clipboard_op=fake_clip,
            press_keys=lambda k, repeat=1: pasted.append(k) or k,
            is_terminal=lambda: False, fast_mode=True, clear_first=False,
        )
        self.assertIn("paste:xclip", out)
        self.assertLess(ms, 50.0)
        self.assertEqual(calls, [("set", "नमस्ते HyperWrite")])
        self.assertEqual(pasted, ["ctrl+v"])

    def test_live_verify_confirms_reached_and_detects_popup_in_both_modes(self):
        img_a = Image.new("RGB", (640, 360), "#10141e")
        img_b = img_a.copy()
        ImageDraw.Draw(img_b).rectangle((260, 140, 380, 200), fill="#38bdf8")
        for mode in ("default", "purecursor"):
            lv_ok = hw.verify_live_outcome(
                "hyperdive_click",
                {"ok": True, "before_label": "Subscribe", "after_label": "Subscribed", "state_changed": True},
                before_img=img_a, after_img=img_b, point=(320, 170), cursor_mode=mode,
            )
            self.assertTrue(lv_ok["reached_required"])
            self.assertEqual(lv_ok["live_mode"], mode)
            lv_pop = hw.verify_live_outcome(
                "hyperdive_click", {"ok": True, "popup_or_menu_opened": True},
                before_img=img_a, after_img=img_b, point=(320, 170), cursor_mode=mode,
            )
            self.assertFalse(lv_pop["reached_required"])
            lv_w = hw.verify_live_outcome(
                "hyperdive_write", {"ok": True, "typed": True, "text_verified": True, "tier": "cdp:dom_write"},
                before_img=img_a, after_img=img_b, point=(320, 170), cursor_mode=mode,
            )
            self.assertTrue(lv_w["reached_required"])

    def test_destructive_guard_blocks_blind_retry(self):
        self.assertTrue(hw.is_destructive_target("Delete repository"))
        self.assertTrue(hw.is_destructive_target("Buy Now"))
        self.assertFalse(hw.is_destructive_target("Subscribe"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
