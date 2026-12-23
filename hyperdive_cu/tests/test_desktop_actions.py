"""Offline regressions based on real X11 and Chromium accessibility labels."""
from threading import Event
import time
from unittest.mock import Mock

import pytest
import hyperdive_grounding as g
import hyperdive_engine as hd
from test_skydive_v16 import Screen, grounder, offline  # noqa: F401

VIEW = g.Bounds(0, 0, 1440, 900)
CODE = dict(title="Visual Studio Code", wm_class='"com.microsoft.vscode", "com.microsoft.VSCode"', dec_id="7")


def control(name, role="button", x=76, y=884):
    return dict(name=name, role=role, px=x, py=y, box=g.Bounds(x-43, y-16, 86, 32))


def test_problems_tab_beats_no_problems_button():
    tab = control("Problems (Ctrl+Shift+M)", "page tab", 98, 593)
    assert g.rank([control("No Problems"), tab], "Problems", "click", VIEW) == tab


@pytest.mark.parametrize("goal,other", [
    ("Terminal", "Kill Terminal"), ("Problems", "No Problems"), ("Terminal", "New Terminal"),
    ("Save As", "Save"), ("Delete", "Delete all"), ("Run", "Run and Debug"),
    ("Save", "Don't save"), ("Send", "Send Later"), ("New chat", "Chat settings"),
])
def test_unsafe_partial_match_is_never_enough(goal, other):
    assert g.rank([control(other)], goal, "click", VIEW) is None


def test_identical_controls_need_spatial_hint():
    left, right = control("Edit", x=110), control("Edit", x=900)
    assert g.rank([left, right], "Edit", "click", VIEW) is None
    assert g.rank([left, right], "Edit", "click", VIEW, (902, 884)) == right


def test_spot_that_was_blocked_does_not_redirect_to_other_edit():
    assert g.rank([control("Edit"), control("Edit", x=900)], "Edit", "click", VIEW,
                  (76, 884), lambda x, y: x == 76) is None


def test_blocked_accessibility_cannot_stall_actions(monkeypatch):
    inspector = g.LinuxATSPIInspector()
    released = Event()
    calls = []
    def freeze():
        calls.append(1)
        released.wait(2)
    monkeypatch.setattr(inspector, "_active", freeze)
    try:
        start = time.monotonic()
        assert not list(inspector.controls())
        assert not list(inspector.controls())
        assert time.monotonic() - start < .45
        assert len(calls) == 1
    finally:
        released.set()
        assert inspector._busy.acquire(timeout=.5)
        inspector._busy.release()


@pytest.mark.parametrize("coords", [(-1, 500), (1001, 500), (500, 2000), (True, 100), (float("nan"), 0)])
def test_invalid_coordinate_never_snaps_to_edge(coords):
    act = Mock()
    result = hd.execute_tool_call(Screen(), act, grounder(), "hyperdive_click", dict(zip(("x", "y"), coords)))
    assert not result["ok"]
    act.click_smooth.assert_not_called()


@pytest.mark.parametrize("goal,direction,percent", [
    ("resizet erminal pane in vscode", "grow", None),
    ("resize the terminal pane in VS Code", "grow", None),
    ("Can you make my VSCode terminal taller please?", "grow", None),
    ("shrink the integrated terminal in Visual Studio Code", "shrink", None),
    ("make terminal pane smaller", "shrink", None),
    ("set terminal panel height to 40% in VSCode", "grow", 40),
    ("resize the terminal to half the window", "grow", 50),
])
def test_code_requests(goal, direction, percent):
    name, args = hd.actions.local_plan(goal, CODE)
    assert name == "hyperdive_resize_pane"
    assert args["direction"] == direction and args.get("percent") == percent


@pytest.mark.parametrize("goal", [
    "resize terminal font in vscode", "don't resize terminal pane", "resize the Konsole terminal",
    "type resize terminal pane in vscode", "explain how to resize terminal pane in vscode",
    "resize terminal then run tests", "resize the terminal in Firefox", "resize terminal width",
    "make terminal smaller and delete all", "resize terminal by 35%", "resize the terminal to 200px",
    "resize terminal to 100%", "open terminal and type hello",
])
def test_ambiguous_or_wrong_operation(goal):
    assert hd.actions.local_plan(goal, CODE) is None


def test_no_shortcuts_from_title_alone():
    other = dict(title="VS Code", wm_class="firefox")
    assert hd.actions.local_plan("resize terminal pane", other) is None
    assert hd.actions.local_plan("open the command palette", other) is None


def test_only_separate_successful_tab_changes_unlock_prior_tab():
    guard = g.ClickStagnationGuard()
    guard.record(98, 560, True, "Editor", frame_dhash="a")
    assert guard.is_dead_spot(98, 560, "Editor", "a", switching_tab=True)
    guard.record(386, 560, True, "Editor", frame_dhash="b")
    assert guard.is_dead_spot(98, 560, "Editor", "a")
    assert not guard.is_dead_spot(98, 560, "Editor", "a", switching_tab=True)
    guard.record(180, 560, False, "Editor", frame_dhash="c")
    guard.record(386, 560, True, "Editor", frame_dhash="d")
    assert guard.is_dead_spot(180, 560, "Editor", "c", switching_tab=True)


def test_tab_index_rechecks_pixels_and_window():
    image = Screen().img.copy()
    image.putpixel((300, 300), (255, 255, 255))
    scope = "9", "Code", g.Bounds(0, 0, *image.size)
    index = g.TabIndex()
    tab = control("Terminal", "page tab", 300, 300)
    index.update([tab], scope, image)
    assert index.find("Terminal", scope, image) == tab
    assert index.find("Terminal", ("8", *scope[1:]), image) is None
    image.putpixel((300, 300), (0, 0, 0))
    assert index.find("Terminal", scope, image) is None


