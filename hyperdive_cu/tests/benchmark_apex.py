"""Local matcher benchmark. Requires the saved engine and an installed checkout of Freefall."""
import argparse
import importlib.util
import json
import math
from pathlib import Path
from statistics import median
import sys
from time import perf_counter_ns
from types import SimpleNamespace as NS
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont

from test_skydive_v16 import APPS, Node, Screen, grounder, tree
import hyperdive_engine as hd
import hyperdive_grounding as g


def summary(values):
    return {"median_ms": round(median(values), 6), "p95_ms": round(sorted(values)[math.ceil(len(values)*.95)-1], 6)}


def timing(fn, count=25):
    times = []
    for _ in range(count):
        start = perf_counter_ns()
        fn()
        times.append((perf_counter_ns() - start)/1e6)
    return summary(times)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--freefall", type=Path, default=Path.home() / "freefall")
    args = parser.parse_args()
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(args.freefall / "src"))
    from freefall.live.resolve import match_ax
    spec = importlib.util.spec_from_file_location("hd_baseline", args.baseline)
    old = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = old
    spec.loader.exec_module(old)
    bounds = g.Bounds(0, 0, 1920, 1080)
    records = {}
    def trial(name, fn, expected, group):
        rec = records.setdefault(name, {"correct": 0, "abstain": 0, "times": [], "by_query": {}})
        start = perf_counter_ns()
        point = fn()
        rec["times"].append((perf_counter_ns() - start) / 1e6)
        ok = point is not None and expected.contains(*point)
        rec["correct"] += ok
        rec["abstain"] += point is None
        rec["by_query"][group] = rec["by_query"].get(group, 0) + int(ok)

    for app in APPS:
        for x, y in ((960, 972), (650, 940), (925, 525), (1230, 778), (1010, 895)):
            for role, ax_role in (("entry", "AXTextField"), ("text", "AXTextArea")):
                controls = [("link", "AXLink", app, 90, 40), ("push button", "AXButton", "New chat", 100, 150),
                            ("entry", "AXSearchField", "Search", 800, 45),
                            (role, ax_role, f"Ask {app}", x, y), ("push button", "AXButton", "Send", 1700, y)]
                nodes = [Node(r, name, px, py, *([] if r in g.BUTTONS else ["EDITABLE", "FOCUSABLE"]))
                         for r, ax, name, px, py in controls]
                current = tree(*nodes)
                previous = old._LinuxATSPIInspector.__new__(old._LinuxATSPIInspector)
                previous._atspi = current._atspi
                table = [dict(role=ax, title=name, x=px-40, y=py-10, w=80, h=20)
                         for r, ax, name, px, py in controls]
                expected = g.Bounds(x-40, y-10, 80, 20)
                indexed = list(current.controls())
                for group, desc in (("brand", app), ("field", f"{app} input"), ("exact", f"Ask {app}"),
                                    ("role", "text box"), ("generic", "message composer")):
                    def inspector(api, tokens, **kwargs):
                        c = api.find_control(tokens, **kwargs)
                        return (c["px"], c["py"]) if c else None
                    def freefall():
                        result = match_ax(desc, table)
                        if result:
                            c = result[0]
                            return c["x"] + c["w"]//2, c["y"] + c["h"]//2
                    trial("v15_tree", lambda: inspector(previous, old._extract_ocr_tokens("", desc)), expected, group)
                    trial("v16_tree", lambda: inspector(current, desc.split(), mode="type", bounds=bounds), expected, group)
                    def apex_table():
                        c = g.rank(indexed, desc, "type", bounds)
                        return (c["px"], c["py"]) if c else None
                    trial("v16_table", apex_table, expected, group)
                    trial("freefall_table", freefall, expected, group)
                    trial("fixed_click", lambda: bounds.pixel(500, 900), expected, group)
    for rec in records.values():
        times = rec.pop("times")
        rec.update(cases=len(times), **summary(times))
    image = Image.new("RGB", (1920, 1080), "#16161c")
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 26)
    draw = ImageDraw.Draw(image)
    draw.text((35, 60), "Gemini", font=font, fill="white")
    draw.text((810, 941), "Ask Gemini", font=font, fill="white")
    screen = Screen(image)
    a11y = tree(Node("link", "Gemini", 90, 45), Node("entry", "Ask Gemini", 910, 957, "EDITABLE"))
    def no_model(*a, **kw):
        raise AssertionError("model tier unexpectedly reached")
    with patch.object(hd, "_fast_xy_vision_locate", no_model), patch.object(hd, "ATSPI", a11y):
        def cold():
            hd._GROUND_CACHE.clear()
            result = hd._ground_click_v14(screen, grounder(), "Gemini", mode="type")
            assert result["tier"].startswith("atspi") and result["py"] == 957
        records["synthetic_cold_1080p"] = timing(cold)
        def warm():
            assert hd._ground_click_v14(screen, grounder(), "Gemini", mode="type")["tier"] == "cache"
        records["synthetic_warm_1080p"] = timing(warm)
        with patch.object(hd, "ATSPI", NS(available=False)):
            ocr = hd.PrecisionGrounder()
            def real_ocr():
                hd._GROUND_CACHE.clear()
                result = hd._ground_click_v14(screen, ocr, "Gemini", mode="type")
                assert result["tier"] == "ocr" and result["py"] > 900
            records["tesseract_first_crop_ms"] = timing(real_ocr, 1)["median_ms"]
            records["tesseract_crop_1080p"] = timing(real_ocr, 25)
            draw.text((100, 720), "[Errno 2] No such file or directory", font=font, fill="white")
            def gate():
                r = hd.verify_goal_on_screen(screen, None, "run code", ocr_engine=ocr.ocr)
                assert "Visible error" in r["reason"]
            with patch.object(hd._hd_router.ROUTER, "vision_json", no_model):
                records["tesseract_error_1080p"] = timing(gate, 25)
    print(json.dumps(records, indent=2))


if __name__ == "__main__":
    main()
