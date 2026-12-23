# ruff: noqa: E402
"""OS contracts, exercised without sending input to the test machine."""

import ctypes as c
import http.client
import json
import os
import runpy
import sys
import threading
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "hyperdive_cu"), str(ROOT / "scripts")]
from hyperdive_platform import accessibility, wasapi
from hyperdive_platform import windows as win


def api():
    return win.Windows((Mock(), Mock(), Mock()))


def test_physical_monitors_and_dpi():
    driver = api()
    driver.u.SetProcessDpiAwarenessContext.return_value = 1
    assert driver.dpi()
    assert driver.u.SetProcessDpiAwarenessContext.call_args.args[0].value == c.c_void_p(-4).value

    def enum(dc, clip, callback, data):
        for box in [(-1600, -120, 0, 900), (0, 0, 1920, 1080)]:
            assert callback(None, None, c.pointer(win.Rect(*box)), 0)
        return True

    driver.u.EnumDisplayMonitors.side_effect = enum
    assert driver.geometry() == (-1600, -120, 3520, 1200)
    assert win.absolute(-5000, -300, driver.geometry()) == (0, 0)
    assert win.absolute(1919, 1079, driver.geometry()) == (65535, 65535)
    assert win.absolute(5, 10, (5, 10, 1, 1)) == (0, 0)
    with pytest.raises(ValueError):
        win.absolute(0, 0, (0, 0, 0, 5))


def test_send_input_abi_keyup_and_unicode():
    assert c.sizeof(win.Input) == (40 if c.sizeof(c.c_void_p) == 8 else 28)
    batch = win.chord("Ctrl+Shift+V")
    assert [x.payload.key.vk for x in batch] == [17, 16, 86, 86, 16, 17]
    assert [x.payload.key.flags for x in batch] == [0, 0, 0, 2, 2, 2]
    data = "नमस्ते \U0001F44B"
    codes = win.unicode_events(data)
    assert b"".join(x.payload.key.scan.to_bytes(2, "little") for x in codes[::2]) == data.encode("utf-16-le")
    assert all(x.payload.key.flags == 6 for x in codes[1::2])
    driver = api()
    driver.u.SendInput.return_value = 4
    assert driver.send_keys("ctrl+v")
    driver.u.SendInput.return_value = 0
    with pytest.raises(OSError):
        driver.send_keys("ctrl+v")
    with pytest.raises(ValueError):
        driver.send_keys("unsupported")


def test_hover_and_cancelled_drag_releases_button():
    driver = api()

    def cursor(p):
        p._obj.flags = 1
        p._obj.cursor = 8000
        return True

    driver.u.GetCursorInfo.side_effect = cursor
    assert driver.cursor_shape() == 8000
    driver.send = Mock()
    driver.drag_vertical(0, 10, 40, lambda: False)
    assert [a.args[0][0].payload.mouse.flags for a in driver.send.call_args_list] == [2, 4]
    driver.click_button(5, 2)
    batch = driver.send.call_args.args[0]
    assert len(batch) == 2 and batch[0].payload.mouse.flags == 0x800
    assert c.c_int32(batch[0].payload.mouse.data).value == -120


def test_clipboard_win32_transfer_and_cleanup():
    driver = api()
    text = "हैलो \U0001F44B\nprint(42)"
    buf = c.create_string_buffer(len((text + "\x00").encode("utf-16-le")))
    driver.k.GlobalAlloc.return_value = 3
    driver.k.GlobalLock.return_value = c.addressof(buf)
    driver.k.GlobalSize.return_value = c.sizeof(buf)
    driver.u.GetClipboardData.return_value = 3
    assert driver.clipboard("set", text)["ok"]
    assert driver.clipboard("get")["text"] == text
    driver.k.GlobalFree.assert_not_called()
    driver.u.SetClipboardData.return_value = 0
    with pytest.raises(OSError):
        driver.clipboard("set", text)
    driver.k.GlobalFree.assert_called_once_with(3)
    with pytest.raises(ValueError):
        driver.clipboard("set", "a\0b")
    assert driver.u.CloseClipboard.call_count == driver.u.DestroyWindow.call_count == 4


def test_foreground_focus_detaches_on_failure():
    driver = api()
    driver.u.IsIconic.return_value = True
    driver.u.SetForegroundWindow.return_value = False
    driver.u.GetWindowThreadProcessId.return_value = 3
    driver.k.GetCurrentThreadId.return_value = 8
    assert not driver.control(1, "focus")
    assert [v.args for v in driver.u.AttachThreadInput.call_args_list] == [(8, 3, True), (8, 3, False)]
    assert not driver.control(1, "arbitrary")


