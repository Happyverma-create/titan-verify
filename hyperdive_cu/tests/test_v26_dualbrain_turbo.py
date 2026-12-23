"""HyperDive V26 DualBrain Turbo 30Hz — Thought-Signature/Reasoning Preservation,
Dual-Brain Upfront Strategist, Real HTTP Web Search/Fetch, & Sub-300ms Ruler-Direct Fast-Path."""
import io
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import hyperdive_cortex as hc
import hyperdive_engine as hd
import hyperdive_grounding as g
import hyperdive_router as hr


class TestV26DualBrainTurbo(unittest.TestCase):
    def setUp(self):
        hd._GROUND_CACHE.clear()
        hd.CLICK_GUARD = g.ClickStagnationGuard()
        hd.LIVE_WATCHER.clear()

    # --- 1. Gemini thought_signature Preservation + Safe Cross-Provider Folding ---
    def test_gemini_preserves_thought_signature_and_folds_unsigned_prior_turns(self):
        brain = hr.SmartModelRouter()
        seen_contents = []

        class _FakePart:
            def __init__(self, **kw):
                for k, v in kw.items():
                    setattr(self, k, v)
            @classmethod
            def from_text(cls, text=""):
                return cls(text=text)
            @classmethod
            def from_bytes(cls, data=b"", mime_type=""):
                return cls(data=data, mime_type=mime_type)

        class _FakeContent:
            def __init__(self, role="", parts=None):
                self.role = role
                self.parts = list(parts or [])

        fake_types = NS(
            Part=_FakePart,
            Content=_FakeContent,
            FunctionCall=lambda **kw: NS(**kw),
            FunctionResponse=lambda **kw: NS(**kw),
        )
        fake_genai = NS(types=fake_types)

        # Turn 1 response from Gemini WITH thought_signature
        resp_part = _FakePart(
            function_call=NS(name="hyperdive_click", args={"target": "Subscribe", "x": 850, "y": 580}),
            thought_signature=b"sig_xyz_123",
        )
        fake_resp = NS(candidates=[NS(content=NS(parts=[resp_part]))])

        def fake_call(model_id, contents, cfg_kw, thinking_level="LOW"):
            seen_contents.append(contents)
            return fake_resp

        with patch.dict(sys.modules, {"google": NS(genai=fake_genai), "google.genai": fake_genai}), \
             patch.object(brain, "get_cascade", return_value=[("gemini", "gemini-3.5-flash-lite")]), \
             patch.object(brain, "_call_gemini_safe", side_effect=fake_call):
            # History with BOTH an unsigned prior turn (from DeepSeek/Codex) AND a signed Gemini turn
            hist = [
                {"role": "system", "text": "sys"},
                {"role": "user", "text": "goal"},
                {"role": "assistant", "text": "", "tool_calls": [{"id": "sb_0", "name": "hyperdive_open", "args": {"target": "https://example.com"}}]},
                {"role": "tool", "tool_call_id": "sb_0", "tool_name": "hyperdive_open", "result": {"ok": True}},
                {"role": "assistant", "text": "", "tool_calls": [{"id": "g_1", "name": "hyperdive_hud", "args": {"action": "show"}, "_thought_sig": b"sig_prev"}]},
                {"role": "tool", "tool_call_id": "g_1", "tool_name": "hyperdive_hud", "result": {"ok": True}},
            ]
            txt, fcs, used, ms = brain.autopilot_step(hist, [], [], thinking_level="LOW")

        self.assertEqual(len(fcs), 1)
        self.assertEqual(fcs[0]["_thought_sig"], b"sig_xyz_123")
        sent = seen_contents[0]
        # Verify unsigned turn was folded into text (no unsigned function_call part!)
        for c in sent:
            for p in c.parts:
                if getattr(p, "function_call", None) is not None:
                    self.assertEqual(getattr(p, "thought_signature", None), b"sig_prev")

    # --- 2. SandBase / DeepSeek reasoning_content Preservation (Zero HTTP 400!) ---
    def test_sandbase_always_passes_reasoning_content_on_assistant_tool_calls(self):
        brain = hr.SmartModelRouter()
        captured_msgs = []

        def fake_sb(model_id, messages, **kw):
            captured_msgs.append(messages)
            return {
                "choices": [{
                    "message": {
                        "content": "",
                        "reasoning_content": "I will click Add to Cart now.",
                        "tool_calls": [{"id": "tc1", "function": {"name": "hyperdive_click", "arguments": '{"target": "Add to Cart", "x": 750, "y": 710}'}}],
                    }
                }]
            }

        with patch.object(brain, "get_cascade", return_value=[("sandbase", "deepseek/deepseek-v4.1-flash-1214")]), \
             patch.object(brain, "_call_sandbase", side_effect=fake_sb):
            hist = [
                {"role": "system", "text": "sys"},
                {"role": "user", "text": "goal"},
                {"role": "assistant", "text": "", "tool_calls": [{"id": "c0", "name": "hyperdive_open", "args": {"target": "https://example.com"}}]},
                {"role": "tool", "tool_call_id": "c0", "tool_name": "hyperdive_open", "result": {"ok": True}},
            ]
            _, fcs, _, _ = brain.autopilot_step(hist, [], [], thinking_level="LOW")

        self.assertEqual(fcs[0]["_reasoning"], "I will click Add to Cart now.")
        asst_msgs = [m for m in captured_msgs[0] if m["role"] == "assistant"]
        self.assertTrue(asst_msgs and bool(asst_msgs[0].get("reasoning_content")))

    # --- 3. Dual-Brain Upfront Strategist (Fast HTTPS, Never Slow Codex CLI!) ---
    def test_plan_strategy_uses_fast_https_and_returns_checklist_and_web_query(self):
        brain = hr.SmartModelRouter()
        fake_plan = {"steps": ["Fetch brownie ingredients", "Add cocoa powder", "Add butter"], "web_queries": ["classic fudge brownies recipe ingredients"], "notes": "Use direct URLs."}
        with patch.dict(hd.os.environ, {"SANDBASE_API_KEY": "k", "GEMINI_API_KEY": ""}, clear=False), \
             patch.object(brain, "_call_codex", side_effect=AssertionError("Must NOT call slow Codex CLI!")), \
             patch.object(brain, "_call_sandbase", return_value={"choices": [{"message": {"content": json.dumps(fake_plan)}}]}):
            plan, used, ms = brain.plan_strategy("Search for a brownie recipe and add ingredients to cart", "Brave")
        self.assertIsNotNone(plan)
        self.assertEqual(len(plan["steps"]), 3)
        self.assertIn("classic fudge brownies", plan["web_queries"][0])

    # --- 4. Real HTTP Web Search & Web Fetch (Reads Recipe/Docs Directly in <1s!) ---
    def test_web_search_and_web_fetch_extract_clean_readable_text(self):
        fake_ddg = (
            '<html><body>'
            '<a class="result__a" href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Frecipes.example.com%2Fbrownies">Classic Fudge Brownies</a>'
            '<a class="result__snippet">Rich chewy brownies with cocoa powder, butter, eggs, flour, and sugar.</a>'
            '</body></html>'
        )
        fake_page = (
            '<html><head><title>Fudge Brownies Recipe</title><style>.x{color:red}</style><script>bad()</script></head>'
            '<body><h1>Ingredients</h1><ul><li>1/2 cup Dutch-process cocoa powder</li><li>1 cup unsalted butter</li><li>4 large eggs</li></ul></body></html>'
        )
        def fake_get(url, **kw):
            return fake_ddg if "duckduckgo.com" in url else fake_page

        with patch.object(hd, "_http_get_text", side_effect=fake_get):
            res = hd.web_search_explicit("classic fudge brownies recipe")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["tier"], "web:search_http")
        self.assertEqual(res["results"][0]["url"], "https://recipes.example.com/brownies")
        self.assertIn("Dutch-process cocoa powder", res["top_page_text"])
        self.assertNotIn("bad()", res["top_page_text"])

    # --- 5. Sub-300ms Ruler-Direct Fast-Path (Zero Redundant Vision Stall!) ---
    def test_ruler_direct_fast_path_skips_vision_on_normal_click_but_keeps_type_and_precise_safe(self):
        scr = NS(capture_native_pil=lambda: (Image.new("RGB", (1920, 1080), "#10141e"), 0, 0, 1920, 1080))
        gr = NS(ocr=NS(available=False), tabs=g.TabIndex())

        # Normal click with explicit ruler (x, y) -> instant ruler_direct without calling Vision API!
        with patch.object(hd, "ATSPI", NS(available=False)), \
             patch.object(hd, "_fast_xy_vision_locate", side_effect=AssertionError("Should hit instant ruler_direct!")):
            loc = hd._ground_click_v14(scr, gr, "Add to Cart", x_norm=750, y_norm=710, mode="click", title="Product - Brave")
        self.assertTrue(loc["ok"], loc)
        self.assertEqual(loc["tier"], "ruler_direct")
        self.assertLess(loc["grounding_ms"], 150.0)

        # mode="type" MUST NEVER bypass vision to blind ruler coordinates!
        with patch.object(hd, "ATSPI", NS(available=False)), \
             patch.object(hd, "_fast_xy_vision_locate", return_value=None):
            loc_t = hd._ground_click_v14(scr, gr, "Gemini", x_norm=500, y_norm=500, mode="type", title="Gemini - Brave")
        self.assertFalse(loc_t["ok"])

        # precise=True MUST still invoke zoomed vision (never shortcut)!
        vis_called = {"n": 0}
        def fake_vis(*a, **kw):
            vis_called["n"] += 1
            return (1440, 766, "mock", 10.0)
        with patch.object(hd, "ATSPI", NS(available=False)), \
             patch.object(hd, "_fast_xy_vision_locate", side_effect=fake_vis):
            loc_p = hd._ground_click_v14(scr, gr, "tiny toggle", x_norm=750, y_norm=710, precise=True, mode="click", title="Settings")
        self.assertTrue(loc_p["ok"] and vis_called["n"] >= 1)

    # --- 6. Minimum Multi-Step Autopilot Budget Floor (Fixes max_turns=5 Premature Cutoff!) ---
    def test_autopilot_enforces_minimum_turn_budget_for_multi_step_goals(self):
        seen_max = {}
        def fake_ap(screen, act, grounder, goal, max_turns=16, **kw):
            seen_max["turns"] = max_turns
            return {"ok": True, "summary": "done"}
        scr = NS(capture_jpeg=lambda **kw: NS(jpeg_bytes=b"jpg"))
        with patch.object(hd, "run_autonomous_autopilot", side_effect=fake_ap):
            r = hd.execute_tool_call(scr, Mock(), NS(), "hyperdive_autopilot", {
                "goal": "Search for a brownie recipe and add ingredients to my shopping cart",
                "max_turns": 5,
            })
        self.assertTrue(r["ok"])
        self.assertGreaterEqual(seen_max["turns"], 24)


if __name__ == "__main__":
    unittest.main(verbosity=2)