@pytest.mark.parametrize("target,wanted", [
    ("the Sign in button","Sign in"), ("Close tab","Close tab"), ("Save as","Save as"),
    ("the 'C++' link","C++"), ("Select all","Select all")])
def test_complete_label(target, wanted):
    assert hd._click_label("", target) == wanted


def test_no_ocr_fragment_click():
    candidates = g.ocr_candidates([("Kill", 80, 90, 109, 102), ("Terminal", 113, 90, 173, 102)])
    assert g.rank(candidates, "Terminal", "click", VIEW, ocr=True) is None


def test_stale_vision_cannot_click(monkeypatch):
    screen = Screen()
    act = Mock()
    def locate(*args, **kw):
        screen.img = screen.img.copy()
        screen.img.putpixel((300, 300), (255, 255, 255))
        return 300, 300, "fixture", 5
    monkeypatch.setattr(hd, "_fast_xy_vision_locate", locate)
    result = hd.execute_tool_call(screen, act, grounder(), "hyperdive_click", {"target": "Output"})
    assert not result["ok"] and "changed" in result["error"]
    act.click_smooth.assert_not_called()


def test_late_provider_cannot_block_or_queue_requests(monkeypatch):
    release = Event()
    slow = Mock(side_effect=lambda **kwargs: release.wait(2))
    monkeypatch.setattr(hd._hd_router.ROUTER, "vision_json", slow)
    start = time.monotonic()
    try:
        for _ in range(2):
            with pytest.raises(TimeoutError):
                hd._bounded_locator(.05)
        assert time.monotonic() - start < .4 and slow.call_count == 1
    finally:
        release.set()
        assert hd._GROUND_VISION_BUSY.acquire(timeout=.5)
        hd._GROUND_VISION_BUSY.release()


@pytest.mark.parametrize("app,goal,keys", [
    ('"com.microsoft.vscode", "com.microsoft.VSCode"', "open command palette", "ctrl+shift+p"),
    ("brave-browser", "show downloads", "ctrl+j"),
    ("org.kde.dolphin", "open the parent folder", "alt+Up"),
    ("org.kde.konsole", "open a new tab", "ctrl+shift+t"),
    ("kate", "open find", "ctrl+f"),
])
def test_app_specific_shortcuts(app, goal, keys):
    name, args = hd.actions.local_plan(goal, {"wm_class": app})
    assert name == "hyperdive_key" and args["keys"] == keys


def test_command_cancelled_on_focus_change(monkeypatch):
    act = Mock()
    monkeypatch.setattr(hd, "_window", lambda: CODE)
    plan = hd.local_plan("open the command palette")
    result = hd.execute_tool_call(Screen(), act, grounder(), *plan)
    assert not result["ok"]
    act.press_keys.assert_not_called()


def test_divider_requires_adjacent_tab():
    tab = control("Terminal", "page tab", 386, 593)
    unrelated = control("Problems", "page tab", 98, 695)
    menu = control("Terminal", "menu", 386, 41)
    assert hd.actions.panel_header([tab, unrelated, menu], VIEW) is None
    assert hd.actions.panel_header([tab, control("Output", "page tab", 180, 593)], VIEW) == tab


@pytest.mark.parametrize("motion,ok", [(-108,True), (0,False), (108,False), (-50,False)])
def test_pane_size_requires_actual_movement(monkeypatch, motion, ok):
    actions = hd.actions
    tab = control("Terminal", "page tab", 386, 593)
    monkeypatch.setattr(actions, "locate_panel", lambda *a: tab)
    monkeypatch.setattr(actions, "divider", lambda *a: (980,573))
    monkeypatch.setattr(actions, "measure_shift", lambda *a: motion)
    ptr = Mock(native_ok=True)
    ptr.get_pos.return_value = 980, 573
    result = actions.resize_panel(Screen(), ptr, None, None, (), VIEW, {}, lambda: True)
    assert result["ok"] is ok and result["panel_height_px"] == 327-motion
    assert ptr.drag_vertical.call_args.args[:3] == (980,573,465)


def test_no_resize_without_cursor_confirmation(monkeypatch):
    monkeypatch.setattr(hd.actions, "locate_panel", lambda *a: control("Terminal", "page tab", 386, 593))
    monkeypatch.setattr(hd.time, "sleep", lambda *_:None)
    ptr = Mock(native_ok=True)
    ptr.get_pos.return_value = (101, 99)
    ptr.cursor_shape.return_value = 4
    result = hd.actions.resize_panel(Screen(), ptr, None, None, (), VIEW, {}, lambda: True)
    assert not result["ok"]
    ptr.drag_vertical.assert_not_called()


def test_cancel_mid_drag_releases_button(monkeypatch):
    monkeypatch.setattr(hd.time, "sleep", lambda *_:None)
    ptr = Mock()
    ptr._lock = hd.threading.Lock()
    hd.X11SmoothPointer.drag_vertical(ptr, 100, 200, 300, lambda:False)
    assert [call.args[2] for call in ptr._xtst.XTestFakeButtonEvent.call_args_list] == [1, 0]
    ptr.move_instant.assert_not_called()


def test_local_autopilot_handles_real_utterance_without_provider(monkeypatch):
    monkeypatch.setattr(hd, "_window", lambda: CODE)
    resize = Mock(return_value=dict(ok=True, panel_height_px=435, summary="Resized"))
    monkeypatch.setattr(hd, "_resize_pane", resize)
    act = Mock()
    result = hd.run_autonomous_autopilot(Screen(), act, grounder(), "resizet erminal pane in vscode")
    assert result["ok"] and result["model_used"]=="local"
    resize.assert_called_once()
    act.resize_text.assert_not_called()
    act.press_keys.assert_not_called()
