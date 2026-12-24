#!/usr/bin/env python3
"""HyperDive V16 Apex — Exact Skydive Cloud-Badge Logo (Black Inner Cursor) + Sleek Hover Settings Drawer +
Bottom Black Cloud Live Speech Box + Reliable Hover Collapse + Native System Cursor Only.
"""
import math
import os
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hyperdive_engine as _hd_boot

_hd_boot.init_x11_threads()
_hd_boot.register_self_pid(os.getpid())

from PyQt6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QAction, QBrush, QColor, QCursor, QIcon, QLinearGradient, QPainter, QPainterPath,
    QPen, QPixmap, QPolygonF, QRadialGradient,
)
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton,
    QSystemTrayIcon, QVBoxLayout, QWidget,
)

import hyperdive_voice as hv
from hyperdive_router import ROUTER
from hyperdive_telemetry import TELEMETRY
from hyperdive_watcher import LIVE_WATCHER
from hyperdive_hud_bus import HUD_BUS
from hyperdive_speed import CDP_CTRL, CURSOR_CTRL, SPEED_CTRL


class QtClipboardBridge(QObject):
    _req = pyqtSignal(str, str, object)

    def __init__(self):
        super().__init__()
        self._req.connect(self._on_req, Qt.ConnectionType.QueuedConnection)

    def _on_req(self, action: str, text: str, box: dict):
        try:
            cb = QApplication.clipboard()
            if action == "set":
                cb.setText(text)
                box["res"] = {"ok": True, "action": "set", "chars": len(text), "via": "qt"}
            else:
                box["res"] = {"ok": True, "action": "get", "text": (cb.text() or "")[:12000], "via": "qt"}
        except Exception as exc:
            box["res"] = {"ok": False, "error": str(exc)}
        finally:
            box["evt"].set()

    def call(self, action: str, text: str = "") -> dict:
        if threading.current_thread() is threading.main_thread():
            cb = QApplication.clipboard()
            if action == "set":
                cb.setText(text)
                return {"ok": True, "action": "set", "chars": len(text), "via": "qt"}
            return {"ok": True, "action": "get", "text": (cb.text() or "")[:12000], "via": "qt"}
        box = {"evt": threading.Event(), "res": {"ok": False, "error": "qt_clipboard_timeout"}}
        self._req.emit(action, text, box)
        box["evt"].wait(timeout=1.0)
        return box["res"]


class EventBridge(QObject):
    evt = pyqtSignal(str, dict)
    click_ring = pyqtSignal(int, int, str)
    hud_update = pyqtSignal(dict)
    markers_update = pyqtSignal(list)


