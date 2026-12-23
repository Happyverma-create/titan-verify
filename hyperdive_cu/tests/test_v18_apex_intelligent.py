"""HyperDive V18 Apex Intelligent offline regression suite (unittest + pytest compatible)."""
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hyperdive_engine as hd
import hyperdive_grounding as g
import hyperdive_router as hr
import hyperdive_voice as hv

VIEW = g.Bounds(0, 0, 1920, 1080)


def ctl(name, role="button", x=500, y=500):
    return dict(name=name, role=role, px=x, py=y, box=g.Bounds(x - 45, y - 16, 90, 32))


class TestV18ApexIntelligent(unittest.TestCase):
    def setUp(self):
        hd._GROUND_CACHE.clear()
        hd.CLICK_GUARD = g.ClickStagnationGuard()

    # --- 1. Zero-Cascade-Death Router & Per-Model Budgets ---
    def test_router_rescue_never_returns_empty_death(self):
        r = hr.SmartModelRouter()
        env = {"SANDBASE_API_KEY": "fake"}
        with patch.dict(os.environ, env, clear=True), \
             patch.object(hr, "_codex_logged_in", return_value=False):
            # Trip every configured model so get_cascade() is empty
            r._trip_breaker("sandbase", "deepseek/deepseek-v4.1-flash-1214", "HTTP 503")
            self.assertEqual(r.get_cascade("MINIMAL"), [])
            # Non-strict vision_json MUST still invoke rescue candidate instead of dying with None!
            r._call_sandbase = Mock(return_value={"choices": [{"message": {"content": '{"found": true, "x": 500, "y": 500}'}}]})
            obj, model, _ = r.vision_json("find button", b"jpg", "MINIMAL", timeout_s=4.0)
            self.assertEqual(obj, {"found": True, "x": 500, "y": 500})
            self.assertIn("sandbase", model)

    def test_router_timeout_on_first_model_fails_over_to_second_model(self):
        r = hr.SmartModelRouter()
        env = {"GEMINI_API_KEY": "fake", "SANDBASE_API_KEY": "fake"}
        with patch.dict(os.environ, env, clear=True), \
             patch.object(hr, "_codex_logged_in", return_value=False):
            # First 2 Gemini models time out; SandBase succeeds!
            r._call_gemini_safe = Mock(side_effect=TimeoutError("slow gemini"))
            r._call_sandbase = Mock(return_value={"choices": [{"message": {"content": '{"found": true, "x": 420, "y": 310}'}}]})
            # Need mock google.genai.types when gemini is tried without SDK
            fake_types = NS(
                Part=NS(from_text=lambda text: text, from_bytes=lambda data, mime_type: data),
                Content=lambda role, parts: (role, parts),
            )
            fake_google = NS(genai=NS(types=fake_types))
            with patch.dict(sys.modules, {"google": fake_google, "google.genai": fake_google.genai}):
                obj, model, _ = r.vision_json("find icon", b"jpg", "MINIMAL", timeout_s=4.0)
            self.assertEqual(obj, {"found": True, "x": 420, "y": 310})
            self.assertIn("sandbase", model)

    def test_vision_timeout_headroom(self):
        self.assertGreaterEqual(hd.VISION_TIMEOUT_S, 8.0)

    # --- 2. Smart Safe Click Matching + Vision-OCR Post-Snap ---
    def test_smart_descriptive_click_matches_safely(self):
        sign_in = ctl("Sign in", "push button", 900, 400)
        run_py = ctl("Run Python File in Terminal", "push button", 1200, 80)
        self.assertEqual(g.rank([sign_in], "blue Sign in button", "click", VIEW), sign_in)
        self.assertEqual(g.rank([run_py], "Run Python File", "click", VIEW), run_py)

    def test_unsafe_partial_clicks_remain_strictly_blocked(self):
        for goal, other in [
            ("Terminal", "Kill Terminal"),
            ("Problems", "No Problems"),
            ("Terminal", "New Terminal"),
            ("Save As", "Save"),
            ("Delete", "Delete all"),
            ("Run", "Run and Debug"),
            ("Save", "Don't save"),
            ("Send", "Send Later"),
            ("New chat", "Chat settings"),
        ]:
            self.assertIsNone(g.rank([ctl(other)], goal, "click", VIEW), f"Should reject {goal!r} -> {other!r}")

    def test_vision_pass1_snaps_to_local_ocr_center(self):
        img = Image.new("RGB", (1920, 1080), "#202020")
        scr = NS(capture_native_pil=lambda: (img, 0, 0, 1920, 1080))
        # Vision Pass-1 returns approximate (900, 400), local OCR crop finds exact "Preferences" at offset (140, 52) inside 260x96 crop!
        ocr_calls = {"n": 0}
        def fake_words(crop):
            ocr_calls["n"] += 1
            if crop.size == (260, 96):
                return [("preferences", 120, 40, 180, 60)]
            return []
        grounder = NS(ocr=NS(available=True, words=fake_words, last_error=""), tabs=g.TabIndex())
        with patch.object(hd, "ATSPI", NS(available=False)), \
             patch.object(hd, "_fast_xy_vision_locate", return_value=(900, 400, "gemini:flash-lite", 350.0)):
            loc = hd._ground_click_v14(scr, grounder, "Preferences", mode="click")
        self.assertTrue(loc["ok"])
        self.assertIn("vision+ocr:", loc["tier"])
        # Crop left = 900 - 130 = 770, top = 400 - 48 = 352; word center = (770+150, 352+50) = (920, 402)
        self.assertEqual((loc["px"], loc["py"]), (920, 402))

    def test_pointer_micro_jitter_tolerated_but_user_grab_cancels(self):
        act = hd.LinuxFastActuator.__new__(hd.LinuxFastActuator)
        act.ptr = Mock(native_ok=True)
        # 2px micro-jitter -> snaps and clicks cleanly
        act.ptr.get_pos.return_value = (502, 499)
        log, _ = act.click_smooth(500, 500, "click")
        self.assertIn("click@(500,500)", log)
        act.ptr.move_instant.assert_called_once_with(500, 500)
        act.ptr.click_button.assert_called_once()

        # 40px intentional user grab -> still aborts!
        act.ptr.reset_mock()
        act.ptr.get_pos.return_value = (540, 500)
        with self.assertRaises(RuntimeError):
            act.click_smooth(500, 500, "click")
        act.ptr.click_button.assert_not_called()

    def test_visible_controls_summary_excludes_passwords(self):
        fake_controls = [
            {"name": "Problems", "role": "page tab"},
            {"name": "Ask Gemini", "role": "entry"},
            {"name": "Secret", "role": "password text"},
            {"name": "Problems", "role": "page tab"},  # duplicate
        ]
        with patch.object(hd, "ATSPI", NS(available=True, controls=lambda **kw: fake_controls)):
            out = hd._visible_controls_summary()
        self.assertEqual(out, ["[page tab] Problems", "[entry] Ask Gemini"])

    # --- 3. Eliminate Repeating Sentences & Self-Echo ---
    def test_merge_transcript_prevents_doubling_and_repeated_sentences(self):
        # Cumulative delta should replace, not double
        self.assertEqual(hv.merge_transcript("open brave", "open brave and go to github"), "open brave and go to github")
        # Duplicate tail should not repeat
        self.assertEqual(hv.merge_transcript("I opened Brave.", "I opened Brave."), "I opened Brave.")
        # Overlap stitching
        self.assertEqual(hv.merge_transcript("open terminal inside", "inside vs code"), "open terminal inside vs code")
        # Consecutive duplicate sentences collapsed
        self.assertEqual(
            hv.merge_transcript("Done opening VS Code.", "Done opening VS Code. Ready for next command."),
            "Done opening VS Code. Ready for next command.",
        )


    def test_merge_transcript_preserves_subword_tokens_without_spaces(self):
        buf = ""
        for tok in ["open", " ex", "ten", "sions", " in", " Br", "ave"]:
            buf = hv.merge_transcript(buf, tok)
        self.assertEqual(buf, "open extensions in Brave")

        buf2 = ""
        for tok in ["Open", " log", " ser", "ver", "."]:
            buf2 = hv.merge_transcript(buf2, tok)
        self.assertEqual(buf2, "Open log server.")

    def test_is_self_echo_blocks_speaker_feedback_but_allows_new_user_commands(self):
        ai = "I have opened the terminal inside VS Code and ran fib dot py for you."
        self.assertTrue(hv.is_self_echo("opened the terminal inside VS Code and ran", ai, 1.2))
        # Different user command right after AI finishes -> MUST NOT be blocked!
        self.assertFalse(hv.is_self_echo("click WiFi in my top bar", ai, 1.0))
        # Same words much later (>4.2s) -> user genuinely repeating themselves -> allowed!
        self.assertFalse(hv.is_self_echo("opened the terminal inside VS Code", ai, 6.0))

    def test_audio_player_tracks_real_pcm_duration_plus_echo_tail(self):
        p = hv.LinuxAudioPlayer(["true"])
        fake_proc = Mock()
        fake_proc.poll.return_value = None
        fake_proc.stdin = Mock()
        p._proc = fake_proc
        # 48,000 bytes = 1.0 second of 24kHz mono s16le audio
        p.write(b"\x00" * 48000)
        self.assertTrue(p.is_speaking)
        self.assertGreaterEqual(p._speaking_until - time.perf_counter(), 0.85)
        p.flush_barge_in()
        self.assertFalse(p.is_speaking)


if __name__ == "__main__":
    unittest.main(verbosity=2)