def test_uia_private_fields_and_physical_bounds(monkeypatch):
    if "hyperdive_grounding" not in sys.modules:
        monkeypatch.setitem(sys.modules, "hyperdive_grounding", NS(Bounds=lambda *b: b))
    edit = NS(
        BoundingRectangle=NS(left=-200, top=100, right=-100, bottom=150),
        IsOffscreen=False,
        IsEnabled=True,
        ControlTypeName="EditControl",
        IsPassword=False,
        Name="Search",
        HasKeyboardFocus=True,
        IsKeyboardFocusable=True,
        GetValuePattern=lambda: NS(IsReadOnly=False, Value="हिंदी"),
    )
    inspector = accessibility.UIAInspector(NS(GetFocusedControl=lambda: edit))
    item = inspector.controls(focused=True)[0]
    assert (item["px"], item["py"], item["value"]) == (-150, 125, "हिंदी")
    edit.IsPassword = True
    item = inspector.controls(focused=True)[0]
    assert "value" not in item and not item["editable"] and not item["name"]
    edit.IsOffscreen = True
    assert inspector.controls(focused=True) == []


def test_mss_fallback_on_stale_dxgi(monkeypatch):
    image = Mock()
    image.frombytes.return_value = NS(size=(2, 1))
    monkeypatch.setitem(sys.modules, "PIL", NS(Image=image))
    driver = api()
    driver._local.camera = NS(grab=lambda: None)
    driver._local.sct = NS(
        monitors=[dict(left=-2, top=0, width=2, height=1)], grab=lambda mon: NS(size=(2, 1), bgra=b"\0" * 8)
    )
    assert driver.capture(None)[1:] == (-2, 0, 2, 1)
    image.frombytes.assert_called_once()


def test_wasapi_channels_are_distinct():
    audio = wasapi.commands()
    assert [audio[k][-1] for k in ("rec_cmd", "play_cmd", "mon_cmd")] == ["mic", "play", "monitor"]
    pa = NS(
        get_host_api_info_by_type=lambda t: dict(defaultInputDevice=11, defaultOutputDevice=12),
        get_device_info_by_index=lambda i: i,
        get_default_wasapi_loopback=lambda: 13,
    )
    assert [wasapi.device(pa, kind, 1) for kind in ("mic", "play", "monitor")] == [11, 12, 13]


def test_cdp_isolation_and_url_validation(monkeypatch):
    import subprocess

    runner = Mock()
    monkeypatch.setattr(subprocess, "run", runner)
    assert not win.launch_cdp({"title": "Chrome"}, "file:///forbidden")
    runner.assert_not_called()
    assert win.launch_cdp({"title": "Brave"}, "https://example.invalid/a?b=c&d=e")["ok"]
    assert runner.call_args.args[0][-1] == "https://example.invalid/a?b=c&d=e"
    script = (ROOT / "scripts/cdp_browser_win.ps1").read_text()
    assert '$mode = "default"' in script and '$config.mode -ceq "cdp"' in script
    assert "127.0.0.1" in script and "cdp-profiles" in script and "robocopy" not in script
    assert win.open_target("arbitrary.exe --arg")["ok"] is False


@pytest.mark.parametrize(
    "origin",
    [
        "https://localhost.attacker.invalid",
        "http://localhost:333@invalid",
        "file://evil",
        "https://evil.invalid",
        "http://[::",
    ],
)
def test_launcher_rejects_untrusted_origin(origin):
    launcher = runpy.run_path(str(ROOT / "scripts/hyperdive-launcher.py"))
    assert not launcher["_origin_ok"](origin)


def test_launcher_real_status_and_boundary(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    launcher = runpy.run_path(str(ROOT / "scripts/hyperdive-launcher.py"))
    token = launcher["_load_or_create_token"]()
    assert token == launcher["_load_or_create_token"]()
    with launcher["make_server"](token, port=0) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            for origin, key, expected in (
                ("null", token, 200),
                ("null", "wrong", 403),
                ("http://localhost.invalid", token, 403),
            ):
                client = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)
                client.request("GET", "/status", headers={"Origin": origin, "X-HyperDive-Token": key})
                reply = client.getresponse()
                assert reply.status == expected
                data = json.loads(reply.read())
                assert not data.get("running") and token not in str(data)
                client.close()
        finally:
            server.shutdown()
            thread.join(2)


def test_sidebar_install_preserves_other_settings(tmp_path, monkeypatch):
    from install_hyperdive import install

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    folder = tmp_path / "BetterGravity Test"
    folder.mkdir()
    settings = folder / "settings.json"
    settings.write_text('{"plugins":{"enabled":["existing"]},"flag":true}')
    for _ in range(2):
        install(folder)
    assert json.loads(settings.read_text()) == {"plugins": {"enabled": ["existing", "hyperdive-sidebar"]}, "flag": True}
    target = folder / "plugins/hyperdive-sidebar/index.js"
    assert "__LOCAL_LAUNCHER_TOKEN__" not in target.read_text(encoding="utf8")
    assert "__LOCAL_LAUNCHER_TOKEN__" in (ROOT / "plugins/hyperdive-sidebar/index.js").read_text(encoding="utf8")
    if os.name != "nt":
        assert target.stat().st_mode & 0o777 == 0o600
