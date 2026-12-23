"""Bounded UI Automation snapshots with the same shape as Linux accessibility results."""

from __future__ import annotations

import threading
import time
from collections import deque
from contextlib import nullcontext


class UIAInspector:
    def __init__(self, api=None):
        self.api = api
        self._gate = threading.Lock()

    @property
    def available(self):
        if self.api is not None:
            return True
        import importlib.util

        return importlib.util.find_spec("uiautomation") is not None

    def controls(self, max_nodes=480, *, focused=False, timeout=0.21, include_panels=False, panels_only=False):
        if not self.available or not self._gate.acquire(blocking=False):
            return []
        output: list[dict[str, object]] = []
        deadline = time.monotonic() + timeout

        def run():
            try:
                if self.api is None:
                    import uiautomation as api
                else:
                    api = self.api
                with getattr(api, "UIAutomationInitializerInThread", nullcontext)():
                    root = api.GetFocusedControl() if focused else api.GetForegroundControl()
                    queue = deque([root])
                    if not focused and (include_panels or panels_only):
                        if panels_only:
                            queue.clear()
                        queue.extend(
                            w
                            for w in api.GetRootControl().GetChildren()
                            if w.ControlTypeName in ("MenuControl", "ToolBarControl")
                            or w.ClassName in ("Shell_TrayWnd", "NotifyIconOverflowWindow")
                        )
                    while queue and max_nodes > len(visited) and time.monotonic() < deadline:
                        u = queue.popleft()
                        if not u or id(u) in visited:
                            continue
                        visited[id(u)] = u
                        try:
                            if not focused:
                                queue.extend(u.GetChildren()[:max_nodes])
                            item = self.describe(u, focused)
                            if item:
                                output.append(item)
                        except Exception:
                            continue
            except Exception:
                pass
            finally:
                self._gate.release()

        visited = {}
        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        worker.join(timeout)
        return list(output)

    @staticmethod
    def describe(u, focused):
        from hyperdive_grounding import Bounds

        rect = u.BoundingRectangle
        w, h = rect.right - rect.left, rect.bottom - rect.top
        if w < 4 or h < 4 or u.IsOffscreen or not u.IsEnabled:
            return None
        kind = u.ControlTypeName.removesuffix("Control").lower()
        password = bool(u.IsPassword)
        role = (
            "password text"
            if password
            else {
                "edit": "entry",
                "combobox": "combo box",
                "menuitem": "menu item",
                "hyperlink": "link",
                "document": "text",
                "checkbox": "check box",
            }.get(kind, kind)
        )
        editable = kind in ("edit", "combobox", "document") and not password
        item = dict(
            name="" if password else u.Name,
            role=role,
            box=Bounds(rect.left, rect.top, w, h),
            px=rect.left + w // 2,
            py=rect.top + h // 2,
            focused=bool(u.HasKeyboardFocus),
            focusable=bool(u.IsKeyboardFocusable),
            editable=editable,
            readonly=not editable,
            composer=False,
        )
        if focused and editable:
            try:
                p = u.GetValuePattern()
                item.update(readonly=bool(p.IsReadOnly), editable=not p.IsReadOnly, value=p.Value[-16384:])
            except Exception:
                pass
        return item

    def find_control(self, *args, **kwargs):
        from hyperdive_grounding import LinuxATSPIInspector

        return LinuxATSPIInspector.find_control(self, *args, **kwargs)
