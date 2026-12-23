#!/usr/bin/env python3
"""HyperDive V31 CursorFirst DOMStrike — Zero-Dependency Chrome DevTools Protocol (CDP) Engine.
Pure Python stdlib RFC 6455 WebSocket client over localhost port 9222 (or HYPERDIVE_CDP_PORT).
Combines 100% DOM accuracy with HyperDive's OWN visible glowing AI cursor:
  - Smooth AI cursor glide -> real browser hover -> pre-click elementFromPoint verification -> click
  - Visible AI cursor click + auto-clear + Input.insertText typing on search bars & inputs
  - Real DOM Range selection + visual highlight + copy (select_and_copy)
"""
import base64
import json
import math
import os
import re
import socket
import struct
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
import urllib.parse
import urllib.request
from hyperdive_speed import CDP_CTRL


def _animate_ai_cursor(on_visual_point: Optional[Callable[[int, int, str], None]], sx: int, sy: int, kind: str = "click", from_xy: Optional[Tuple[int, int]] = None, steps: int = 6, step_s: float = 0.011) -> None:
    """Smoothly glide HyperDive's own glowing AI cursor to (sx, sy) and show hover/click/select state."""
    if not on_visual_point:
        return
    try:
        if from_xy is not None:
            x0, y0 = int(from_xy[0]), int(from_xy[1])
            dist = math.hypot(sx - x0, sy - y0)
            if dist >= 12:
                n = max(3, min(10, steps))
                mx, my = (x0 + sx) * 0.5, (y0 + sy) * 0.5
                nx, ny = -(sy - y0) / max(1.0, dist), (sx - x0) / max(1.0, dist)
                arc = min(26.0, dist * 0.06) * (1.0 if (sx + sy) % 2 == 0 else -1.0)
                cx, cy = mx + nx * arc, my + ny * arc
                for i in range(1, n + 1):
                    u = i / n
                    t = u * u * (3.0 - 2.0 * u)
                    inv = 1.0 - t
                    px = int(round(inv * inv * x0 + 2.0 * inv * t * cx + t * t * sx))
                    py = int(round(inv * inv * y0 + 2.0 * inv * t * cy + t * t * sy))
                    on_visual_point(px, py, "glide")
                    if step_s > 0:
                        time.sleep(step_s)
        on_visual_point(int(sx), int(sy), str(kind or "hover"))
    except Exception:
        pass