class HyperDiveAgentCursor(QWidget):
    """HyperDive V32 PureCursor AI — Always-Visible Dedicated Glowing AI Cursor!
    - Visible 100% of the time on screen (never hides between clicks or when idle).
    - Uses exact KDE Plasma-safe click-through flags (NO WindowType.Tool, NO BypassWindowManagerHint)
      plus a lightweight periodic raise_() so KWin never hides or buries it under focused windows.
    - Distinct visual states: Ready/Listening breathing glow, Hover targeting reticle, Click burst ripple,
      Selecting purple drag aura, and Typing pulse.
    """

    HOT_X = 48
    HOT_Y = 48

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.resize(192, 114)
        self._cur_x = 0.0
        self._cur_y = 0.0
        self._tgt_x = 0.0
        self._tgt_y = 0.0
        self._has_pos = False
        self._always_visible = CURSOR_CTRL.is_purecursor()
        self._session_active = False
        self._ripple = 1.0
        self._pulse_phase = 0.0
        self._opacity = 0.90
        self._last_active = 0.0
        self._last_raise = 0.0
        self._kind = "idle"
        self._color = QColor("#38bdf8")
        self._badge = "HyperDive AI"
        self._anim = QTimer(self)
        self._anim.setInterval(33)  # Smooth 30Hz animation (low CPU/GIL overhead!)
        self._anim.timeout.connect(self._tick)

    def set_always_visible(self, enabled: bool, anchor_widget=None) -> None:
        self._always_visible = bool(enabled)
        if self._always_visible:
            self.ensure_visible_always(anchor_widget)
        elif not self._session_active and self.isVisible():
            self._anim.stop()
            self.hide()

    def ensure_visible_always(self, anchor_widget=None) -> None:
        """Show HyperDive's glowing AI cursor immediately and keep it visible while PureCursor 30Hz is active."""
        self._always_visible = True
        if not self._has_pos:
            try:
                scr = QApplication.primaryScreen()
                g = scr.availableGeometry() if scr else QRect(0, 0, 1920, 1080)
                if anchor_widget is not None:
                    ag = anchor_widget.frameGeometry()
                    sx = max(g.left() + 80, min(g.right() - 160, ag.center().x() + 92))
                    sy = max(g.top() + 80, min(g.bottom() - 120, ag.bottom() + 28))
                else:
                    sx = g.center().x() + 120
                    sy = g.top() + 110
                self._cur_x, self._cur_y = float(sx), float(sy)
                self._tgt_x, self._tgt_y = float(sx), float(sy)
                self._has_pos = True
            except Exception:
                self._cur_x, self._cur_y = 960.0, 160.0
                self._tgt_x, self._tgt_y = 960.0, 160.0
                self._has_pos = True
        self._badge = "Pure30Hz Live" if (self._always_visible and self._session_active) else ("Pure30Hz AI" if self._always_visible else "HyperDive AI")
        self._opacity = 0.92
        self.move(int(round(self._cur_x)) - self.HOT_X, int(round(self._cur_y)) - self.HOT_Y)
        self.setWindowOpacity(self._opacity)
        if not self.isVisible():
            self.show()
        self.raise_()
        if not self._anim.isActive():
            self._anim.start()
        self.update()

    def set_session_active(self, active: bool) -> None:
        self._session_active = bool(active)
        self._badge = "Pure30Hz Live" if (self._always_visible and self._session_active) else ("Pure30Hz AI" if self._always_visible else "HyperDive AI")
        self._color = QColor("#22d3ee") if self._session_active else QColor("#38bdf8")
        if self._always_visible:
            self.ensure_visible_always()

    def _to_logical(self, px: int, py: int):
        lx, ly = float(px), float(py)
        for monitor in QApplication.screens():
            g = monitor.geometry()
            dpr = monitor.devicePixelRatio() or 1.0
            x = g.x() + round((px - g.x()) / dpr)
            y = g.y() + round((py - g.y()) / dpr)
            if g.contains(QPoint(x, y)):
                lx, ly = float(x), float(y)
                break
        return lx, ly

    def flash(self, px: int, py: int, kind: str = "click"):
        lx, ly = self._to_logical(px, py)
        self._tgt_x, self._tgt_y = lx, ly
        if not self._has_pos or not self.isVisible():
            self._cur_x, self._cur_y = lx, ly
            self._has_pos = True
        self._kind = str(kind or "click")
        self._last_active = time.monotonic()
        self._opacity = 1.0

        if self._kind == "type":
            self._color = QColor("#38bdf8")
            self._badge = "Typing..."
            self._ripple = 0.0
        elif self._kind == "hover":
            self._color = QColor("#22d3ee")
            self._badge = "Hover"
        elif self._kind in ("select", "drag"):
            self._color = QColor("#a855f7")
            self._badge = "Selecting"
            self._ripple = 0.0
        elif self._kind == "right_click":
            self._color = QColor("#818cf8")
            self._badge = "Right Click"
            self._ripple = 0.0
        elif self._kind == "double_click":
            self._color = QColor("#c084fc")
            self._badge = "2x Click"
            self._ripple = 0.0
        elif self._kind == "glide":
            self._color = QColor("#38bdf8")
            self._badge = "AI Cursor"
        else:
            self._color = QColor("#38bdf8")
            self._badge = "Click"
            self._ripple = 0.0

        self.move(int(round(self._cur_x)) - self.HOT_X, int(round(self._cur_y)) - self.HOT_Y)
        self.setWindowOpacity(1.0)
        if not self.isVisible():
            self.show()
        self.raise_()
        self.update()
        if not self._anim.isActive():
            self._anim.start()

    def _tick(self):
        self._cur_x += (self._tgt_x - self._cur_x) * 0.58
        self._cur_y += (self._tgt_y - self._cur_y) * 0.58
        self._pulse_phase += 0.24
        self.move(int(round(self._cur_x)) - self.HOT_X, int(round(self._cur_y)) - self.HOT_Y)

        if self._ripple < 1.0:
            self._ripple = min(1.0, self._ripple + 0.11)

        now = time.monotonic()
        if (now - self._last_raise) >= 0.65:
            self._last_raise = now
            if self.isVisible():
                self.raise_()

        idle_s = now - self._last_active
        hold_s = 1.9 if self._kind in ("type", "hover", "select") else 1.4
        if self._last_active > 0.0 and idle_s > hold_s:
            if self._always_visible:
                # ALWAYS VISIBLE: settle smoothly into crisp breathing AI Ready / Listening cursor!
                self._badge = "Pure30Hz Live" if (self._always_visible and self._session_active) else ("Pure30Hz AI" if self._always_visible else "HyperDive AI")
                self._kind = "idle"
                self._color = QColor("#22d3ee") if self._session_active else QColor("#38bdf8")
                self._opacity = max(0.86, self._opacity - 0.03)
                self.setWindowOpacity(self._opacity)
            else:
                self._opacity = max(0.0, self._opacity - 0.12)
                self.setWindowOpacity(self._opacity)
                if self._opacity <= 0.02:
                    self._anim.stop()
                    self.hide()
                    return
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        hx, hy = float(self.HOT_X), float(self.HOT_Y)
        breathe = 1.0 + 0.08 * math.sin(self._pulse_phase)
        c = self._color

        # 1. Outer Luminous Electric Cyan/Indigo Aura around HyperDive's OWN Always-Visible AI Cursor
        outer_r = (34.0 if self._kind == "idle" else 40.0) * breathe
        aura = QRadialGradient(QPointF(hx + 3.0, hy + 5.0), outer_r)
        aura.setColorAt(0.0, QColor(255, 255, 255, 210))
        aura.setColorAt(0.32, QColor(c.red(), c.green(), c.blue(), 150))
        aura.setColorAt(0.68, QColor(129, 140, 248, 72))
        aura.setColorAt(1.0, QColor(56, 189, 248, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(aura))
        p.drawEllipse(QRectF(hx + 3.0 - outer_r, hy + 5.0 - outer_r, outer_r * 2.0, outer_r * 2.0))

        # 2. Live Hover / Select Targeting Reticle Ring
        if self._kind in ("hover", "select", "drag"):
            hr = (15.5 if self._kind == "hover" else 19.0) * breathe
            p.setBrush(QBrush(QColor(c.red(), c.green(), c.blue(), 40)))
            p.setPen(QPen(QColor(c.red(), c.green(), c.blue(), 240), 2.1, Qt.PenStyle.DashLine))
            p.drawEllipse(QRectF(hx - hr, hy - hr, hr * 2.0, hr * 2.0))

        # 3. Double Expanding Click / Type / Select Burst Rings
        if self._ripple < 1.0:
            ease = 1.0 - (1.0 - self._ripple) ** 3
            r_out = 8.0 + 32.0 * ease
            r_in = 4.0 + 19.0 * ease
            alpha_o = int(235 * (1.0 - self._ripple))
            alpha_i = int(250 * (1.0 - self._ripple))

            p.setBrush(QBrush(QColor(c.red(), c.green(), c.blue(), int(alpha_o * 0.22))))
            p.setPen(QPen(QColor(c.red(), c.green(), c.blue(), alpha_o), 2.6))
            p.drawEllipse(QRectF(hx - r_out, hy - r_out, r_out * 2.0, r_out * 2.0))

            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(255, 255, 255, alpha_i), 1.9))
            p.drawEllipse(QRectF(hx - r_in, hy - r_in, r_in * 2.0, r_in * 2.0))

        # 4. High-Contrast Glowing HyperDive AI Cursor Arrow (tip at exact HOT_X, HOT_Y!)
        arrow = QPainterPath()
        arrow.moveTo(hx, hy)
        arrow.lineTo(hx + 18.0, hy + 12.5)
        arrow.lineTo(hx + 10.2, hy + 14.0)
        arrow.lineTo(hx + 13.5, hy + 23.0)
        arrow.lineTo(hx + 9.4, hy + 24.8)
        arrow.lineTo(hx + 6.0, hy + 15.8)
        arrow.lineTo(hx + 0.6, hy + 21.2)
        arrow.closeSubpath()

        grad = QLinearGradient(hx, hy, hx + 18.0, hy + 24.0)
        grad.setColorAt(0.0, QColor("#ffffff"))
        grad.setColorAt(0.45, c)
        grad.setColorAt(1.0, QColor("#6366f1"))
        p.setBrush(QBrush(grad))
        p.setPen(QPen(QColor("#0f172a"), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPath(arrow)
        p.setPen(QPen(QColor("#ffffff"), 1.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPath(arrow)

        # 5. Sleek Compact AI Cursor Status Pill
        pill_rect = QRectF(hx + 20.0, hy + 16.0, 86.0, 21.0)
        p.setBrush(QBrush(QColor(8, 14, 28, 230)))
        p.setPen(QPen(QColor(c.red(), c.green(), c.blue(), 228), 1.3))
        p.drawRoundedRect(pill_rect, 10.0, 10.0)

        p.setPen(QPen(QColor("#f8fafc")))
        f = p.font()
        f.setPointSize(8)
        f.setBold(True)
        p.setFont(f)
        p.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, self._badge)


SubtleClickPulse = HyperDiveAgentCursor


class ScreenMarkerOverlay(QWidget):
    """Full-screen transparent click-through overlay painting glowing AI visual guidance markers
    (circles, arrows, highlight boxes, spotlights, numbered pins, & callout pills) directly on screen.
    Omits Qt.WindowType.Tool so KDE Plasma/KWin NEVER hides markers when switching apps!
    """

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._markers = []
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

    def _fit_virtual_screen(self):
        app = QApplication.instance()
        scr = (app.primaryScreen() if app else None)
        if scr is None:
            return
        geo = scr.geometry()
        for s in app.screens():
            geo = geo.united(s.geometry())
        self.setGeometry(geo)

    def set_markers(self, markers: list):
        self._markers = list(markers or [])
        if self._markers:
            self._fit_virtual_screen()
            if not self.isVisible():
                self.show()
            self.raise_()
            if not self._timer.isActive():
                self._timer.start()
            self.update()
        else:
            if self._timer.isActive():
                self._timer.stop()
            if self.isVisible():
                self.hide()

    def _tick(self):
        self._phase += 0.14
        now = time.monotonic()
        alive = [
            m for m in self._markers
            if not (m.get("duration_s", 0.0) > 0.0 and (now - m.get("created_at", now)) >= m["duration_s"])
        ]
        if len(alive) != len(self._markers):
            self._markers = alive
            HUD_BUS.list_markers()
        if not self._markers:
            self._timer.stop()
            self.hide()
            return
        if not self.isVisible():
            self.show()
        self.raise_()
        self.update()

    def paintEvent(self, _):
        if not self._markers:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ox, oy = self.x(), self.y()
        pulse = 0.5 + 0.5 * math.sin(self._phase)

        for m in self._markers:
            x = float(m.get("px", 0) - ox)
            y = float(m.get("py", 0) - oy)
            shape = str(m.get("shape") or "circle")
            col = QColor(str(m.get("color") or "#38bdf8"))
            glow = QColor(col)
            glow.setAlpha(int(65 + 75 * pulse))
            label = str(m.get("label") or "").strip()
            num = m.get("number")
            r = float(m.get("radius", 28))

            if shape == "spotlight":
                sr = r * (1.0 + 0.08 * pulse)
                p.setPen(QPen(glow, 6.0))
                p.setBrush(QBrush(QColor(col.red(), col.green(), col.blue(), 26)))
                p.drawEllipse(QPointF(x, y), sr + 10.0, sr + 10.0)
                p.setPen(QPen(col, 2.8))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QPointF(x, y), sr, sr)
            elif shape == "box":
                bw, bh = float(m.get("width", 120)), float(m.get("height", 44))
                rect = QRectF(x - bw * 0.5, y - bh * 0.5, bw, bh)
                p.setPen(QPen(glow, 5.5))
                p.setBrush(QBrush(QColor(col.red(), col.green(), col.blue(), 22)))
                p.drawRoundedRect(rect.adjusted(-3, -3, 3, 3), 10.0, 10.0)
                p.setPen(QPen(col, 2.4))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(rect, 8.0, 8.0)
            elif shape == "arrow":
                bob = math.sin(self._phase * 1.4) * 6.0
                tip = QPointF(x, y)
                tail = QPointF(x - 42.0 - bob, y - 42.0 - bob)
                p.setPen(QPen(glow, 7.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(tail, tip)
                p.setPen(QPen(col, 3.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(tail, tip)
                head = QPolygonF([tip, QPointF(x - 16.0, y - 4.0), QPointF(x - 4.0, y - 16.0)])
                p.setBrush(QBrush(col))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawPolygon(head)
            elif shape == "pin":
                bob = math.sin(self._phase * 1.2) * 3.0
                cy = y - 18.0 - bob
                p.setPen(QPen(QColor("#ffffff"), 1.6))
                p.setBrush(QBrush(col))
                p.drawEllipse(QPointF(x, cy), 13.0, 13.0)
                tri = QPolygonF([QPointF(x - 6.0, cy + 9.0), QPointF(x + 6.0, cy + 9.0), QPointF(x, y)])
                p.setPen(Qt.PenStyle.NoPen)
                p.drawPolygon(tri)
                if num is not None:
                    p.setPen(QPen(QColor("#06080e")))
                    f = p.font()
                    f.setPointSize(9)
                    f.setBold(True)
                    p.setFont(f)
                    p.drawText(QRectF(x - 13.0, cy - 13.0, 26.0, 26.0), Qt.AlignmentFlag.AlignCenter, str(num))
            else:
                rr = r + 5.0 * pulse
                p.setPen(QPen(glow, 5.5))
                p.setBrush(QBrush(QColor(col.red(), col.green(), col.blue(), 18)))
                p.drawEllipse(QPointF(x, y), rr + 3.0, rr + 3.0)
                p.setPen(QPen(col, 2.6))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QPointF(x, y), r, r)
                p.setBrush(QBrush(col))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(QPointF(x, y), 3.2, 3.2)

            if num is not None and shape != "pin":
                bx, by = x + r * 0.72, y - r * 0.72
                p.setBrush(QBrush(col))
                p.setPen(QPen(QColor("#06080e"), 1.2))
                p.drawEllipse(QPointF(bx, by), 10.5, 10.5)
                p.setPen(QPen(QColor("#06080e")))
                f = p.font()
                f.setPointSize(8)
                f.setBold(True)
                p.setFont(f)
                p.drawText(QRectF(bx - 10.5, by - 10.5, 21.0, 21.0), Qt.AlignmentFlag.AlignCenter, str(num))

            if label:
                f = p.font()
                f.setPointSize(10)
                f.setBold(True)
                p.setFont(f)
                fm = p.fontMetrics()
                tw = fm.horizontalAdvance(label) + 18
                th = fm.height() + 8
                lx = x + r + 10.0 if shape != "box" else x - tw * 0.5
                ly = y - th * 0.5 if shape != "box" else (y - float(m.get("height", 44)) * 0.5 - th - 6.0)
                pill = QRectF(max(8.0, min(self.width() - tw - 8.0, lx)), max(8.0, min(self.height() - th - 8.0, ly)), tw, th)
                p.setBrush(QBrush(QColor(8, 12, 22, 232)))
                p.setPen(QPen(col, 1.4))
                p.drawRoundedRect(pill, 8.0, 8.0)
                p.setPen(QPen(QColor("#f8fafc")))
                p.drawText(pill, Qt.AlignmentFlag.AlignCenter, label)


class BottomSpeechCloud(QWidget):
    """HyperDive V25 OmniGuide Interactive Cloud HUD.
    Omits Qt.WindowType.Tool so KDE Plasma/KWin NEVER hides the black listen box on focus loss!
    Supports typewriter guidance, dynamic clickable checklists, inline interactive input & controls,
    arbitrary colors/themes, dynamic resize (presets/px/grip), & drag-to-move anywhere on screen.
    """

    def __init__(self, on_user_send=None, on_clear_markers=None, on_toggle_interactive=None):
        super().__init__()
        self._on_user_send = on_user_send
        self._on_clear_markers = on_clear_markers
        self._on_toggle_interactive = on_toggle_interactive
        self._interactive = False
        self._apply_window_flags(interactive=False, show_again=False)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._opacity = 0.0
        self._target_opacity = 0.0
        self._last_update = 0.0
        self._mic_level = 0.0
        self._smooth_lvl = 0.0
        self._phase = 0.0
        self._mode = "user"
        self._pinned_live = False
        self._hud_pinned = False
        self._idle_hint = "Listening..."

        self._bg_color = QColor("#06080e")
        self._border_color = QColor("#38bdf8")
        self._text_color = QColor("#f8fafc")
        self._accent_color = QColor("#38bdf8")
        self._hud_opacity = 0.94
        self._hud_width = 440
        self._hud_height = 0
        self._position_mode = "dock"
        self._custom_pos = None
        self._full_text = ""
        self._shown_len = 0
        self._typewriter_active = False
        self._title = ""
        self._steps = []
        self._drag_off = None
        self._resize_origin = None
        self._resize_start_sz = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(36, 9, 16, 9)
        outer.setSpacing(6)

        self._hdr_row = QHBoxLayout()
        self._hdr_row.setContentsMargins(0, 0, 0, 0)
        self._hdr_row.setSpacing(5)
        self.lbl_title = QLabel("")
        self.lbl_title.setVisible(False)
        self.lbl_title.setStyleSheet("color: #38bdf8; font-size: 11px; font-weight: 700; letter-spacing: 0.4px; background: transparent;")
        self._hdr_row.addWidget(self.lbl_title, 1)

        self._ctrl_bar = QWidget()
        self._ctrl_bar.setVisible(False)
        cbar = QHBoxLayout(self._ctrl_bar)
        cbar.setContentsMargins(0, 0, 0, 0)
        cbar.setSpacing(3)
        btn_css = (
            "QPushButton { background: rgba(255,255,255,18); color: #e2e8f0; border: 1px solid rgba(255,255,255,34); "
            "border-radius: 6px; padding: 1px 6px; font-size: 11px; min-width: 22px; }"
            "QPushButton:hover { background: rgba(56,189,248,60); }"
        )
        self.btn_shrink = QPushButton("−")
        self.btn_grow = QPushButton("+")
        self.btn_theme = QPushButton("●")
        self.btn_pin = QPushButton("Pin")
        self.btn_clr_mark = QPushButton("Clear")
        self.btn_close_int = QPushButton("×")
        for b, tip in [
            (self.btn_shrink, "Shrink cloud box"),
            (self.btn_grow, "Grow cloud box"),
            (self.btn_theme, "Cycle box theme/color"),
            (self.btn_pin, "Toggle pin"),
            (self.btn_clr_mark, "Clear screen markers"),
            (self.btn_close_int, "Return to click-through"),
        ]:
            b.setStyleSheet(btn_css)
            b.setToolTip(tip)
            cbar.addWidget(b)
        self.btn_shrink.clicked.connect(lambda: HUD_BUS.update_hud({"action": "resize", "direction": "smaller"}))
        self.btn_grow.clicked.connect(lambda: HUD_BUS.update_hud({"action": "resize", "direction": "larger"}))
        self.btn_theme.clicked.connect(lambda: HUD_BUS.cycle_theme())
        self.btn_pin.clicked.connect(lambda: HUD_BUS.update_hud({"action": "recolor", "pinned": not self._hud_pinned}))
        self.btn_clr_mark.clicked.connect(lambda: (self._on_clear_markers() if self._on_clear_markers else HUD_BUS.clear_markers()))
        self.btn_close_int.clicked.connect(lambda: HUD_BUS.update_hud({"action": "toggle_interactive", "interactive": False}))
        self._hdr_row.addWidget(self._ctrl_bar, 0)
        outer.addLayout(self._hdr_row)

        self.lbl_text = QLabel("")
        self.lbl_text.setTextFormat(Qt.TextFormat.PlainText)
        self.lbl_text.setWordWrap(True)
        self.lbl_text.setMaximumWidth(440)
        self.lbl_text.setStyleSheet("color: #f8fafc; font-size: 13.5px; font-weight: 500; background: transparent;")
        outer.addWidget(self.lbl_text)

        self._steps_box = QWidget()
        self._steps_box.setVisible(False)
        self._steps_lay = QVBoxLayout(self._steps_box)
        self._steps_lay.setContentsMargins(0, 2, 0, 2)
        self._steps_lay.setSpacing(3)
        outer.addWidget(self._steps_box)

        self._input_row = QWidget()
        self._input_row.setVisible(False)
        ilay = QHBoxLayout(self._input_row)
        ilay.setContentsMargins(0, 4, 0, 0)
        ilay.setSpacing(5)
        self.txt_hud_cmd = QLineEdit()
        self.txt_hud_cmd.setPlaceholderText("Ask or guide HyperDive...")
        self.txt_hud_cmd.setStyleSheet(
            "QLineEdit { background: rgba(255,255,255,14); color: #f8fafc; border: 1px solid rgba(255,255,255,36); "
            "border-radius: 8px; padding: 4px 8px; font-size: 12px; }"
        )
        self.btn_hud_send = QPushButton("Send")
        self.btn_hud_send.setStyleSheet(btn_css)
        self.txt_hud_cmd.returnPressed.connect(self._submit_inline_cmd)
        self.btn_hud_send.clicked.connect(self._submit_inline_cmd)
        ilay.addWidget(self.txt_hud_cmd, 1)
        ilay.addWidget(self.btn_hud_send, 0)
        outer.addWidget(self._input_row)

        self._fade_timer = QTimer(self)
        self._fade_timer.setInterval(20)
        self._fade_timer.timeout.connect(self._tick)
        self._fade_timer.start()

    def _apply_window_flags(self, *, interactive: bool, show_again: bool = True):
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        if not interactive:
            flags |= Qt.WindowType.WindowTransparentForInput | Qt.WindowType.WindowDoesNotAcceptFocus
        self.setWindowFlags(flags)
        if show_again:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self.show()
            self.raise_()
            if interactive:
                self.activateWindow()
                self.txt_hud_cmd.setFocus()

    def _submit_inline_cmd(self):
        txt = self.txt_hud_cmd.text().strip()
        if not txt:
            return
        self.txt_hud_cmd.clear()
        HUD_BUS.emit_user_action("text", {"text": txt})
        if self._on_user_send is not None:
            self._on_user_send(txt)

    def _rebuild_checklist(self, steps: list):
        while self._steps_lay.count():
            item = self._steps_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        if not steps:
            self._steps_box.setVisible(False)
            return
        self._steps_box.setVisible(True)
        txt_hex = self._text_color.name()
        acc_hex = self._accent_color.name()
        for idx, s in enumerate(steps):
            cb = QCheckBox(str(s.get("text", "")))
            cb.setChecked(bool(s.get("done", False)))
            cb.setStyleSheet(
                f"QCheckBox {{ color: {txt_hex}; font-size: 12px; spacing: 6px; background: transparent; }}"
                f"QCheckBox::indicator {{ width: 13px; height: 13px; border-radius: 3px; border: 1px solid {acc_hex}; }}"
                f"QCheckBox::indicator:checked {{ background: {acc_hex}; }}"
            )
            cb.toggled.connect(lambda checked, i=idx: HUD_BUS.update_hud({"action": "check_step", "step_index": i, "done": checked}))
            self._steps_lay.addWidget(cb)

    def apply_hud_state(self, st: dict, logo_widget: QWidget = None):
        self._bg_color = QColor(str(st.get("bg_color") or "#06080e"))
        self._border_color = QColor(str(st.get("border_color") or "#38bdf8"))
        self._text_color = QColor(str(st.get("text_color") or "#f8fafc"))
        self._accent_color = QColor(str(st.get("accent_color") or "#38bdf8"))
        self._hud_opacity = max(0.35, min(1.0, float(st.get("opacity", 0.94))))
        self._hud_width = max(260, min(1024, int(st.get("width", 440))))
        self._hud_height = max(0, min(780, int(st.get("height", 0))))
        self._hud_pinned = bool(st.get("pinned", False))
        self._position_mode = str(st.get("position") or "dock")
        if st.get("x") is not None and st.get("y") is not None and self._position_mode == "custom":
            self._custom_pos = QPoint(int(st["x"]), int(st["y"]))
        elif self._position_mode == "dock":
            self._custom_pos = None

        want_interactive = bool(st.get("interactive", False))
        if want_interactive != self._interactive:
            self._interactive = want_interactive
            self._apply_window_flags(interactive=want_interactive, show_again=bool(st.get("visible", True)))
            self._ctrl_bar.setVisible(want_interactive)
            self._input_row.setVisible(want_interactive)
            if self._on_toggle_interactive is not None:
                self._on_toggle_interactive(want_interactive)

        self.lbl_title.setStyleSheet(f"color: {self._accent_color.name()}; font-size: 11px; font-weight: 700; background: transparent;")
        self.lbl_text.setStyleSheet(f"color: {self._text_color.name()}; font-size: 13.5px; font-weight: 500; background: transparent;")
        self.lbl_text.setMaximumWidth(max(220, self._hud_width - 54))
        self._title = str(st.get("title") or "")
        self.lbl_title.setText(self._title)
        self.lbl_title.setVisible(bool(self._title) or self._interactive)

        new_txt = str(st.get("text") or "")
        if st.get("mode") in ("guide", "checklist"):
            self._mode = "guide"
            if new_txt != self._full_text:
                self._full_text = new_txt
                if st.get("typewriter", True) and new_txt:
                    self._shown_len = 0
                    self._typewriter_active = True
                    self.lbl_text.setText("")
                else:
                    self._shown_len = len(new_txt)
                    self._typewriter_active = False
                    self.lbl_text.setText(new_txt)
            self._last_update = time.monotonic()
            self._target_opacity = 1.0

        steps = list(st.get("steps") or [])
        if steps != self._steps:
            self._steps = steps
            self._rebuild_checklist(steps)

        if self._hud_height > 0:
            self.setMinimumHeight(self._hud_height)
        else:
            self.setMinimumHeight(0)
        self.setMinimumWidth(min(self._hud_width, 960) if (self._title or steps or self._interactive or st.get("action") == "resize") else 0)
        self.adjustSize()

        if st.get("visible", True):
            self._target_opacity = 1.0
            if not self.isVisible():
                self.show()
            self.raise_()
        else:
            self._target_opacity = 0.0
        if logo_widget is not None:
            self.position_below(logo_widget)
        self.update()

    def set_live_content(self, mode: str, text: str, mic_level: float = 0.0):
        if self._hud_pinned and self._steps and mode == "user" and not text.strip():
            return
        self._mode = mode
        self._mic_level = max(self._mic_level * 0.5, float(mic_level))
        self._last_update = time.monotonic()
        self._target_opacity = 1.0
        clean = text.strip() if text and text.strip() else self._idle_hint
        self._full_text = clean
        self._shown_len = len(clean)
        self._typewriter_active = False
        self.lbl_text.setText(clean)
        self.adjustSize()
        if not self.isVisible():
            self.show()
        self.raise_()
        self.update()

    def set_pinned_live(self, active: bool, hint: str = "Listening..."):
        self._pinned_live = bool(active)
        if hint:
            self._idle_hint = hint
        if self._pinned_live:
            self._last_update = time.monotonic()
            self._target_opacity = 1.0
            if not self.lbl_text.text().strip():
                self.lbl_text.setText(self._idle_hint)
                self.adjustSize()
            if not self.isVisible():
                self.show()
            self.raise_()
            self.update()
        else:
            self._last_update = time.monotonic() - 1.5

    def pulse_speaking(self, mic_level: float):
        self._mic_level = float(mic_level)
        if mic_level > 0.03:
            self._last_update = time.monotonic()
            if not self.isVisible() or self._target_opacity < 1.0:
                cur = self.lbl_text.text() if (self._mode == "user" and self.lbl_text.text()) else self._idle_hint
                self.set_live_content("user", cur, mic_level)

    def position_below(self, logo_widget: QWidget):
        self.adjustSize()
        ag = logo_widget.frameGeometry()
        geo = (QApplication.screenAt(ag.center()) or QApplication.primaryScreen()).availableGeometry()
        if self._position_mode == "custom" and self._custom_pos is not None:
            x = max(geo.x() + 6, min(geo.right() - self.width() - 6, self._custom_pos.x()))
            y = max(geo.y() + 6, min(geo.bottom() - self.height() - 6, self._custom_pos.y()))
            self.move(x, y)
            return
        pos_map = {
            "top_left": (geo.x() + 18, geo.y() + 18),
            "top_right": (geo.right() - self.width() - 18, geo.y() + 18),
            "top_center": (geo.center().x() - self.width() // 2, geo.y() + 18),
            "bottom_left": (geo.x() + 18, geo.bottom() - self.height() - 22),
            "bottom_right": (geo.right() - self.width() - 18, geo.bottom() - self.height() - 22),
            "bottom_center": (geo.center().x() - self.width() // 2, geo.bottom() - self.height() - 22),
            "center": (geo.center().x() - self.width() // 2, geo.center().y() - self.height() // 2),
        }
        if self._position_mode in pos_map:
            self.move(*pos_map[self._position_mode])
            return
        cx = ag.center().x()
        x = max(geo.x() + 12, min(geo.right() - self.width() - 12, cx - self.width() // 2))
        y = ag.bottom() + 8
        drawer = logo_widget.drawer
        if drawer.isVisible() and drawer._anim_target_p > 0:
            y = max(y, drawer.frameGeometry().bottom() + 8)
        if y + self.height() > geo.bottom() - 6:
            y = max(geo.top() + 8, ag.top() - self.height() - 10)
        self.move(x, y)

    def mousePressEvent(self, ev):
        if self._interactive and ev.button() == Qt.MouseButton.LeftButton:
            pos = ev.position().toPoint()
            if pos.x() >= self.width() - 18 and pos.y() >= self.height() - 18:
                self._resize_origin = ev.globalPosition().toPoint()
                self._resize_start_sz = (self.width(), self.height())
            else:
                self._drag_off = ev.globalPosition().toPoint() - self.frameGeometry().topLeft()
            ev.accept()

    def mouseMoveEvent(self, ev):
        if self._interactive and self._resize_origin is not None and self._resize_start_sz is not None:
            d = ev.globalPosition().toPoint() - self._resize_origin
            nw = max(280, min(980, self._resize_start_sz[0] + d.x()))
            nh = max(84, min(720, self._resize_start_sz[1] + d.y()))
            self._hud_width, self._hud_height = nw, nh
            self.setMinimumWidth(nw)
            self.setMinimumHeight(nh)
            self.adjustSize()
            ev.accept()
        elif self._interactive and self._drag_off is not None:
            pt = ev.globalPosition().toPoint() - self._drag_off
            self._position_mode = "custom"
            self._custom_pos = pt
            self.move(pt)
            ev.accept()

    def mouseReleaseEvent(self, ev):
        if self._resize_origin is not None:
            self._resize_origin = None
            HUD_BUS.update_hud({"action": "resize", "width": self._hud_width, "height": self._hud_height})
        if self._drag_off is not None:
            self._drag_off = None
            HUD_BUS.update_hud({"action": "move", "x": self.x(), "y": self.y()})

    def _tick(self):
        self._phase += 0.22
        self._smooth_lvl += (self._mic_level - self._smooth_lvl) * 0.26
        self._mic_level *= 0.94
        now = time.monotonic()

        if self._typewriter_active and self._shown_len < len(self._full_text):
            self._shown_len = min(len(self._full_text), self._shown_len + 3)
            self.lbl_text.setText(self._full_text[:self._shown_len])
            self.adjustSize()
            self._last_update = now
            if self._shown_len >= len(self._full_text):
                self._typewriter_active = False

        keep_alive = self._pinned_live or self._hud_pinned or self._interactive
        if keep_alive:
            self._target_opacity = 1.0
            if (not self._hud_pinned and not self._steps and not self._interactive
                    and (now - self._last_update) > 5.0 and self.lbl_text.text() != self._idle_hint):
                self._mode = "user"
                self.lbl_text.setText(self._idle_hint)
                self.adjustSize()
                self._last_update = now
            if not self.isVisible():
                self.show()
                self.raise_()
        elif self._target_opacity > 0.0 and (now - self._last_update) > 4.5:
            self._target_opacity = 0.0

        diff = self._target_opacity - self._opacity
        if abs(diff) > 0.01:
            self._opacity += diff * 0.22
            self.setWindowOpacity(max(0.0, min(1.0, self._opacity)))
            self.update()
        elif self._target_opacity == 0.0 and self.isVisible():
            self.hide()
        elif self.isVisible():
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())
        r = QRectF(1.5, 1.5, w - 3.0, h - 3.0)

        bg = QColor(self._bg_color)
        bg.setAlpha(int(255 * self._hud_opacity))
        p.setBrush(QBrush(bg))
        rim = QColor(self._border_color)
        rim.setAlpha(min(255, 85 + int(90 * min(1.0, self._smooth_lvl))))
        p.setPen(QPen(rim, 1.35))
        rad = min(20.0, h * 0.45) if h < 84 else 16.0
        p.drawRoundedRect(r, rad, rad)

        accent = self._accent_color if self._mode in ("user", "guide") else QColor("#a78bfa" if self._mode == "ai" else "#34d399")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(accent))
        cy = min(26.0, h * 0.5) if h > 72 else h * 0.5
        for i, offset in enumerate((-5.0, 0.0, 5.0)):
            wave = abs(math.sin(self._phase + i * 1.15))
            amp = max(0.20, self._smooth_lvl) if self._mode == "user" else 0.36
            bh = 4.0 + (11.5 * amp * wave)
            p.drawRoundedRect(QRectF(18.0 + offset - 1.4, cy - bh * 0.5, 2.8, bh), 1.4, 1.4)

        if self._interactive:
            grip_pen = QPen(QColor(255, 255, 255, 95), 1.3)
            p.setPen(grip_pen)
            p.drawLine(int(w - 12), int(h - 4), int(w - 4), int(h - 12))
            p.drawLine(int(w - 8), int(h - 4), int(w - 4), int(h - 8))


def _build_skydive_cloud_path(cx: float, cy: float, scale: float) -> QPainterPath:
    """Exact 7-lobe scalloped Skydive cloud silhouette."""
    path = QPainterPath()
    path.addEllipse(QPointF(cx, cy), 17.5 * scale, 17.0 * scale)
    lobes = [
        (-95,  13.2, 11.4),
        (-36,  13.5, 10.6),
        ( 16,  13.6, 10.8),
        ( 70,  13.4, 10.4),
        (128,  13.4, 10.8),
        (182,  13.6, 10.5),
        (232,  13.0, 10.4),
    ]
    for deg, dist, rad in lobes:
        rad_a = math.radians(deg)
        lx = cx + math.cos(rad_a) * dist * scale
        ly = cy + math.sin(rad_a) * dist * scale
        lobe = QPainterPath()
        lobe.addEllipse(QPointF(lx, ly), rad * scale, rad * scale)
        path = path.united(lobe)
    return path


def _build_rounded_inner_cursor(cx: float, cy: float, scale: float) -> QPainterPath:
    """Exact chunky, softly-rounded Skydive pointer arrowhead pointing up-left."""
    pts = [
        (cx - 8.2 * scale, cy - 7.8 * scale),
        (cx + 9.4 * scale, cy - 1.8 * scale),
        (cx + 2.4 * scale, cy + 2.2 * scale),
        (cx - 2.0 * scale, cy + 9.6 * scale),
    ]
    p = QPainterPath()
    n = len(pts)
    corner_t = [0.28, 0.30, 0.24, 0.30]
    for i in range(n):
        p_prev = pts[(i - 1) % n]
        p_cur = pts[i]
        p_next = pts[(i + 1) % n]
        t = corner_t[i]
        sx = p_cur[0] + (p_prev[0] - p_cur[0]) * t
        sy = p_cur[1] + (p_prev[1] - p_cur[1]) * t
        ex = p_cur[0] + (p_next[0] - p_cur[0]) * t
        ey = p_cur[1] + (p_next[1] - p_cur[1]) * t
        if i == 0:
            p.moveTo(sx, sy)
        else:
            p.lineTo(sx, sy)
        p.quadTo(p_cur[0], p_cur[1], ex, ey)
    p.closeSubpath()
    return p


def _draw_skydive_logo(p: QPainter, cx: float, cy: float, scale: float, state: str = "idle", phase: float = 0.0, level: float = 0.0):
    """Refined glassmorphic HyperDive cloud badge — subtle tight rim, deep liquid-jewel core, and beveled obsidian cursor."""
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = scale * (0.98 + math.sin(phase * 0.7) * 0.014 + level * 0.042)
    cloud = _build_skydive_cloud_path(cx, cy, s)

    palettes = {
        "idle": (QColor("#67e8f9"), QColor("#2563eb"), QColor("#312e81")),
        "connecting": (QColor("#fde68a"), QColor("#f59e0b"), QColor("#92400e")),
        "listening": (QColor("#5eead4"), QColor("#0ea5e9"), QColor("#3730a3")),
        "speaking": (QColor("#e9d5ff"), QColor("#6366f1"), QColor("#312e81")),
        "acting": (QColor("#6ee7b7"), QColor("#06b6d4"), QColor("#1d4ed8")),
        "error": (QColor("#fca5a5"), QColor("#ef4444"), QColor("#7f1d1d")),
    }
    c_hi, c_mid, c_deep = palettes.get(state, palettes["idle"])

    # Soft grounded drop shadow
    p.save()
    p.translate(0.0, 1.8 * scale)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(4, 12, 28, 52)))
    p.drawPath(cloud)
    p.restore()

    # Toned-down tight ambient rim (no blown-out corner bloom)
    rim_col = QColor(c_hi)
    rim_col.setAlpha(34 if state == "idle" else 56)
    p.setPen(QPen(rim_col, 2.8 * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(cloud)

    # Liquid-jewel clipped interior
    p.save()
    p.setClipPath(cloud)
    p.fillPath(cloud, QBrush(QColor(15, 23, 42)))

    dx = math.cos(phase * 0.75) * 2.0 * s
    dy = math.sin(phase * 0.65) * 1.8 * s

    g1 = QRadialGradient(QPointF(cx - 4.5 * s + dx, cy - 6.5 * s + dy), 26.0 * s)
    g1.setColorAt(0.0, c_hi)
    g1.setColorAt(0.48, c_mid)
    g1.setColorAt(0.92, c_deep)
    g1.setColorAt(1.0, QColor(12, 18, 36, 255))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(g1))
    p.drawPath(cloud)

    g2 = QRadialGradient(QPointF(cx + 8.0 * s - dx * 0.6, cy + 9.0 * s), 15.5 * s)
    c_res = QColor(c_hi)
    c_res.setAlpha(95)
    g2.setColorAt(0.0, c_res)
    g2.setColorAt(0.6, QColor(c_mid.red(), c_mid.green(), c_mid.blue(), 45))
    g2.setColorAt(1.0, QColor(c_deep.red(), c_deep.green(), c_deep.blue(), 0))
    p.setBrush(QBrush(g2))
    p.drawPath(cloud)

    # Crisp top-left glass specular sheen
    sheen = QRadialGradient(QPointF(cx - 3.0 * s, cy - 12.0 * s), 16.0 * s)
    sheen.setColorAt(0.0, QColor(255, 255, 255, 115))
    sheen.setColorAt(0.55, QColor(255, 255, 255, 26))
    sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
    p.setBrush(QBrush(sheen))
    p.drawPath(cloud)

    # Delicate inner frost stroke
    p.setPen(QPen(QColor(255, 255, 255, 110), 1.6 * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(cloud)
    p.restore()

    # Hairline outer crisp edge
    p.setPen(QPen(QColor(255, 255, 255, 210), 1.35 * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(cloud)

    # Sculpted obsidian cursor with micro-bevel highlight
    cur = _build_rounded_inner_cursor(cx, cy, s)
    p.save()
    p.translate(0.0, 1.1 * s)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(4, 10, 24, 95)))
    p.drawPath(cur)
    p.restore()

    cg = QLinearGradient(QPointF(cx - 8.0 * s, cy - 8.0 * s), QPointF(cx + 8.0 * s, cy + 9.0 * s))
    cg.setColorAt(0.0, QColor("#1f2937"))
    cg.setColorAt(0.45, QColor("#0b0f19"))
    cg.setColorAt(1.0, QColor("#03050a"))
    p.setPen(QPen(QColor(255, 255, 255, 88), 0.85 * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(QBrush(cg))
    p.drawPath(cur)


def _make_app_icon() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    _draw_skydive_logo(p, 32.0, 32.0, 1.05, state="idle")
    p.end()
    return QIcon(pm)


class SkydiveSettingsDrawer(QWidget):
    """Sleek, practical, appealing settings card that slides out smoothly beside the stationary logo."""

    def __init__(self, logo_win: "HyperDiveLogoWindow"):
        super().__init__()
        self._logo = logo_win
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setWindowTitle("HyperDive Settings")

        self._full_w = 544
        self._full_h = 174
        self._progress = 0.0
        self._anim_start_p = 0.0
        self._anim_target_p = 0.0
        self._anim_start_ts = 0.0
        self._anim_dur = 0.42

        self._build_ui()

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(16)
        self._anim_timer.timeout.connect(self._tick_anim)
        self._anim_timer.start()

    def _build_ui(self):
        self.setStyleSheet("""
            QLabel#BrandLbl {
                color: #ffffff; font-size: 13px; font-weight: 700; letter-spacing: 0.2px; background: transparent;
            }
            QLabel#StatusBadge {
                color: #94a3b8; font-size: 10.5px; font-weight: 600;
                background: rgba(255, 255, 255, 10); border-radius: 8px; padding: 2px 7px;
            }
            QPushButton.chip {
                background: rgba(255, 255, 255, 12);
                color: #d1d5db;
                border: 1px solid rgba(255, 255, 255, 18);
                border-radius: 10px;
                padding: 5px 6px;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton.chip:hover {
                background: rgba(255, 255, 255, 24);
                color: #ffffff;
                border: 1px solid rgba(56, 189, 248, 130);
            }
            QPushButton.chip[on="true"] {
                background: rgba(56, 189, 248, 36);
                color: #e0f2fe;
                border: 1px solid rgba(56, 189, 248, 140);
            }
            QPushButton.chip[danger="true"] {
                background: rgba(239, 68, 68, 45);
                color: #fecaca;
                border: 1px solid rgba(239, 68, 68, 150);
            }
            QPushButton#PowerStart {
                background: #ffffff; color: #090b10;
                border: none; border-radius: 10px; padding: 4px 12px;
                font-size: 11px; font-weight: 800;
            }
            QPushButton#PowerStart:hover { background: #38bdf8; color: #090b10; }
            QPushButton#PowerStop {
                background: #ef4444; color: #ffffff;
                border: none; border-radius: 10px; padding: 4px 12px;
                font-size: 11px; font-weight: 800;
            }
            QPushButton#PowerStop:hover { background: #dc2626; }
            QPushButton#HideBtn {
                background: rgba(255, 255, 255, 10); color: #94a3b8;
                border: none; border-radius: 10px; font-size: 11px; font-weight: 700;
            }
            QPushButton#HideBtn:hover { background: rgba(255, 255, 255, 26); color: #ffffff; }
            QFrame#PromptBox {
                background: rgba(255, 255, 255, 11);
                border: 1px solid rgba(255, 255, 255, 24);
                border-radius: 14px;
            }
            QLineEdit#PromptInput {
                background: transparent; color: #ffffff; border: none;
                padding: 4px 6px; font-size: 12px;
            }
            QPushButton#SendArrow {
                background: #ffffff; color: #090b10;
                border: none; border-radius: 11px; font-size: 12px; font-weight: 900;
            }
            QPushButton#SendArrow:hover { background: #38bdf8; }
        """)

        self.card = QWidget(self)
        self.card.setFixedSize(self._full_w, self._full_h)
        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(9)

        r1 = QHBoxLayout()
        r1.setSpacing(7)
        self.dot = QLabel("\u25cf")
        self.dot.setStyleSheet("color: #64748b; font-size: 10px; background: transparent;")
        r1.addWidget(self.dot)

        lbl = QLabel("HyperDive")
        lbl.setObjectName("BrandLbl")
        r1.addWidget(lbl)

        self.lbl_state = QLabel("Idle")
        self.lbl_state.setObjectName("StatusBadge")
        r1.addWidget(self.lbl_state)
        r1.addStretch(1)

        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.setProperty("class", "chip")
        self.btn_cancel.setProperty("danger", "true")
        self.btn_cancel.clicked.connect(self._logo.cancel_bg_task)
        self.btn_cancel.setVisible(False)
        r1.addWidget(self.btn_cancel)

        self.btn_main = QPushButton("Start")
        self.btn_main.setObjectName("PowerStart")
        self.btn_main.clicked.connect(self._logo.toggle_live)
        r1.addWidget(self.btn_main)

        self.btn_hide = QPushButton("\u2715")
        self.btn_hide.setObjectName("HideBtn")
        self.btn_hide.setFixedSize(22, 22)
        self.btn_hide.clicked.connect(self._logo.hide_all)
        r1.addWidget(self.btn_hide)
        lay.addLayout(r1)
        self.telemetry = QLabel("Local · Ready")
        self.telemetry.setObjectName("StatusBadge")
        self.telemetry.setTextFormat(Qt.TextFormat.PlainText)
        self.telemetry.setStyleSheet("color: #a5f3fc; background: rgba(34, 211, 238, 22);")
        lay.addWidget(self.telemetry, 0, Qt.AlignmentFlag.AlignLeft)
        self._last_sample = None

        r2 = QHBoxLayout()
        r2.setSpacing(4)

        self.btn_mic = QPushButton("Mic")
        self.btn_mic.setProperty("class", "chip")
        self.btn_mic.setProperty("on", "true")
        self.btn_mic.clicked.connect(self._logo.toggle_mute)
        r2.addWidget(self.btn_mic)

        self.btn_act = QPushButton("Act")
        self.btn_act.setProperty("class", "chip")
        self.btn_act.setProperty("on", "true")
        self.btn_act.clicked.connect(self._logo.toggle_act)
        r2.addWidget(self.btn_act)

        self.btn_echo = QPushButton("VidSafe")
        self.btn_echo.setProperty("class", "chip")
        self.btn_echo.clicked.connect(self._logo.toggle_echo)
        r2.addWidget(self.btn_echo)

        self.btn_brain = QPushButton("Auto")
        self.btn_brain.setToolTip("Thinking depth: Auto / Fast / Deep")
        self.btn_brain.setProperty("class", "chip")
        self.btn_brain.setProperty("on", "true")
        self.btn_brain.clicked.connect(self._logo.cycle_brain_mode)
        r2.addWidget(self.btn_brain)

        self.btn_speed = QPushButton(SPEED_CTRL.label())
        self.btn_speed.setProperty("class", "chip")
        self.btn_speed.setProperty("on", "true" if SPEED_CTRL.is_fast() else "false")
        self.btn_speed.setToolTip("Cycle Speed Mode: ⚡ Fast (HyperBlitz) / ⚖️ Balanced / 🎯 Precision")
        self.btn_speed.clicked.connect(self._logo.toggle_speed_mode)
        r2.addWidget(self.btn_speed)

        self.btn_cursor_mode = QPushButton(CURSOR_CTRL.label())
        self.btn_cursor_mode.setProperty("class", "chip")
        self.btn_cursor_mode.setProperty("on", "true" if CURSOR_CTRL.is_purecursor() else "false")
        self.btn_cursor_mode.setToolTip("Toggle Cursor Mode: ⚙️ Default (Normal Hybrid) / ✨ Pure30Hz (30Hz Live Hover-Lock)")
        self.btn_cursor_mode.clicked.connect(self._logo.toggle_cursor_mode)
        r2.addWidget(self.btn_cursor_mode)

        self.btn_cdp_mode = QPushButton(CDP_CTRL.label())
        self.btn_cdp_mode.setProperty("class", "chip")
        self.btn_cdp_mode.setProperty("on", "true" if CDP_CTRL.is_cdp() else "false")
        self.btn_cdp_mode.setToolTip("Toggle Browser Mode: 🌐 Def (Normal Signed-In Browser) / 🔌 CDP (Local CDP 127.0.0.1:9222)")
        self.btn_cdp_mode.clicked.connect(self._logo.toggle_cdp_mode)
        r2.addWidget(self.btn_cdp_mode)

        self.btn_rewind = QPushButton("\u21a9 Rewind")
        self.btn_rewind.setToolTip("Undo last action & return to previous window")
        self.btn_rewind.setProperty("class", "chip")
        self.btn_rewind.clicked.connect(self._logo.trigger_rewind)
        r2.addWidget(self.btn_rewind)

        self.btn_ptt = QPushButton("Hold")
        self.btn_ptt.setProperty("class", "chip")
        self.btn_ptt.setProperty("on", "true")
        self.btn_ptt.pressed.connect(self._logo._ptt_down)
        self.btn_ptt.released.connect(self._logo._ptt_up)
        self.btn_ptt.setVisible(False)
        r2.addWidget(self.btn_ptt)
        lay.addLayout(r2)

        box = QFrame()
        box.setObjectName("PromptBox")
        bl = QHBoxLayout(box)
        bl.setContentsMargins(10, 4, 5, 4)
        bl.setSpacing(6)

        self.txt_cmd = QLineEdit()
        self.txt_cmd.setObjectName("PromptInput")
        self.txt_cmd.setPlaceholderText("Type a command or just talk...")
        self.txt_cmd.returnPressed.connect(self._logo.send_typed_command)
        bl.addWidget(self.txt_cmd, 1)

        self.btn_send = QPushButton("\u2191")
        self.btn_send.setObjectName("SendArrow")
        self.btn_send.setFixedSize(22, 22)
        self.btn_send.clicked.connect(self._logo.send_typed_command)
        bl.addWidget(self.btn_send)
        lay.addWidget(box)

        for b in (self.btn_main, self.btn_cancel, self.btn_hide, self.btn_mic, self.btn_act, self.btn_echo, self.btn_brain, self.btn_rewind, self.btn_ptt, self.btn_send):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self.resize(1, self._full_h)
        self.setWindowOpacity(0.0)

    def refresh_telemetry(self):
        sample = ROUTER.telemetry
        if self._last_sample == sample:
            return
        self._last_sample = sample
        lane, model, ms = sample
        if model:
            labels = {"gpt-6.3-astra": "Astra 6.3", "gpt-6.2-sol": "Sol 6.2",
                      "gpt-6.1-terra": "Terra 6.1", "gemini-3.5-flash-lite": "Flash Lite 3.5",
                      "gemini-3.8-flash": "Flash 3.8", "gemini-helium": "Helium",
                      "deepseek/deepseek-v4.1-flash-1214": "DeepSeek Flash"}
            self.telemetry.setText(f"{lane} · {labels.get(model, model)} · {ms:.0f}ms")
            self.telemetry.setToolTip(model)

    def repolish(self, w: QWidget):
        w.style().unpolish(w)
        w.style().polish(w)

    def slide_open(self):
        if self._anim_target_p == 1.0:
            return
        self._anim_start_p = self._progress
        self._anim_target_p = 1.0
        self._anim_start_ts = time.monotonic()
        self._anim_dur = 0.42
        if not self.isVisible():
            self._position_and_clip()
            self.show()
        if self._logo.caption.isVisible():
            self._logo.caption.position_below(self._logo)

    def slide_close(self):
        if self._anim_target_p == 0.0:
            return
        self._anim_start_p = self._progress
        self._anim_target_p = 0.0
        self._anim_start_ts = time.monotonic()
        self._anim_dur = 0.34

    def _tick_anim(self):
        if self._progress == self._anim_target_p:
            return
        elapsed = time.monotonic() - self._anim_start_ts
        t = max(0.0, min(1.0, elapsed / max(0.05, self._anim_dur)))
        ease = (1.0 - (1.0 - t) ** 3) if self._anim_target_p > self._anim_start_p else (t * t * (3.0 - 2.0 * t))
        self._progress = self._anim_start_p + (self._anim_target_p - self._anim_start_p) * ease
        if t >= 1.0:
            self._progress = self._anim_target_p
        self._position_and_clip()
        if self._progress <= 0.005 and self._anim_target_p == 0.0:
            self.hide()
            if self._logo.caption.isVisible():
                self._logo.caption.position_below(self._logo)

    def _position_and_clip(self):
        lg = self._logo.frameGeometry()
        scr = (QApplication.screenAt(lg.center()) or QApplication.primaryScreen()).availableGeometry()
        open_right = (lg.right() + 12 + self._full_w) <= scr.right()

        vis_w = max(1, int(round(self._full_w * self._progress)))
        self.setFixedSize(vis_w, self._full_h)
        y = max(scr.top() + 8, min(scr.bottom() - self._full_h - 8, lg.center().y() - self._full_h // 2))

        if open_right:
            x = lg.right() + 10
            self.card.move(vis_w - self._full_w, 0)
        else:
            x = lg.left() - 10 - vis_w
            self.card.move(0, 0)

        x = max(scr.left(), min(x, scr.right() + 1 - vis_w))
        self.move(x, y)
        self.setWindowOpacity(min(1.0, self._progress * 1.4))
        self.update()

    def sync_to_logo(self):
        if self.isVisible():
            self._position_and_clip()

    def paintEvent(self, _):
        if self._progress <= 0.01:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)

        bg = QLinearGradient(0, 0, 0, self.height())
        bg.setColorAt(0.0, QColor(17, 20, 29, 244))
        bg.setColorAt(1.0, QColor(8, 10, 15, 248))
        p.setBrush(QBrush(bg))
        p.setPen(QPen(QColor(255, 255, 255, 34), 1.1))
        p.drawRoundedRect(r, 18.0, 18.0)


class HyperDiveLogoWindow(QWidget):
    """Stationary Skydive Cloud Badge (with Black Cursor Inside). Never shifts when settings open!"""

    def __init__(self, auto_start: bool = False):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle("HyperDive Live")
        self.setFixedSize(68, 68)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self.bridge = EventBridge()
        self.bridge.evt.connect(self._on_engine_event)

        self.pulse = SubtleClickPulse()
        self.bridge.click_ring.connect(self.pulse.flash)
        self.markers = ScreenMarkerOverlay()
        self.bridge.markers_update.connect(self.markers.set_markers)
        self.caption = BottomSpeechCloud(
            on_user_send=self._send_hud_inline,
            on_clear_markers=lambda: HUD_BUS.clear_markers(),
        )
        self.bridge.hud_update.connect(lambda st: self.caption.apply_hud_state(st, self))
        HUD_BUS.register_hud_listener(lambda st: self.bridge.hud_update.emit(st))
        HUD_BUS.register_marker_listener(lambda mks: self.bridge.markers_update.emit(mks))
        SPEED_CTRL.register_listener(lambda _m: QTimer.singleShot(0, self._refresh_speed_btn))
        CURSOR_CTRL.register_listener(lambda _m: QTimer.singleShot(0, self._refresh_cursor_mode_btn))
        CDP_CTRL.register_listener(lambda _m: QTimer.singleShot(0, self._refresh_cdp_mode_btn))
        self.drawer = SkydiveSettingsDrawer(self)

        self.session: hv.SkydiveVoiceSession | None = None
        self.live_active = False
        self._local_cancel = threading.Event()
        self._typed_busy = False
        self._local_tools = None
        self._toggling = False
        self._brain_modes = ["Auto", "Fast", "Deep"]
        self._brain_idx = 0

        self._press_pos: QPoint | None = None
        self._drag_offset: QPoint | None = None
        self._dragged = False

        self._phase = 0.0
        self._state = "idle"
        self._level = 0.0
        self._smooth_level = 0.0

        self._user_buf = ""
        self._ai_buf = ""
        self._last_user_ts = 0.0
        self._hover_outside_since = 0.0

        self._anim = QTimer(self)
        self._anim.setInterval(24)
        self._anim.timeout.connect(self._tick_logo)
        self._anim.start()

        self._hover_poll = QTimer(self)
        self._hover_poll.setInterval(80)
        self._hover_poll.timeout.connect(self._poll_hover)
        self._hover_poll.start()

        self._position_top_center()
        self._setup_tray()
        QTimer.singleShot(200, lambda: self.pulse.set_always_visible(CURSOR_CTRL.is_purecursor(), self))
        if auto_start:
            QTimer.singleShot(250, self.toggle_live)

    def _position_top_center(self):
        geo = QApplication.primaryScreen().availableGeometry()
        self.move(geo.x() + (geo.width() - self.width()) // 2, geo.y() + 18)

    def _poll_hover(self):
        if not self.isVisible():
            return
        pt = QCursor.pos()
        in_logo = self.frameGeometry().adjusted(-4, -4, 4, 4).contains(pt)
        in_drawer = False
        if self.drawer.isVisible():
            self.drawer.refresh_telemetry()
            dg = self.drawer.frameGeometry()
            in_drawer = dg.adjusted(-7, -4, 7, 4).contains(pt)

        if in_logo or in_drawer:
            self._hover_outside_since = 0.0
            self.drawer.slide_open()
        else:
            if self.drawer.isVisible() or self.drawer._anim_target_p > 0.0:
                now = time.monotonic()
                if self._hover_outside_since == 0.0:
                    self._hover_outside_since = now
                elif (now - self._hover_outside_since) >= 0.36:
                    self.drawer.txt_cmd.clearFocus()
                    self.drawer.slide_close()

    def _setup_tray(self):
        self.tray = QSystemTrayIcon(_make_app_icon(), self)
        menu = QMenu(self)
        a_show = QAction("Show / Hide HyperDive", self)
        a_show.triggered.connect(lambda: self.hide_all() if self.isVisible() else (self.show(), self.raise_()))
        a_live = QAction("Start / Stop Live", self)
        a_live.triggered.connect(self.toggle_live)
        a_dash = QAction("Open Telemetry Dashboard (127.0.0.1:8765)", self)
        a_dash.triggered.connect(self._open_telemetry_dashboard)
        a_copy = QAction("Copy Full Debug Report for Gemini", self)
        a_copy.triggered.connect(self._copy_telemetry_report)
        a_quit = QAction("Quit HyperDive", self)
        a_quit.triggered.connect(self._quit_all)
        menu.addAction(a_show)
        menu.addAction(a_live)
        menu.addSeparator()
        menu.addAction(a_dash)
        menu.addAction(a_copy)
        menu.addSeparator()
        menu.addAction(a_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda r: self.show() if r == QSystemTrayIcon.ActivationReason.Trigger else None)
        self.tray.show()


    def _open_telemetry_dashboard(self):
        url = TELEMETRY.url or TELEMETRY.start_server()
        _hd_boot.open_app_or_url(url)

    def _copy_telemetry_report(self):
        txt = TELEMETRY.format_report(limit=100)
        _hd_boot.clipboard_op("set", txt)
        self.caption.set_live_content("action", "Copied full debug report to clipboard!", 0.25)
        self.caption.position_below(self)

    def _send_hud_inline(self, text: str):
        if text and text.strip():
            self.drawer.txt_cmd.setText(text.strip())
            self.send_typed_command()

    def hide_all(self):
        self.drawer._progress = self.drawer._anim_target_p = 0.0
        self.drawer.hide()
        self.caption.hide()
        self.markers.hide()
        self.hide()

    def _quit_all(self):
        self._local_cancel.set()
        LIVE_WATCHER.stop()
        TELEMETRY.stop_server()
        if self.session:
            self.session.stop()
        self.pulse.hide()
        self.markers.hide()
        self.drawer.hide()
        self.caption.hide()
        self.tray.hide()
        QApplication.quit()

    def _tick_logo(self):
        speed = 0.048 if self._state == "idle" else (0.13 if self._state in ("speaking", "acting") else 0.085)
        self._phase += speed + self._smooth_level * 0.07
        self._smooth_level += (self._level - self._smooth_level) * 0.24
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        _draw_skydive_logo(p, self.width() * 0.5, self.height() * 0.5, 1.05, self._state, self._phase, self._smooth_level)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self._press_pos = ev.globalPosition().toPoint()
            self._drag_offset = self._press_pos - self.frameGeometry().topLeft()
            self._dragged = False

    def mouseMoveEvent(self, ev):
        if self._drag_offset is not None and (ev.buttons() & Qt.MouseButton.LeftButton):
            cur = ev.globalPosition().toPoint()
            if self._press_pos is not None and (cur - self._press_pos).manhattanLength() > 5:
                self._dragged = True
            if self._dragged:
                self.move(cur - self._drag_offset)
                self.drawer.sync_to_logo()
                if self.caption.isVisible():
                    self.caption.position_below(self)

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton and not self._dragged:
            self.toggle_live()
        self._press_pos = None
        self._drag_offset = None

    def _set_stopped_ui(self):
        self.live_active, self.session = False, None
        self._state = "idle"
        self._level = 0.0
        d = self.drawer
        d.btn_cancel.setVisible(False)
        d.btn_ptt.setVisible(False)
        d.btn_rewind.setText("\u21a9 Rewind")
        d.btn_main.setText("Start")
        d.btn_main.setObjectName("PowerStart")
        d.repolish(d.btn_main)
        d.lbl_state.setText("Idle")
        d.dot.setStyleSheet("color: #64748b; font-size: 10px; background: transparent;")
        self.caption.set_pinned_live(False)

    def toggle_live(self):
        if self._toggling:
            return
        self._toggling = True
        try:
            d = self.drawer
            if not self.live_active:
                self.live_active, self._user_buf, self._ai_buf = True, "", ""
                self._state = "connecting"
                d.btn_main.setText("Stop")
                d.btn_main.setObjectName("PowerStop")
                d.repolish(d.btn_main)
                d.lbl_state.setText("Connecting")
                d.dot.setStyleSheet("color: #f59e0b; font-size: 10px; background: transparent;")
                self.caption.set_pinned_live(True, "Connecting...")
                self.caption.set_live_content("user", "Connecting...", 0.20)
                self.caption.position_below(self)
                self.session = hv.SkydiveVoiceSession(
                    model="gemini-4-live",
                    on_event=lambda e, data: self.bridge.evt.emit(e, data),
                    on_visual_point=lambda x, y, k: self.bridge.click_ring.emit(x, y, k),
                )
                self.pulse.set_session_active(True)
                self.session.start()
            else:
                sess = self.session
                self.session, self.live_active = None, False
                self.pulse.set_session_active(False)
                if sess:
                    sess.stop()
                self._set_stopped_ui()
        finally:
            self._toggling = False

    def cancel_bg_task(self):
        self._local_cancel.set()
        if self.session:
            self.session.cancel_tasks()

    def trigger_rewind(self):
        if self.session and self.live_active:
            self.session.send_text("Rewind the last action using hyperdive_rewind")
        else:
            def _rw():
                scr = _hd_boot.FastScreenEngine(ruler_overlay=False)
                act = _hd_boot.LinuxFastActuator(scr)
                _hd_boot.ACTION_LEDGER.rewind(act, steps=1)
            threading.Thread(target=_rw, daemon=True).start()
        self.caption.set_live_content("action", "Rewinding last step...", 0.25)
        self.caption.position_below(self)

    def toggle_speed_mode(self):
        SPEED_CTRL.cycle()
        self._refresh_speed_btn()

    def _refresh_speed_btn(self):
        self.drawer.btn_speed.setText(SPEED_CTRL.label())
        self.drawer.btn_speed.setProperty("on", "true" if SPEED_CTRL.is_fast() else "false")
        self.drawer.btn_speed.style().unpolish(self.drawer.btn_speed)
        self.drawer.btn_speed.style().polish(self.drawer.btn_speed)

    def toggle_cursor_mode(self):
        CURSOR_CTRL.cycle()
        self._refresh_cursor_mode_btn()

    def _refresh_cursor_mode_btn(self):
        is_pc = CURSOR_CTRL.is_purecursor()
        self.drawer.btn_cursor_mode.setText(CURSOR_CTRL.label())
        self.drawer.btn_cursor_mode.setProperty("on", "true" if is_pc else "false")
        self.drawer.btn_cursor_mode.style().unpolish(self.drawer.btn_cursor_mode)
        self.drawer.btn_cursor_mode.style().polish(self.drawer.btn_cursor_mode)
        self.pulse.set_always_visible(is_pc, self)

    def toggle_cdp_mode(self):
        res = CDP_CTRL.cycle()
        self._refresh_cdp_mode_btn()
        self.caption.set_live_content("action", res.get("summary") or CDP_CTRL.label(), 0.25)
        self.caption.position_below(self)

    def _refresh_cdp_mode_btn(self):
        is_cdp = CDP_CTRL.is_cdp()
        self.drawer.btn_cdp_mode.setText(CDP_CTRL.label())
        self.drawer.btn_cdp_mode.setProperty("on", "true" if is_cdp else "false")
        self.drawer.btn_cdp_mode.style().unpolish(self.drawer.btn_cdp_mode)
        self.drawer.btn_cdp_mode.style().polish(self.drawer.btn_cdp_mode)

    def cycle_brain_mode(self):
        self._brain_idx = (self._brain_idx + 1) % len(self._brain_modes)
        mode = self._brain_modes[self._brain_idx]
        os.environ["HYPERDIVE_THINK_MODE"] = mode.upper()
        self.drawer.btn_brain.setText(mode)

    def _ptt_down(self):
        if self.session:
            self.session.ptt_pressed = True
            self.drawer.btn_ptt.setText("Talk")

    def _ptt_up(self):
        if self.session:
            self.session.ptt_pressed = False
            self.drawer.btn_ptt.setText("Hold")

    def toggle_mute(self):
        if not self.session:
            return
        self.session.muted = not self.session.muted
        b = self.drawer.btn_mic
        b.setText("Muted" if self.session.muted else "Mic")
        b.setProperty("on", "false" if self.session.muted else "true")
        b.setProperty("danger", "true" if self.session.muted else "false")
        self.drawer.repolish(b)
        if self.live_active:
            self.caption.set_pinned_live(True, "Muted" if self.session.muted else "Listening...")
            self.caption.position_below(self)

    def toggle_act(self):
        if not self.session:
            return
        b = self.drawer.btn_act
        if self.session.allow_act:
            self._local_cancel.set()
            self.session.allow_act = False
            self.session.cancel_tasks()
            b.setText("Watch")
            b.setProperty("on", "false")
        else:
            self.session.resume_act()
            b.setText("Act")
            b.setProperty("on", "true")
        self.drawer.repolish(b)

    def toggle_echo(self):
        if not self.session:
            return
        order = ["vidsafe", "headphones", "ptt"]
        nxt = order[(order.index(self.session.audio_mode) + 1) % len(order)]
        self.session.audio_mode = nxt
        self.drawer.btn_echo.setText({"vidsafe": "VidSafe", "headphones": "Hdph", "ptt": "PTT"}[nxt])
        self.drawer.btn_ptt.setVisible(nxt == "ptt" and self.live_active)
        self.drawer.btn_rewind.setText("Rewind" if nxt == "ptt" else "\u21a9 Rewind")

    def send_typed_command(self):
        txt = self.drawer.txt_cmd.text().strip()
        if not txt or self._typed_busy or self._state == "acting":
            return
        self.drawer.txt_cmd.clear()
        self.drawer.txt_cmd.clearFocus()
        self._user_buf = txt
        self.caption.set_live_content("user", txt, 0.35)
        self.caption.position_below(self)
        self._typed_busy = True
        self._local_cancel.clear()

        def route():
            try:
                plan = _hd_boot.local_plan(txt)
                if self.session and not self.session.allow_act:
                    self.bridge.evt.emit("typed_live", {"text": txt})
                    return
                if not plan:
                    if not self.live_active and _hd_boot.actions.is_multi_step_goal(txt):
                        plan = ("hyperdive_autopilot", {"goal": txt})
                    else:
                        self.bridge.evt.emit("typed_live", {"text": txt})
                        return
                if self._local_cancel.is_set():
                    return
                self.bridge.evt.emit("bg_task", {"active": True, "text": "Running locally…"})
                if self._local_tools is None:
                    screen = _hd_boot.FastScreenEngine(ruler_overlay=False)
                    self._local_tools = (screen, _hd_boot.LinuxFastActuator(screen), _hd_boot.PrecisionGrounder())
                result = _hd_boot.execute_tool_call(
                    *self._local_tools, *plan, self._local_cancel, on_visual_point=self.bridge.click_ring.emit,
                    include_frame=False)
                done = result.get("summary") or ", ".join(result.get("executed") or [])
                if not result.get("ok"):
                    done = result.get("error") or "Command cancelled"
                ms = result.get("total_ms", 0)
                tier = result.get("tier") or result.get("shortcut") or "local"
                self.bridge.evt.emit("action", {"text": f"{done} · {ms:.0f} ms", "tier": tier, "ms": ms})
            except Exception as exc:
                self.bridge.evt.emit("action", {"text": str(exc)})
            finally:
                self.bridge.evt.emit("typed_done", {})
        threading.Thread(target=route, name="hyperdive-typed", daemon=True).start()

    def _on_engine_event(self, evt: str, data: dict):
        d = self.drawer
        if evt == "typed_live":
            if not self._local_cancel.is_set():
                if not self.live_active:
                    self.toggle_live()
                if self.session:
                    self.session.send_text(data["text"])
        elif evt == "typed_done":
            self._typed_busy = False
            if self._state == "acting":
                self._on_engine_event("bg_task", {"active": False})
                if not self.live_active:
                    self._set_stopped_ui()
        elif evt == "mic_level":
            lvl = float(data.get("level", 0.0))
            self._level = lvl
            self.caption._mic_level = max(self.caption._mic_level * 0.4, lvl)
            if data.get("speaking"):
                now = time.monotonic()
                if (now - self._last_user_ts) > 2.6:
                    self._user_buf = ""
                self.caption.pulse_speaking(lvl)
                self.caption.position_below(self)
        elif evt == "state":
            st = data.get("state", "idle")
            self._state = st
            dot_col = {"connecting": "#f59e0b", "listening": "#22c55e", "speaking": "#a78bfa", "acting": "#34d399", "idle": "#64748b"}.get(st, "#64748b")
            d.dot.setStyleSheet(f"color: {dot_col}; font-size: 10px; background: transparent;")
            d.lbl_state.setText(st.capitalize())
            if st == "idle":
                self._set_stopped_ui()
            elif self.live_active:
                hint = "Muted" if (self.session and self.session.muted) else ("Speaking..." if st == "speaking" else ("Acting..." if st == "acting" else "Listening..."))
                self.caption.set_pinned_live(True, hint)
                self.caption.position_below(self)
        elif evt == "bg_task":
            try:
                if data.get("active"):
                    if not hasattr(self, "_bg_watchdog_timer"):
                        from PyQt6.QtCore import QTimer as _QT
                        self._bg_watchdog_timer = _QT(self)
                        self._bg_watchdog_timer.setSingleShot(True)
                        self._bg_watchdog_timer.timeout.connect(lambda: self._on_engine_event("bg_task", {"active": False, "text": ""}))
                    self._bg_watchdog_timer.start(8500)
                elif hasattr(self, "_bg_watchdog_timer"):
                    self._bg_watchdog_timer.stop()
            except Exception:
                pass
            active = bool(data.get("active"))
            d.btn_cancel.setVisible(active)
            if active:
                self._state = "acting"
                d.lbl_state.setText("Acting")
                d.dot.setStyleSheet("color: #34d399; font-size: 10px; background: transparent;")
                self.caption.set_live_content("action", str(data.get("text", "")), 0.25)
                self.caption.position_below(self)
            elif self.live_active:
                self._state = "listening"
                d.lbl_state.setText("Listening")
                d.dot.setStyleSheet("color: #22c55e; font-size: 10px; background: transparent;")
                try:
                    self.caption.set_pinned_live(True, "Listening...")
                except Exception:
                    pass
        elif evt == "user_text":
            chunk = str(data.get("text", ""))
            now = time.monotonic()
            if (now - self._last_user_ts) > 2.6:
                self._user_buf = ""
            self._last_user_ts = now
            self._ai_buf = ""
            self._user_buf = hv.merge_transcript(self._user_buf, chunk, max_chars=240)
            self.caption.set_live_content("user", self._user_buf, 0.55)
            self.caption.position_below(self)
        elif evt == "ai_text":
            chunk = str(data.get("text", ""))
            self._user_buf = ""
            self._ai_buf = hv.merge_transcript(self._ai_buf, chunk, max_chars=240)
            self.caption.set_live_content("ai", self._ai_buf, 0.30)
            self.caption.position_below(self)
        elif evt == "action":
            if data.get("tier"):
                d._last_sample = ROUTER.telemetry
                d.telemetry.setText(f"Action · {data['tier']} · {data['ms']:.0f} ms")
                d.telemetry.setToolTip("Desktop execution time, excluding voice and planning")
            self.caption.set_live_content("action", str(data.get("text", ""))[:160], 0.20)
            self.caption.position_below(self)
        elif evt == "error":
            self._state = "error"
            d.lbl_state.setText("Error")
            d.dot.setStyleSheet("color: #ef4444; font-size: 10px; background: transparent;")
            self.caption.set_live_content("action", f"Error: {str(data.get('message', ''))[:140]}", 0.0)
            self.caption.position_below(self)


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(_make_app_icon())
    clip_bridge = QtClipboardBridge()
    _hd_boot.register_qt_clipboard(clip_bridge.call)
    smoke = "--smoke-test" in sys.argv
    if not smoke and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
        try:
            url = TELEMETRY.start_server("127.0.0.1", int(os.environ.get("HYPERDIVE_TELEMETRY_PORT", "8765")))
            print(f"[TELEMETRY] Live dashboard & copy server -> {url}  (copy text: {url}/report)", flush=True)
        except Exception as exc:
            print(f"[TELEMETRY] Could not start server: {exc}", file=sys.stderr, flush=True)
        try:
            _w_scr = _hd_boot.FastScreenEngine(ruler_overlay=False)
            _w_g = _hd_boot.PrecisionGrounder()
            _w_g.ocr.warm_up()
            LIVE_WATCHER.start(
                _w_scr, _hd_boot.ATSPI, _w_g.ocr, _hd_boot._window,
                draw_ruler_fn=_hd_boot._draw_xy_axis_ruler,
                router=ROUTER,
                enable_ai=False,
            )
            ROUTER.warm_connections()
        except Exception as exc:
            print(f"[WATCHER] Init warning: {exc}", file=sys.stderr, flush=True)
    logo = HyperDiveLogoWindow(auto_start=("--start" in sys.argv and not smoke))
    logo.show()
    if smoke:
        # Exercise real Qt widgets and the event loop without opening a microphone or provider.
        logo._hover_poll.stop()
        logo.drawer.slide_open()
        logo._on_engine_event("user_text", {"text": "HyperDive Apex"})
        start = logo.pos()

        def check_startup():
            valid = (logo.isVisible() and logo.pos() == start and logo.drawer.isVisible()
                     and logo.drawer.width() == logo.drawer._full_w and logo.caption.isVisible()
                     and logo.session is None and not logo.grab().isNull())
            print(f"Apex smoke {app.platformName()} · {'passed' if valid else 'failed'}", flush=True)
            logo.tray.hide()
            app.exit(0 if valid else 1)

        QTimer.singleShot(800, check_startup)
    raise SystemExit(app.exec())


if __name__ == "__main__":
    main()
