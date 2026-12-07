"""Tests for spatial DOM, XSS, frame-budget, and __SIM_STATE__ probe (dom_probe.js)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

NODE_HARNESS = r"""
const fs = require('fs');
const probeSrc = fs.readFileSync(process.argv[1], 'utf8');
const scenario = JSON.parse(process.argv[2]);

function makeEl(spec) {
  const listeners = {};
  return {
    tagName: (spec.tag || 'DIV').toUpperCase(),
    id: spec.id || '',
    className: spec.className || '',
    textContent: spec.text || '',
    value: spec.value || '',
    type: spec.type || 'text',
    disabled: Boolean(spec.disabled),
    clientWidth: spec.clientWidth ?? spec.rect.width,
    scrollWidth: spec.scrollWidth ?? spec.rect.width,
    htmlFor: spec.htmlFor || '',
    _childIds: spec.childIds || null,
    children: [],
    _rect: spec.rect,
    _style: Object.assign(
      { display: 'block', visibility: 'visible', opacity: '1', overflowX: 'visible' },
      spec.style || {}
    ),
    _attrs: spec.attrs || {},
    getBoundingClientRect() { return this._rect; },
    getAttribute(k) { return this._attrs[k] ?? null; },
    contains(other) {
      if (this === other) return true;
      return this.children.some((c) => c.contains(other));
    },
    addEventListener(ev, fn) { (listeners[ev] ||= []).push(fn); },
    dispatchEvent(ev) {
      if (scenario.xssSink && ev && ev.type === 'input' && String(this.value).includes('onerror')) {
        globalThis.window.__xss = 1;
      }
      for (const fn of (listeners[ev.type] || [])) fn(ev);
      return true;
    },
  };
}

const elements = (scenario.elements || []).map(makeEl);
for (const el of elements) {
  if (el._childIds) {
    el.children = el._childIds.map((id) => elements.find((e) => e.id === id)).filter(Boolean);
  }
}

const simState = scenario.simState ? Object.assign({}, scenario.simState) : undefined;
if (simState && scenario.injectNaN) {
  simState.energy = Number.NaN;
}

globalThis.window = {
  __xss: undefined,
  __SIM_STATE__: simState,
  getComputedStyle(el) { return el._style; },
  requestAnimationFrame(cb) { setTimeout(() => cb(performance.now()), 1); },
};
globalThis.document = {
  documentElement: {
    clientWidth: scenario.docClientWidth ?? 1200,
    scrollWidth: scenario.docScrollWidth ?? 1200,
  },
  querySelectorAll(sel) {
    if (sel.includes('onerror') || sel.includes('script')) return [];
    if (sel.includes('input[type=')) {
      return elements.filter((e) => e.tagName === 'INPUT' || e.tagName === 'TEXTAREA');
    }
    return elements;
  },
};
globalThis.Event = function(type) { this.type = type; };

const probeFn = eval('(' + probeSrc + ')');
Promise.resolve(probeFn(scenario.options || {})).then((res) => {
  process.stdout.write(JSON.stringify(res));
}).catch((err) => {
  console.error(err);
  process.exit(2);
});
"""


def _run_probe(scenario: dict[str, Any]) -> dict[str, Any]:
    probe_path = Path(__file__).resolve().parent.parent / "titan_verify" / "dom_probe.js"
    proc = subprocess.run(
        ["node", "-e", NODE_HARNESS, str(probe_path), json.dumps(scenario)],
        capture_output=True,
        text=True,
        check=True,
    )
    return dict(json.loads(proc.stdout))


@pytest.mark.parametrize(
    ("scenario", "expected_ok", "check_key"),
    [
        (
            {
                "elements": [
                    {
                        "id": "lbl_wrap",
                        "tag": "label",
                        "text": "Mass",
                        "childIds": ["inp_inside"],
                        "rect": {"left": 10, "top": 10, "right": 160, "bottom": 38, "width": 150, "height": 28},
                    },
                    {
                        "id": "inp_inside",
                        "tag": "input",
                        "type": "text",
                        "value": "init",
                        "rect": {"left": 70, "top": 12, "right": 155, "bottom": 34, "width": 85, "height": 22},
                    },
                    {
                        "id": "btn_run",
                        "tag": "button",
                        "text": "Run",
                        "rect": {"left": 180, "top": 10, "right": 240, "bottom": 34, "width": 60, "height": 24},
                    },
                ],
                "simState": {"violations": 0, "drift": 0.0, "frameTimesMs": [4.2, 5.1, 6.0, 8.0]},
                "options": {"sampleFrames": 0},
            },
            True,
            None,
        ),
        (
            {
                "elements": [
                    {
                        "id": "a",
                        "tag": "button",
                        "text": "A",
                        "rect": {"left": 10, "top": 10, "right": 100, "bottom": 40, "width": 90, "height": 30},
                    },
                    {
                        "id": "b",
                        "tag": "button",
                        "text": "B",
                        "rect": {"left": 60, "top": 20, "right": 150, "bottom": 50, "width": 90, "height": 30},
                    },
                ],
                "options": {"sampleFrames": 0, "testXss": False},
            },
            False,
            "overlaps",
        ),
        (
            {
                "elements": [
                    {
                        "id": "lbl",
                        "tag": "label",
                        "text": "Very Long Clipped Label",
                        "clientWidth": 50,
                        "scrollWidth": 140,
                        "rect": {"left": 10, "top": 10, "right": 60, "bottom": 30, "width": 50, "height": 20},
                    },
                ],
                "options": {"sampleFrames": 0, "testXss": False},
            },
            False,
            "clippedLabels",
        ),
        (
            {
                "elements": [
                    {
                        "id": "inp",
                        "tag": "input",
                        "type": "text",
                        "value": "ok",
                        "rect": {"left": 10, "top": 10, "right": 110, "bottom": 30, "width": 100, "height": 20},
                    },
                ],
                "xssSink": True,
                "options": {"sampleFrames": 0},
            },
            False,
            "xssSafe",
        ),
        (
            {
                "elements": [],
                "simState": {"violations": 1, "frameTimesMs": [10.0, 22.5]},
                "injectNaN": True,
                "docClientWidth": 390,
                "docScrollWidth": 420,
                "options": {"sampleFrames": 0, "testXss": False},
            },
            False,
            "simState",
        ),
    ],
)
def test_dom_probe_catches_overlap_clipping_xss_frame_and_sim_violations(
    scenario: dict[str, Any],
    expected_ok: bool,
    check_key: str | None,
) -> None:
    """dom_probe.js passes clean UI/sim state and flags overlaps, clipped labels, XSS, slow frames, and sim defects."""
    res = _run_probe(scenario)
    assert res["ok"] is expected_ok
    if check_key == "overlaps":
        assert len(res["overlaps"]) >= 1
    elif check_key == "clippedLabels":
        assert len(res["clippedLabels"]) == 1
    elif check_key == "xssSafe":
        assert res["xssSafe"] is False
    elif check_key == "simState":
        assert res["simState"]["valid"] is False
        assert any("Non-finite" in err for err in res["simState"]["errors"])
        assert res["frameStats"]["withinBudget"] is False
        assert res["horizontalOverflow"] is True