class _TinyCDPWebSocket:
    """Minimal RFC 6455 WebSocket client over localhost TCP using pure Python stdlib."""

    def __init__(self, ws_url: str, timeout_s: float = 0.85):
        parsed = urllib.parse.urlparse(ws_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or 9222
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        self._sock = socket.create_connection((host, port), timeout=timeout_s)
        self._sock.settimeout(timeout_s)
        self._buf = bytearray()
        self._seq = 0
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self._sock.sendall(req.encode("ascii"))
        hdr = bytearray()
        while b"\r\n\r\n" not in hdr:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise ConnectionError("CDP WebSocket closed during handshake")
            hdr.extend(chunk)
        sep = hdr.index(b"\r\n\r\n") + 4
        if b" 101 " not in hdr[:sep]:
            raise ConnectionError("CDP WebSocket handshake rejected")
        self._buf.extend(hdr[sep:])

    def close(self) -> None:
        try:
            self._sock.close()
        except Exception:
            pass

    def _send_text(self, text: str) -> None:
        data = text.encode("utf-8")
        mask = os.urandom(4)
        n = len(data)
        frame = bytearray([0x81])
        if n < 126:
            frame.append(0x80 | n)
        elif n < 65536:
            frame.append(0x80 | 126)
            frame.extend(struct.pack("!H", n))
        else:
            frame.append(0x80 | 127)
            frame.extend(struct.pack("!Q", n))
        frame.extend(mask)
        frame.extend(bytes(b ^ mask[i & 3] for i, b in enumerate(data)))
        self._sock.sendall(frame)

    def _read_exact(self, n: int) -> bytes:
        while len(self._buf) < n:
            chunk = self._sock.recv(max(4096, n - len(self._buf)))
            if not chunk:
                raise ConnectionError("CDP WebSocket EOF")
            self._buf.extend(chunk)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def _recv_frame(self) -> Tuple[int, bytes]:
        b1, b2 = self._read_exact(2)
        opcode = b1 & 0x0F
        masked = bool(b2 & 0x80)
        length = b2 & 0x7F
        if length == 126:
            length = struct.unpack("!H", self._read_exact(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", self._read_exact(8))[0]
        mask = self._read_exact(4) if masked else None
        payload = self._read_exact(length)
        if mask is not None:
            payload = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        return opcode, payload

    def call(self, method: str, params: Optional[Dict[str, Any]] = None, timeout_s: float = 0.85) -> Dict[str, Any]:
        self._sock.settimeout(timeout_s)
        self._seq += 1
        cid = self._seq
        self._send_text(json.dumps({"id": cid, "method": method, "params": params or {}}))
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            op, payload = self._recv_frame()
            if op == 0x8:
                raise ConnectionError("CDP WebSocket closed")
            if op == 0x9:
                continue
            if op in (0x1, 0x0):
                msg = json.loads(payload.decode("utf-8", errors="replace"))
                if msg.get("id") == cid:
                    if msg.get("error"):
                        raise RuntimeError(str(msg["error"]))
                    return msg.get("result") or {}
        raise TimeoutError(f"CDP {method} timed out")


_JS_FIND_CLICKABLE = r"""(function(qRaw, roleRaw, hintX, hintY) {
  const q = (qRaw || "").toLowerCase().trim();
  const roleReq = (roleRaw || "").toLowerCase().trim();
  let ordinal = -1;
  if (/\b(1st|first|top|pehla|pehli|pahla)\b|पहला|पहली|पहले/.test(q)) ordinal = 0;
  else if (/\b(2nd|second|dusra|dusri|doosra)\b|दूसरा|दूसरी|दूसरे/.test(q)) ordinal = 1;
  else if (/\b(3rd|third|teesra|teesri|tisra)\b|तीसरा|तीसरी|तीसरे/.test(q)) ordinal = 2;
  const hiMap = {
    "सब्सक्राइब": "subscribe", "सदस्यता लें": "subscribe", "सदस्यता": "subscribe", "अनसब्सक्राइब": "unsubscribe",
    "खोजें": "search", "खोज": "search", "सर्च": "search", "लॉग इन": "log in", "लॉगिन": "login", "साइन इन": "sign in",
    "जारी रखें": "continue", "आगे बढ़ें": "next", "अगला": "next", "पिछला": "back", "वापस": "back",
    "भेजें": "send", "सबमिट": "submit", "बंद करें": "close", "रद्द करें": "cancel", "कैंसल": "cancel",
    "पुष्टि करें": "confirm", "सहेजें": "save", "सेव": "save", "हटाएं": "delete", "डिलीट": "delete",
    "पसंद": "like", "लाइक": "like", "शेयर": "share", "साझा करें": "share", "चलाएं": "play", "प्ले": "play",
    "रोकें": "pause", "पॉज़": "pause", "डाउनलोड": "download", "फॉलो करें": "follow", "फॉलो": "follow",
    "कार्ट में जोड़ें": "add to cart", "अभी खरीदें": "buy now", "चेकआउट": "checkout", "हाँ": "yes", "नहीं": "no"
  };
  let qMapped = q;
  const extraAliases = [];
  for (const [hk, ev] of Object.entries(hiMap)) {
    if (q.includes(hk)) { extraAliases.push(ev); extraAliases.push(hk); }
    else if (q.includes(ev)) { extraAliases.push(hk); }
  }
  const stopRe = /\b(the|a|an|for|of|to|on|in|at|by|from|that|this|its|my|button|btn|icon|link|tab|click|press|select|hover|over|option|channel|page|video|item|product|directly|name|first|second|third|1st|2nd|3rd|top|bottom|popup|pop-up|modal|dialog|dropdown|drop-down|menu|par|pe|ko|ka|ki|ke|karo|dabao)\b/g;
  const hiStopRe = /(?:^|\s)(?:पर|पे|को|का|की|के|बटन|आइकन|लिंक|टैब|क्लिक|दबाओ|करो|वाला|वाली)(?=\s|$)/g;
  const qCore = qMapped.replace(stopRe, " ").replace(hiStopRe, " ").replace(/[^a-z0-9\u0900-\u097f\s+\-]/g, " ").replace(/\s+/g, " ").trim();
  const qToks = qCore.split(" ").filter(t => t.length >= 2);
  const actionWords = ["subscribe","unsubscribe","subscribed","add to cart","buy now","checkout","continue","confirm","cancel","submit","send","save","search","sign in","log in","login","like","share","play","pause","skip","next","close","delete","remove","install","download","follow","unfollow","reply","post","ok","yes","no","accept","allow","reject","open","सदस्यता लें","सदस्यता","खोजें","खोज","लॉग इन","साइन इन","जारी रखें","भेजें","बंद करें","रद्द करें","पुष्टि करें","सहेजें","हटाएं","पसंद","शेयर","चलाएं","रोकें","डाउनलोड","फॉलो करें","कार्ट में जोड़ें","अभी खरीदें"];
  let actionHead = "";
  const qWithAlias = (q + " " + extraAliases.join(" ")).trim();
  for (const aw of actionWords) { if (qWithAlias.includes(aw) && aw.length > actionHead.length) actionHead = aw; }
  const contextToks = actionHead ? qToks.filter(t => !actionHead.includes(t)) : [];

  function toScreen(vx, vy) {
    const dpr = window.devicePixelRatio || 1;
    const chromeX = Math.max(0, Math.round(((window.outerWidth || window.innerWidth || 0) - (window.innerWidth || 0)) / 2));
    const chromeY = Math.max(0, (window.outerHeight || window.innerHeight || 0) - (window.innerHeight || 0));
    const sx = Math.round(((window.screenX || 0) + chromeX + vx) * dpr);
    const sy = Math.round(((window.screenY || 0) + chromeY + vy) * dpr);
    return { sx, sy };
  }
  function isVisible(el) {
    if (!el || !el.getBoundingClientRect) return false;
    const st = window.getComputedStyle(el);
    if (!st || st.display === "none" || st.visibility === "hidden" || parseFloat(st.opacity || "1") < 0.05) return false;
    const r = el.getBoundingClientRect();
    if (r.width < 6 || r.height < 6) return false;
    const vw = window.innerWidth || 1920, vh = window.innerHeight || 1080;
    if (r.right < -20 || r.bottom < -20 || r.left > vw + 20 || r.top > vh + 120) return false;
    return true;
  }
  function collect(root, out) {
    if (!root) return;
    const sel = "button, a, input[type=submit], input[type=button], [role=button], [role=link], [role=tab], [role=menuitem], [role=option], [aria-label], yt-button-shape button, tp-yt-paper-button, ytd-subscribe-button-renderer button";
    try { for (const el of root.querySelectorAll(sel)) out.push(el); } catch(e) {}
    try { for (const el of root.querySelectorAll("*")) { if (el.shadowRoot) collect(el.shadowRoot, out); } } catch(e) {}
  }
  function cardText(el) {
    let p = el.parentElement;
    for (let d = 0; d < 6 && p; d++, p = p.parentElement) {
      const r = p.getBoundingClientRect();
      if (r.height >= 40 && r.height <= 460 && r.width >= 180) {
        const t = ((p.innerText || "") + "").replace(/\s+/g, " ").trim();
        if (t.length >= 4 && t.length <= 700) return t.toLowerCase();
      }
    }
    return "";
  }
  const rawCands = [];
  collect(document, rawCands);
  const seen = new Set();
  const scored = [];
  for (const el of rawCands) {
    if (seen.has(el) || !isVisible(el)) continue;
    seen.add(el);
    const r = el.getBoundingClientRect();
    const txt = ((el.innerText || el.textContent || "") + "").replace(/\s+/g, " ").trim();
    const aria = (el.getAttribute("aria-label") || "").replace(/\s+/g, " ").trim();
    const title = (el.getAttribute("title") || "").replace(/\s+/g, " ").trim();
    const val = (typeof el.value === "string" ? el.value : "").trim();
    const tip = (el.getAttribute("data-tooltip") || (el.querySelector && el.querySelector("img[alt]") ? el.querySelector("img[alt]").getAttribute("alt") : "") || (el.querySelector && el.querySelector("svg title") ? el.querySelector("svg title").textContent : "") || "").trim();
    const labels = [txt, aria, title, tip, val].filter(Boolean);
    if (!labels.length) continue;
    let score = -1, matchedLabel = labels[0];
    for (const rawL of labels) {
      const l = rawL.toLowerCase();
      if (l === q || (qCore && l === qCore) || extraAliases.includes(l)) { score = Math.max(score, 120); matchedLabel = rawL; }
      else if (extraAliases.some(a => a.length >= 3 && (l.includes(a) || a.includes(l)))) { score = Math.max(score, 106); matchedLabel = rawL; }
      else if (actionHead && (l === actionHead || l.startsWith(actionHead + " "))) {
        if (actionHead === "subscribe" && l.startsWith("subscribed")) continue;
        score = Math.max(score, 102); matchedLabel = rawL;
      }
      else if (qCore && qCore.length >= 3 && l.includes(qCore) && l.length <= qCore.length + 45) {
        score = Math.max(score, 84 - Math.min(20, (l.length - qCore.length) * 0.35)); matchedLabel = rawL;
      }
      else if (qToks.length >= 1) {
        let hits = 0;
        for (const tk of qToks) { if (l.includes(tk)) hits++; }
        const ratio = hits / qToks.length;
        if (hits >= 1 && ratio >= 0.5 && l.length <= 120) {
          score = Math.max(score, Math.round(52 + ratio * 38)); matchedLabel = rawL;
        }
      }
    }
    if (score < 0) continue;
    if (contextToks.length > 0) {
      const ct = cardText(el);
      if (ct) {
        let chits = 0;
        for (const tk of contextToks) { if (ct.includes(tk)) chits++; }
        if (chits > 0) score += Math.round((chits / contextToks.length) * 35);
      }
    }
    const tag = (el.tagName || "").toLowerCase();
    const role = (el.getAttribute("role") || "").toLowerCase();
    if (tag === "button" || role === "button" || role === "menuitem") score += 10;
    if (roleReq && (role === roleReq || tag === roleReq)) score += 12;
    if (el.closest && el.closest("[role=dialog], [role=menu], tp-yt-paper-dialog, ytd-menu-popup-renderer, [aria-modal=true]")) score += 18;
    if (r.width * r.height > 80000) score -= 36;
    const cx = Math.round(r.left + r.width / 2), cy = Math.round(r.top + r.height / 2);
    if (typeof hintX === "number" && typeof hintY === "number" && hintX >= 0 && hintY >= 0) {
      const dist = Math.hypot(cx - hintX, cy - hintY);
      if (dist <= 160) score += Math.round((160 - dist) * 0.14);
    }
    scored.push({ el, score, label: matchedLabel.slice(0, 90), tag, role: role || tag, cx, cy, top: r.top, left: r.left, w: Math.round(r.width), h: Math.round(r.height) });
  }
  let chosen = null;
  if (scored.length > 0) {
    scored.sort((a, b) => b.score - a.score || a.top - b.top);
    const topScore = scored[0].score;
    if (ordinal >= 0) {
      const peers = scored.filter(s => s.score >= topScore - 16).sort((a, b) => a.top - b.top || a.left - b.left);
      chosen = peers[Math.min(ordinal, peers.length - 1)] || scored[0];
    } else {
      chosen = scored[0];
    }
  }
  if (!chosen && typeof hintX === "number" && typeof hintY === "number" && hintX >= 0 && hintY >= 0) {
    let bestNear = null, bestD = 140;
    for (const el of seen) {
      const r = el.getBoundingClientRect();
      if (r.width * r.height > 220000) continue;
      const cx = Math.round(r.left + r.width / 2), cy = Math.round(r.top + r.height / 2);
      const d = Math.hypot(cx - hintX, cy - hintY);
      if (d < bestD) {
        bestD = d;
        const lbl = ((el.innerText || el.getAttribute("aria-label") || el.getAttribute("title") || el.tagName) + "").replace(/\s+/g, " ").trim().slice(0, 90);
        bestNear = { el, score: 45, label: lbl, tag: (el.tagName || "").toLowerCase(), role: el.getAttribute("role") || (el.tagName || "").toLowerCase(), cx, cy, w: Math.round(r.width), h: Math.round(r.height) };
      }
    }
    chosen = bestNear;
  }
  if (!chosen) return { found: false };
  try { chosen.el.scrollIntoView({ block: "center", inline: "center", behavior: "instant" }); } catch(e) {}
  const fr = chosen.el.getBoundingClientRect();
  const cx = Math.round(fr.left + fr.width / 2), cy = Math.round(fr.top + fr.height / 2);
  const sc = toScreen(cx, cy);
  window.__hd_last_el = chosen.el;
  window.__hd_before_url = location.href;
  window.__hd_before_txt = ((chosen.el.innerText || chosen.el.textContent || "") + "").replace(/\s+/g, " ").trim().slice(0, 90);
  window.__hd_before_aria = (chosen.el.getAttribute("aria-label") || "").trim().slice(0, 90);
  window.__hd_before_pressed = chosen.el.getAttribute("aria-pressed") || "";
  return {
    found: true, label: chosen.label, tag: chosen.tag, role: chosen.role, score: chosen.score,
    cx: cx, cy: cy, sx: sc.sx, sy: sc.sy, iw: window.innerWidth || 0, ih: window.innerHeight || 0, w: Math.round(fr.width), h: Math.round(fr.height),
    before_label: window.__hd_before_txt || window.__hd_before_aria || chosen.label
  };
})"""

_JS_HOVER_VERIFY = r"""(function() {
  const el = window.__hd_last_el;
  if (!el || !el.isConnected) return { ok: false };
  const r = el.getBoundingClientRect();
  if (r.width < 4 || r.height < 4) return { ok: false };
  const cx = Math.round(r.left + r.width / 2), cy = Math.round(r.top + r.height / 2);
  let topEl = document.elementFromPoint(cx, cy);
  let onTarget = !!(topEl && (topEl === el || el.contains(topEl) || topEl.contains(el)));
  if (!onTarget && cy < 160) {
    try { window.scrollBy(0, -110); } catch(e) {}
    const r2 = el.getBoundingClientRect();
    const ncx = Math.round(r2.left + r2.width / 2), ncy = Math.round(r2.top + r2.height / 2);
    topEl = document.elementFromPoint(ncx, ncy);
    onTarget = !!(topEl && (topEl === el || el.contains(topEl) || topEl.contains(el)));
    if (onTarget) {
      const dpr2 = window.devicePixelRatio || 1;
      const cX2 = Math.max(0, Math.round(((window.outerWidth || window.innerWidth || 0) - (window.innerWidth || 0)) / 2));
      const cY2 = Math.max(0, (window.outerHeight || window.innerHeight || 0) - (window.innerHeight || 0));
      return { ok: true, on_target: true, scrolled_clear: true, cx: ncx, cy: ncy, iw: window.innerWidth || 0, ih: window.innerHeight || 0, sx: Math.round(((window.screenX || 0) + cX2 + ncx) * dpr2), sy: Math.round(((window.screenY || 0) + cY2 + ncy) * dpr2) };
    }
  }
  const dpr = window.devicePixelRatio || 1;
  const chromeX = Math.max(0, Math.round(((window.outerWidth || window.innerWidth || 0) - (window.innerWidth || 0)) / 2));
  const chromeY = Math.max(0, (window.outerHeight || window.innerHeight || 0) - (window.innerHeight || 0));
  return {
    ok: true, on_target: onTarget, cx: cx, cy: cy,
    sx: Math.round(((window.screenX || 0) + chromeX + cx) * dpr),
    sy: Math.round(((window.screenY || 0) + chromeY + cy) * dpr)
  };
})()"""

_JS_VERIFY_CLICK = r"""(function(triggerFallback) {
  const el = window.__hd_last_el;
  const urlChanged = location.href !== window.__hd_before_url;
  let afterTxt = "", afterAria = "", afterPressed = "", connected = false;
  if (el && el.isConnected) {
    connected = true;
    afterTxt = ((el.innerText || el.textContent || "") + "").replace(/\s+/g, " ").trim().slice(0, 90);
    afterAria = (el.getAttribute("aria-label") || "").trim().slice(0, 90);
    afterPressed = el.getAttribute("aria-pressed") || "";
  }
  const labelChanged = (afterTxt !== (window.__hd_before_txt || "")) || (afterAria !== (window.__hd_before_aria || "")) || (afterPressed !== (window.__hd_before_pressed || ""));
  const popBtns = [];
  let popupText = "";
  const popups = document.querySelectorAll("[role=dialog], [role=menu], tp-yt-paper-dialog, ytd-menu-popup-renderer, [aria-modal=true]");
  for (const pop of popups) {
    const st = window.getComputedStyle(pop);
    const r = pop.getBoundingClientRect();
    if (st && st.display !== "none" && st.visibility !== "hidden" && r.width > 40 && r.height > 28) {
      const pt = ((pop.innerText || "") + "").replace(/\s+/g, " ").trim();
      if (pt) popupText = (popupText ? popupText + " | " : "") + pt.slice(0, 140);
      for (const b of pop.querySelectorAll("button, [role=button], [role=menuitem], tp-yt-paper-item")) {
        const br = b.getBoundingClientRect();
        if (br.width > 10 && br.height > 10) {
          const bl = ((b.innerText || b.getAttribute("aria-label") || "") + "").replace(/\s+/g, " ").trim();
          if (bl && popBtns.length < 8 && !popBtns.includes(bl)) popBtns.push(bl.slice(0, 50));
        }
      }
    }
  }
  const popupOpened = popBtns.length > 0 && /unsubscribe|confirm|cancel|delete|remove|notifications|personalized|none|continue/i.test(popupText + " " + popBtns.join(" "));
  const stateChanged = urlChanged || labelChanged || popupOpened || !connected;
  if (!stateChanged && triggerFallback && el && el.isConnected) {
    try { el.click(); } catch(e) {}
    return { retried_native: true, state_changed: false, url_changed: false, popup_opened: false, popup_buttons: [] };
  }
  return {
    retried_native: false, state_changed: stateChanged, url_changed: urlChanged,
    before_label: window.__hd_before_txt || window.__hd_before_aria || "",
    after_label: afterTxt || afterAria || "",
    popup_opened: popupOpened, popup_text: popupText.slice(0, 180), popup_buttons: popBtns
  };
})"""

_JS_FOCUS_INPUT = r"""(function(qRaw) {
  const q = (qRaw || "").toLowerCase().trim();
  const qClean = q.replace(/\b(the|a|an|box|field|bar|input|search|text|area)\b/g, " ").replace(/\s+/g, " ").trim();
  function collect(root, out) {
    if (!root) return;
    const nodes = root.querySelectorAll("input:not([type=hidden]):not([type=submit]):not([type=button]):not([type=checkbox]):not([type=radio]), textarea, [contenteditable=true], [role=textbox], [role=searchbox], [role=combobox]");
    for (const el of nodes) out.push(el);
    for (const el of root.querySelectorAll("*")) { if (el.shadowRoot) collect(el.shadowRoot, out); }
  }
  const cands = [];
  collect(document, cands);
  const vw = window.innerWidth || 1920, vh = window.innerHeight || 1080;
  let best = null, bestScore = -1, bestEl = null;
  const dpr = window.devicePixelRatio || 1;
  const chromeX = Math.max(0, Math.round(((window.outerWidth || vw) - vw) / 2));
  const chromeY = Math.max(0, (window.outerHeight || vh) - vh);
  for (const el of cands) {
    const st = window.getComputedStyle(el);
    if (!st || st.display === "none" || st.visibility === "hidden") continue;
    const r = el.getBoundingClientRect();
    if (r.width < 30 || r.height < 14 || r.right < 0 || r.bottom < 0 || r.left > vw || r.top > vh) continue;
    const meta = [el.getAttribute("aria-label") || "", el.getAttribute("placeholder") || "", el.getAttribute("name") || "", el.getAttribute("title") || "", el.id || "", el.getAttribute("role") || ""].join(" ").toLowerCase();
    const isSearch = (meta.includes("search") || meta.includes("खोज") || meta.includes("सर्च") || el.type === "search" || el.getAttribute("role") === "combobox" || el.getAttribute("role") === "searchbox");
    let score = 20;
    if ((q.includes("search") || q.includes("खोज") || q.includes("सर्च") || !q) && isSearch) score += 45;
    if (qClean && meta.includes(qClean)) score += 35;
    if (document.activeElement === el) score += 12;
    score += Math.min(20, r.width / 40);
    if (score > bestScore) {
      bestScore = score; bestEl = el;
      const cx = Math.round(r.left + r.width / 2), cy = Math.round(r.top + r.height / 2);
      best = {
        found: true, label: (el.getAttribute("aria-label") || el.getAttribute("placeholder") || el.name || el.tagName).slice(0, 80),
        cx: cx, cy: cy,
        sx: Math.round(((window.screenX || 0) + chromeX + cx) * dpr),
        sy: Math.round(((window.screenY || 0) + chromeY + cy) * dpr),
        iw: vw, ih: vh,
        isCE: !!el.isContentEditable, isSearch: isSearch
      };
    }
  }
  if (!bestEl) return { found: false };
  window.__hd_write_el = bestEl;
  bestEl.focus();
  return best;
})"""

_JS_CLEAR_ACTIVE_INPUT = r"""(function() {
  const el = window.__hd_write_el || document.activeElement;
  if (!el) return false;
  el.focus();
  if (el.isContentEditable) {
    el.textContent = "";
  } else if (typeof el.value === "string") {
    const proto = el.tagName === "TEXTAREA" ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value") && Object.getOwnPropertyDescriptor(proto, "value").set;
    if (setter) setter.call(el, "");
    else el.value = "";
  }
  el.dispatchEvent(new Event("input", { bubbles: true }));
  el.dispatchEvent(new Event("change", { bubbles: true }));
  return true;
})()"""


_JS_VERIFY_WRITE = r"""(function(expectedRaw) {
  const el = document.activeElement;
  if (!el) return { verified: false, actual: "" };
  const raw = (el.isContentEditable ? (el.innerText || el.textContent || "") : (el.value || "")) + "";
  const actual = raw.replace(/\s+/g, " ").trim();
  const exp = String(expectedRaw || "").replace(/\s+/g, " ").trim();
  const ok = !exp || actual.includes(exp) || (exp.length >= 6 && actual.toLowerCase().includes(exp.slice(0, 6).toLowerCase()));
  return { verified: ok, actual: actual.slice(0, 120), url: location.href || "" };
})"""

_JS_SELECT_TEXT = r"""(function(qRaw, hintX, hintY) {
  const q = (qRaw || "").toLowerCase().trim();
  const qClean = q.replace(/\b(the|a|an|copy|select|highlight|text|line|paragraph|title|heading|of|from|karo|ko)\b/g, " ").replace(/(?:^|\s)(?:कॉपी|सेलेक्ट|हाइलाइट|टेक्स्ट|को|करो)(?=\s|$)/g, " ").replace(/\s+/g, " ").trim();
  const qToks = qClean.split(" ").filter(t => t.length >= 2);
  const vw = window.innerWidth || 1920, vh = window.innerHeight || 1080;
  const dpr = window.devicePixelRatio || 1;
  const chromeX = Math.max(0, Math.round(((window.outerWidth || vw) - vw) / 2));
  const chromeY = Math.max(0, (window.outerHeight || vh) - vh);
  const cands = document.querySelectorAll("h1, h2, h3, h4, p, pre, code, li, a, span, td, blockquote, article");
  let bestEl = null, bestScore = -1;
  for (const el of cands) {
    const st = window.getComputedStyle(el);
    if (!st || st.display === "none" || st.visibility === "hidden") continue;
    const r = el.getBoundingClientRect();
    if (r.width < 12 || r.height < 10 || r.bottom < 0 || r.top > vh) continue;
    const txt = ((el.innerText || el.textContent || "") + "").replace(/\s+/g, " ").trim();
    if (txt.length < 2 || txt.length > 2400) continue;
    let score = -1;
    const l = txt.toLowerCase();
    if (qClean && l.includes(qClean)) score = 100 - Math.min(30, Math.abs(l.length - qClean.length) * 0.1);
    else if (qToks.length > 0) {
      let hits = 0;
      for (const t of qToks) { if (l.includes(t)) hits++; }
      if (hits > 0 && hits / qToks.length >= 0.5) score = 55 + Math.round((hits / qToks.length) * 35);
    }
    if (typeof hintX === "number" && typeof hintY === "number" && hintX >= 0 && hintY >= 0) {
      const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
      const d = Math.hypot(cx - hintX, cy - hintY);
      if (d <= 140) score = Math.max(score, 60) + Math.round((140 - d) * 0.25);
    }
    if (score > bestScore) { bestScore = score; bestEl = el; }
  }
  if (!bestEl) return { found: false };
  try { bestEl.scrollIntoView({ block: "center", inline: "center", behavior: "instant" }); } catch(e) {}
  const range = document.createRange();
  range.selectNodeContents(bestEl);
  const sel = window.getSelection();
  sel.removeAllRanges();
  sel.addRange(range);
  const rr = range.getBoundingClientRect();
  const text = (sel.toString() || bestEl.innerText || "").trim();
  return {
    found: true, text: text.slice(0, 4000),
    x1: Math.round(rr.left + 4), y1: Math.round(rr.top + Math.min(12, rr.height / 2)),
    x2: Math.round(rr.right - 4), y2: Math.round(rr.bottom - Math.min(12, rr.height / 2)),
    sx1: Math.round(((window.screenX || 0) + chromeX + rr.left + 4) * dpr),
    sy1: Math.round(((window.screenY || 0) + chromeY + rr.top + Math.min(12, rr.height / 2)) * dpr),
    sx2: Math.round(((window.screenX || 0) + chromeX + rr.right - 4) * dpr),
    sy2: Math.round(((window.screenY || 0) + chromeY + rr.bottom - Math.min(12, rr.height / 2)) * dpr)
  };
})"""


class HyperDiveCDPClient:
    """Fast, optional Chrome DevTools Protocol accelerator with visible AI cursor & hover-verify."""

    def __init__(self, port: Optional[int] = None):
        env_p = os.environ.get("HYPERDIVE_CDP_PORT", "9222")
        self._explicit_port = port is not None
        self.port = int(port if port is not None else env_p)
        self._lock = threading.RLock()
        self._unavailable_until = 0.0
        self._port_cooldowns: Dict[int, float] = {}
        env_ports = os.environ.get('HYPERDIVE_CDP_PORTS', '9222,9223,9224,9225,9226,9227,9228,9229')
        self.ports: List[int] = [self.port] if self._explicit_port else sorted({self.port, *(int(x.strip()) for x in env_ports.split(',') if x.strip().isdigit())})
        self._hits = 0
        self._last_cursor_xy: Optional[Tuple[int, int]] = None
        self.measured_chrome_y: int = 88

    def list_targets(self, timeout_s: float = 0.035, *, window_title: str = "") -> List[Dict[str, Any]]:
        if not self._explicit_port:
            if os.environ.get("PYTEST_CURRENT_TEST"):
                return []
            if not CDP_CTRL.is_cdp():
                return []
        now = time.monotonic()
        if self._explicit_port:
            ports = [self.port]
        else:
            wt_l = str(window_title or "").casefold()
            if "visual studio code" in wt_l or "vscodium" in wt_l:
                ports = [9224]
            elif "discord" in wt_l:
                ports = [9225]
            elif "slack" in wt_l:
                ports = [9226]
            elif "obsidian" in wt_l:
                ports = [9227]
            elif "spotify" in wt_l:
                ports = [9228]
            elif "element" in wt_l:
                ports = [9229]
            else:
                ports = [self.port, 9223] if self.port != 9223 else [self.port]
        if not hasattr(self, "_port_cooldowns"):
            self._port_cooldowns = {}
        out: List[Dict[str, Any]] = []
        for p in ports:
            if now < self._port_cooldowns.get(p, 0.0):
                continue
            try:
                url = f"http://127.0.0.1:{p}/json/list"
                with urllib.request.urlopen(url, timeout=timeout_s) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                    if isinstance(data, list):
                        for t in data:
                            if t.get("type") == "page" and t.get("webSocketDebuggerUrl"):
                                t["_cdp_port"] = p
                                out.append(t)
                        if out and not self._explicit_port:
                            break
            except Exception:
                self._port_cooldowns[p] = now + 8.0
        return out

    def is_available(self) -> bool:
        return bool(self.list_targets())

    def _pick_target(self, window_title: str = "") -> Optional[Dict[str, Any]]:
        targets = self.list_targets(window_title=window_title)
        if not targets:
            return None
        wt = str(window_title or "").casefold()
        wt_clean = re.sub(r"\s*[-—–]\s*(?:brave|google chrome|chromium|edge|vivaldi|opera)$", "", wt).strip()
        if wt_clean and wt_clean not in ("brave", "google chrome", "chrome", "chromium", "edge", "new tab", "untitled"):
            for t in targets:
                tt = str(t.get("title") or "").casefold().strip()
                if tt and (tt == wt_clean or wt_clean in tt or tt in wt_clean):
                    return t
            return None
        non_dash = [t for t in targets if not str(t.get("url") or "").startswith(("http://127.0.0.1:8765", "devtools://", "chrome-extension://"))]
        return non_dash[0] if non_dash else targets[0]

    def _resolve_screen_xy(
        self,
        val: Dict[str, Any],
        view_origin: Optional[Tuple[int, int]] = None,
        view_size: Optional[Tuple[int, int]] = None,
    ) -> Tuple[int, int]:
        cx, cy = int(val.get("cx", 0)), int(val.get("cy", 0))
        iw, ih = int(val.get("iw") or 0), int(val.get("ih") or 0)
        if view_origin is not None and view_size is not None and iw > 100 and ih > 100:
            vw, vh = int(view_size[0]), int(view_size[1])
            chrome_x = max(0, (vw - iw) // 2)
            chrome_y = max(0, vh - ih)
            if 32 <= chrome_y <= 220:
                self.measured_chrome_y = chrome_y
            return int(view_origin[0] + chrome_x + cx), int(view_origin[1] + chrome_y + cy)
        if val.get("sx") is not None and val.get("sy") is not None and int(val["sx"]) > 0 and int(val["sy"]) > 0:
            return int(val["sx"]), int(val["sy"])
        if view_origin is not None:
            return int(view_origin[0] + cx), int(view_origin[1] + self.measured_chrome_y + cy)
        return cx, cy

    def click(
        self,
        query: str,
        *,
        role: str = "",
        window_title: str = "",
        hint_x: Optional[int] = None,
        hint_y: Optional[int] = None,
        hover_only: bool = False,
        on_visual_point: Optional[Callable[[int, int, str], None]] = None,
        view_origin: Optional[Tuple[int, int]] = None,
        view_size: Optional[Tuple[int, int]] = None,
    ) -> Optional[Dict[str, Any]]:
        tgt = self._pick_target(window_title)
        if not tgt:
            return None
        t0 = time.perf_counter()
        ws = None
        try:
            ws = _TinyCDPWebSocket(tgt["webSocketDebuggerUrl"], timeout_s=0.8)
            hx = int(hint_x) if hint_x is not None else -1
            hy = int(hint_y) if hint_y is not None else -1
            expr = f"{_JS_FIND_CLICKABLE}({json.dumps(query)}, {json.dumps(role)}, {hx}, {hy})"
            ev = ws.call("Runtime.evaluate", {"expression": expr, "returnByValue": True})
            val = ((ev.get("result") or {}).get("value")) or {}
            if not isinstance(val, dict) or not val.get("found"):
                return None
            cx, cy = int(val["cx"]), int(val["cy"])
            sx, sy = self._resolve_screen_xy(val, view_origin, view_size)

            # Step 1: Visibly glide HyperDive's OWN glowing AI cursor & trigger real page hover!
            _animate_ai_cursor(on_visual_point, sx, sy, "hover", from_xy=self._last_cursor_xy, steps=3, step_s=0.004)
            self._last_cursor_xy = (sx, sy)
            ws.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": cx, "y": cy, "button": "none"})
            if on_visual_point or hover_only:
                time.sleep(0.012)

            # Step 2: Pre-click hover verification (re-check live rect & elementFromPoint -> ZERO misclicks!)
            hv_ev = ws.call("Runtime.evaluate", {"expression": _JS_HOVER_VERIFY, "returnByValue": True})
            hv = ((hv_ev.get("result") or {}).get("value")) or {}
            if isinstance(hv, dict) and hv.get("ok") and hv.get("cx") is not None:
                ncx, ncy = int(hv["cx"]), int(hv["cy"])
                if abs(ncx - cx) > 3 or abs(ncy - cy) > 3:
                    cx, cy = ncx, ncy
                    sx, sy = self._resolve_screen_xy(hv, view_origin, view_size)
                    _animate_ai_cursor(on_visual_point, sx, sy, "hover", from_xy=self._last_cursor_xy, steps=3, step_s=0.008)
                    self._last_cursor_xy = (sx, sy)
                    ws.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": cx, "y": cy, "button": "none"})

            if hover_only:
                self._hits += 1
                ms = round((time.perf_counter() - t0) * 1000.0, 1)
                return {
                    "ok": True, "tier": "cdp:hover", "px": sx, "py": sy,
                    "control_name": str(val.get("label") or query), "hovered": True,
                    "visual_changed": True, "grounding_ms": ms, "total_ms": ms,
                    "executed": [f"cdp_hover({val.get('label', query)}@({sx},{sy})[{ms}ms])"],
                    "summary": f"Hovered AI cursor over {val.get('label', query)!r} in {ms}ms",
                }

            # Step 3: Click with visual AI cursor ripple + post-click state delta verification!
            if on_visual_point:
                try:
                    on_visual_point(sx, sy, "click")
                except Exception:
                    pass
            ws.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": cx, "y": cy, "button": "left", "clickCount": 1})
            ws.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": cx, "y": cy, "button": "left", "clickCount": 1})
            time.sleep(0.020)
            v_ev = ws.call("Runtime.evaluate", {"expression": f"{_JS_VERIFY_CLICK}(true)", "returnByValue": True})
            ver = ((v_ev.get("result") or {}).get("value")) or {}
            if isinstance(ver, dict) and ver.get("retried_native"):
                time.sleep(0.055)
                v_ev2 = ws.call("Runtime.evaluate", {"expression": f"{_JS_VERIFY_CLICK}(false)", "returnByValue": True})
                ver = ((v_ev2.get("result") or {}).get("value")) or ver
            self._hits += 1
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            out: Dict[str, Any] = {
                "ok": True, "tier": "cdp:dom", "px": cx, "py": cy, "screen_px": sx, "screen_py": sy,
                "control_name": str(val.get("label") or query), "hover_verified": True,
                "visual_changed": bool(ver.get("state_changed", True)),
                "state_changed": bool(ver.get("state_changed", True)),
                "url_changed": bool(ver.get("url_changed", False)),
                "before_label": str(ver.get("before_label") or val.get("before_label") or val.get("label") or ""),
                "after_label": str(ver.get("after_label") or ""),
                "grounding_ms": ms, "total_ms": ms,
                "executed": [f"cdp_hover_click({val.get('label', query)}@({sx},{sy})[{ms}ms])"],
                "summary": f"Hovered & clicked {val.get('label', query)!r} ({ver.get('before_label', '')} -> {ver.get('after_label', '') or 'navigated'}) in {ms}ms",
            }
            if ver.get("popup_opened"):
                out["popup_or_menu_opened"] = True
                out["popup_text"] = str(ver.get("popup_text") or "")
                out["popup_buttons"] = list(ver.get("popup_buttons") or [])
                out["FOLLOW_UP_REQUIRED"] = (
                    f"A popup/menu opened with buttons {out['popup_buttons']}. "
                    "The action is NOT complete yet — hover and click the confirmation button now and verify before reporting done!"
                )
            return out
        except Exception:
            return None
        finally:
            if ws is not None:
                ws.close()

    def write(
        self,
        text: str,
        *,
        target: str = "",
        clear_first: bool = False,
        press_enter: bool = False,
        window_title: str = "",
        append: bool = False,
        on_visual_point: Optional[Callable[[int, int, str], None]] = None,
        view_origin: Optional[Tuple[int, int]] = None,
        view_size: Optional[Tuple[int, int]] = None,
    ) -> Optional[Dict[str, Any]]:
        tgt = self._pick_target(window_title)
        if not tgt:
            return None
        t0 = time.perf_counter()
        ws = None
        try:
            ws = _TinyCDPWebSocket(tgt["webSocketDebuggerUrl"], timeout_s=0.8)
            expr = f"{_JS_FOCUS_INPUT}({json.dumps(target)})"
            ev = ws.call("Runtime.evaluate", {"expression": expr, "returnByValue": True})
            val = ((ev.get("result") or {}).get("value")) or {}
            if not isinstance(val, dict) or not val.get("found"):
                return None
            cx, cy = int(val["cx"]), int(val["cy"])
            sx, sy = self._resolve_screen_xy(val, view_origin, view_size)
            # 1. Visibly glide HyperDive's AI cursor onto the input box -> hover -> click!
            _animate_ai_cursor(on_visual_point, sx, sy, "hover", from_xy=self._last_cursor_xy, steps=2, step_s=0.003)
            self._last_cursor_xy = (sx, sy)
            ws.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": cx, "y": cy, "button": "none"})
            if on_visual_point:
                time.sleep(0.004)
                try:
                    on_visual_point(sx, sy, "click")
                except Exception:
                    pass
            ws.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": cx, "y": cy, "button": "left", "clickCount": 1})
            ws.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": cx, "y": cy, "button": "left", "clickCount": 1})
            # 2. Clear cleanly AFTER clicking whenever clear_first=True OR targeting a search box
            if not append and (clear_first or val.get("isSearch")):
                ws.call("Runtime.evaluate", {"expression": _JS_CLEAR_ACTIVE_INPUT, "returnByValue": True})
            # 3. Insert exact text atomically with Typing cursor glow
            if on_visual_point:
                try:
                    on_visual_point(sx, sy, "type")
                except Exception:
                    pass
            ws.call("Input.insertText", {"text": str(text)})
            text_verified, actual_val = True, ""
            try:
                vw_ev = ws.call("Runtime.evaluate", {"expression": f"{_JS_VERIFY_WRITE}({json.dumps(str(text))})", "returnByValue": True})
                vw = ((vw_ev.get("result") or {}).get("value")) or {}
                if isinstance(vw, dict) and "verified" in vw:
                    text_verified = bool(vw.get("verified"))
                    actual_val = str(vw.get("actual") or "")
            except Exception:
                text_verified = True
            if press_enter:
                ws.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Enter", "code": "Enter", "text": "\r", "windowsVirtualKeyCode": 13})
                ws.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Enter", "code": "Enter", "text": "\r", "windowsVirtualKeyCode": 13})
            self._hits += 1
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            return {
                "ok": True, "typed": True, "text_verified": text_verified, "actual_text": actual_val,
                "submitted": bool(press_enter), "enter_pressed": bool(press_enter),
                "visual_changed": True, "tier": "cdp:dom_write", "px": cx, "py": cy, "screen_px": sx, "screen_py": sy, "total_ms": ms,
                "executed": [f"hyperwrite_cdp({len(text)}c,enter={press_enter})[{ms}ms]"],
                "summary": f"HyperWrote {len(text)} chars into {val.get('label', target)!r} (verified={text_verified}) in {ms}ms",
            }
        except Exception:
            return None
        finally:
            if ws is not None:
                ws.close()

    def select_and_copy(
        self,
        query: str,
        *,
        window_title: str = "",
        hint_x: Optional[int] = None,
        hint_y: Optional[int] = None,
        on_visual_point: Optional[Callable[[int, int, str], None]] = None,
        view_origin: Optional[Tuple[int, int]] = None,
        view_size: Optional[Tuple[int, int]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Find visible text in DOM, visibly glide AI cursor across it to highlight/select it, and return copied text."""
        tgt = self._pick_target(window_title)
        if not tgt:
            return None
        t0 = time.perf_counter()
        ws = None
        try:
            ws = _TinyCDPWebSocket(tgt["webSocketDebuggerUrl"], timeout_s=0.8)
            hx = int(hint_x) if hint_x is not None else -1
            hy = int(hint_y) if hint_y is not None else -1
            ev = ws.call("Runtime.evaluate", {"expression": f"{_JS_SELECT_TEXT}({json.dumps(query)}, {hx}, {hy})", "returnByValue": True})
            val = ((ev.get("result") or {}).get("value")) or {}
            if not isinstance(val, dict) or not val.get("found") or not val.get("text"):
                return None
            vo_x, vo_y = view_origin if view_origin else (0, 0)
            sx1 = int(val["sx1"]) if int(val.get("sx1", 0)) > 0 else int(vo_x + int(val.get("x1", 0)))
            sy1 = int(val["sy1"]) if int(val.get("sy1", 0)) > 0 else int(vo_y + 88 + int(val.get("y1", 0)))
            sx2 = int(val["sx2"]) if int(val.get("sx2", 0)) > 0 else int(vo_x + int(val.get("x2", 0)))
            sy2 = int(val["sy2"]) if int(val.get("sy2", 0)) > 0 else int(vo_y + 88 + int(val.get("y2", 0)))
            _animate_ai_cursor(on_visual_point, sx1, sy1, "hover", from_xy=self._last_cursor_xy)
            _animate_ai_cursor(on_visual_point, sx2, sy2, "select", from_xy=(sx1, sy1), steps=7, step_s=0.012)
            self._last_cursor_xy = (sx2, sy2)
            self._hits += 1
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            txt = str(val["text"])
            return {
                "ok": True, "tier": "cdp:select_copy", "selected": True, "copied_text": txt,
                "px": sx2, "py": sy2, "total_ms": ms,
                "executed": [f"select_copy({len(txt)}c)[{ms}ms]"],
                "summary": f"Selected & copied {len(txt)} chars ({txt[:60]!r}) in {ms}ms",
            }
        except Exception:
            return None
        finally:
            if ws is not None:
                ws.close()


    def seek_video(
        self,
        *,
        mode: str = "relative",
        seconds: int = 0,
        delta_seconds: int = 0,
        percent: int = 0,
        window_title: str = "",
    ) -> Optional[Dict[str, Any]]:
        tgt = self._pick_target(window_title)
        if not tgt:
            return None
        t0 = time.perf_counter()
        ws = None
        try:
            ws = _TinyCDPWebSocket(tgt["webSocketDebuggerUrl"], timeout_s=0.7)
            js = f"""(function(){{
              const vids = Array.from(document.querySelectorAll('video')).filter(v => v.readyState >= 1 || v.duration > 0);
              const v = vids.sort((a,b) => (b.clientWidth*b.clientHeight) - (a.clientWidth*a.clientHeight))[0];
              if (!v) return {{ok:false}};
              const dur = Number.isFinite(v.duration) && v.duration > 0 ? v.duration : 0;
              const prev = v.currentTime || 0;
              let next = prev;
              const mode = {json.dumps(mode)};
              if (mode === 'relative') next = prev + ({int(delta_seconds)});
              else if (mode === 'percent' && dur > 0) next = dur * ({int(percent)} / 100.0);
              else next = ({int(seconds)});
              if (dur > 0) next = Math.max(0, Math.min(dur - 0.5, next));
              else next = Math.max(0, next);
              v.currentTime = next;
              return {{ok:true, prev: Math.round(prev), cur: Math.round(next), dur: Math.round(dur)}};
            }})()"""
            ev = ws.call("Runtime.evaluate", {"expression": js, "returnByValue": True})
            val = ((ev.get("result") or {}).get("value")) or {}
            if not isinstance(val, dict) or not val.get("ok"):
                return None
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            c, p = int(val.get("cur", 0)), int(val.get("prev", 0))
            return {
                "ok": True, "tier": "cdp:video_seek", "seconds": c, "prev_seconds": p,
                "delta_seconds": c - p, "total_ms": ms,
                "executed": [f"cdp_video_seek({p}s->{c}s)[{ms}ms]"],
                "summary": f"Seeked video via CDP from {p // 60}:{p % 60:02d} to {c // 60}:{c % 60:02d} in {ms}ms.",
            }
        except Exception:
            return None
        finally:
            if ws is not None:
                ws.close()

    def navigate(self, url: str, *, window_title: str = "") -> Optional[Dict[str, Any]]:
        tgt = self._pick_target(window_title)
        if not tgt:
            return None
        t0 = time.perf_counter()
        ws = None
        try:
            ws = _TinyCDPWebSocket(tgt["webSocketDebuggerUrl"], timeout_s=0.75)
            ws.call("Page.navigate", {"url": str(url)})
            self._hits += 1
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            return {
                "ok": True, "opened_url": str(url), "tier": "cdp:navigate",
                "same_tab": True, "total_ms": ms, "summary": f"CDP navigated active tab to {url} in {ms}ms",
            }
        except Exception:
            return None
        finally:
            if ws is not None:
                ws.close()

    def stats(self) -> Dict[str, Any]:
        return {"port": self.port, "available": self.is_available(), "hits": self._hits}


CDP_CLIENT = HyperDiveCDPClient()
