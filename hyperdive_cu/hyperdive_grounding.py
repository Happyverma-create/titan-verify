"""Apex V17 grounding. Native desktop pixels, strict typing isolation, and Linux KDE top-bar/panel support."""
from collections import deque
from dataclasses import dataclass
import hashlib
import math
import re
import threading
import time

from PIL import Image


@dataclass(frozen=True)
class Bounds:
    left: int
    top: int
    width: int
    height: int

    def pixel(self, x, y):
        def axis(value, size):
            return max(0, min(size - 1, round(float(value) * size / 1000)))
        return self.left + axis(x, self.width), self.top + axis(y, self.height)

    def unit(self, x, y):
        return (x - self.left) / self.width, (y - self.top) / self.height

    def contains(self, x, y, margin=0):
        return (self.left - margin <= x < self.left + self.width + margin and
                self.top - margin <= y < self.top + self.height + margin)

    def crop(self, image, x, y, width, height):
        w, h = min(width, self.width), min(height, self.height)
        left = max(0, min(self.width - w, x - self.left - w // 2))
        top = max(0, min(self.height - h, y - self.top - h // 2))
        return (image.crop((left, top, left + w, top + h)),
                Bounds(self.left + left, self.top + top, w, h))


def fingerprints(image):
    gray = image.resize((64, 36), Image.Resampling.BILINEAR, reducing_gap=2).convert("L")
    pixels = gray.resize((17, 9), Image.Resampling.BILINEAR).tobytes()
    dhash = bytes(a > b for i, (a, b) in enumerate(zip(pixels, pixels[1:])) if i % 17 != 16)
    return (hashlib.blake2b(gray.tobytes(), digest_size=8).hexdigest(),
            hashlib.blake2b(dhash, digest_size=8).hexdigest())


def patch_hash(image, bounds, px, py, width=96, height=32):
    crop, _ = bounds.crop(image, px, py, width, height)
    return hashlib.blake2b(crop.tobytes(), digest_size=12).digest()


class TabIndex:
    """Reuse stable tab labels across content changes, only with identical current pixels."""
    def __init__(self):
        self.scope = None
        self.tabs = {}

    def update(self, controls, scope, image):
        self.scope, self.stamp = scope, time.monotonic()
        self.tabs = {}
        bounds = scope[-1]
        for c in controls:
            if not bounds.contains(c["px"], c["py"]):
                continue
            key = label(c["name"])
            box = c.get("box")
            if (key in self.tabs or c["role"] not in {"page tab", "tab"} or not box
                    or not 16 <= box.width <= 360 or not 10 <= box.height <= 80):
                self.tabs[key] = None
                continue
            crop, _ = bounds.crop(image, c["px"], c["py"], box.width-6, box.height-4)
            low, high = crop.convert("L").getextrema()
            if high - low >= 30:
                self.tabs[key] = (c, hashlib.blake2b(crop.tobytes(), digest_size=12).digest())

    def find(self, query, scope, image):
        entry = self.tabs.get(label(query))
        if entry and self.scope == scope and time.monotonic() - self.stamp <= 4:
            c, signature = entry
            box = c["box"]
            if patch_hash(image, scope[-1], c["px"], c["py"], box.width-6, box.height-4) == signature:
                return c


INPUTS = {"entry", "text", "textbox", "text box", "textarea", "text area",
          "combo box", "password text", "search box"}
BUTTONS = {"button", "push button", "toggle button", "menu item", "link", "page tab",
           "check box", "radio button", "list item", "menu", "tab", "switch"}
PANEL_ROLES = BUTTONS | {"panel", "filler", "tool bar", "status bar", "menu bar", "icon", "label"}
BLOCKED = BUTTONS | {"heading", "image", "icon", "logo", "static", "label", "navigation", "banner"}
BRAND = re.compile(r"^(?:google )?(?:gemini|chatgpt|claude|perplexity|whatsapp|slack|discord|"
                   r"github|brave|konsole|vs code|visual studio code|kate)(?: logo)?$", re.I)
NAV = re.compile(r"\b(?:new (?:chat|conversation|thread)|logo|sidebar|navigation|home page)\b", re.I)
COMPOSER = re.compile(r"\b(?:ask|message|prompt|composer|type (?:a|your)|send a message|"
                      r"reply|enter (?:text|message)|write (?:a|your)|chat input|text area|talk to)\b|संदेश|मैसेज|लिखें|पूछें|जवाब|चैट", re.I)
SEARCH = re.compile(r"\b(?:search|find|address|location|url|omnibox)\b|खोजें?|सर्च|पता|यूआरएल", re.I)
CHAT = re.compile(r"\b(gemini|chatgpt|claude|perplexity|whatsapp|slack|discord)\b", re.I)
TINY = re.compile(
    r"\b(?:send|submit|attach|close|paper plane|mic|plus|arrow|icon|wifi|wi-fi|bluetooth|volume|"
    r"battery|clock|tray|launcher|progress(?:\s*bar)?|scrubber|timeline|seek(?:\s*bar)?|slider|"
    r"play|pause|mute|fullscreen|gear|cog|three\s*dots|checkbox|toggle|switch|star|like|dislike|"
    r"caret|chevron|dropdown|minimize|maximize|x\s*(?:button|icon))\b",
    re.I,
)
PANEL_TARGET = re.compile(
    r"\b(?:top\s*bar|topbar|status\s*bar|system\s*tray|systray|kde\s*panel|plasma\s*panel|"
    r"task\s*bar|taskbar|menu\s*bar\s*at\s*top|application\s*launcher|app\s*launcher|start\s*menu|"
    r"kickoff|wi-?fi|network(?:s)?\s*(?:icon|tray|menu)?|bluetooth|audio\s*volume|volume\s*icon|"
    r"sound\s*icon|battery(?:\s*and\s*brightness)?|power\s*(?:and\s*battery|icon|menu)?|"
    r"digital\s*clock|system\s*clock|clock\s*(?:in|on|at)\s*(?:the\s*)?(?:top|panel)|"
    r"notifications?\s*(?:icon|tray|bell)?|desktop\s*panel|dock|workspace\s*switcher|pager)\b",
    re.I,
)
_PANEL_SYNONYMS = {
    "wifi": ("networks", "network", "wi-fi", "wifi", "wireless", "internet"),
    "wi-fi": ("networks", "network", "wi-fi", "wifi", "wireless", "internet"),
    "network": ("networks", "network", "wi-fi", "wifi", "ethernet"),
    "volume": ("audio volume", "volume", "sound", "speaker", "audio"),
    "sound": ("audio volume", "volume", "sound", "speaker", "audio"),
    "audio": ("audio volume", "volume", "sound", "speaker", "audio"),
    "battery": ("power and battery", "battery and brightness", "battery", "power"),
    "power": ("power and battery", "battery", "power", "leave", "shutdown"),
    "clock": ("digital clock", "clock", "calendar", "time", "date"),
    "time": ("digital clock", "clock", "calendar", "time"),
    "date": ("digital clock", "clock", "calendar", "date"),
    "bluetooth": ("bluetooth",),
    "notifications": ("notifications", "notification", "bell"),
    "launcher": ("application launcher", "application menu", "kickoff", "start"),
    "start": ("application launcher", "application menu", "kickoff", "start"),
    "tray": ("system tray", "status and notifications", "show hidden icons", "tray"),
}
TYPE_PROMPT = ("Locate the EDITABLE text input box / prompt composer where a cursor can type. "
               "NEVER select a brand logo, app name in the top-left corner, sidebar link, or 'New chat' button.")


def is_panel_target(text):
    return bool(text and PANEL_TARGET.search(str(text)))


def strip_panel_chrome_words(text):
    s = re.sub(
        r"\b(?:in|on|at|from)\s+(?:the\s+)?(?:linux\s+|kde\s+|plasma\s+)?(?:top\s*bar|topbar|panel|system\s*tray|task\s*bar|taskbar|status\s*bar)\b",
        "", str(text or ""), flags=re.I,
    )
    s = re.sub(r"\b(?:top\s*bar|topbar|panel|system\s*tray|icon|widget|button)\b", "", s, flags=re.I)
    return " ".join(s.split()).strip()


def plausible(x, y, bounds, query):
    if not bounds.contains(x, y):
        return False
    u, v = bounds.unit(x, y)
    if SEARCH.search(query):
        return u >= 0.15
    return u >= 0.18 and v >= 0.15


def label(text):
    """Keep the whole accessible name, except for mnemonic and accelerator decorations."""
    text = re.sub(r"\s*\((?:(?:ctrl|alt|shift|super|meta|cmd)\+[^()]+|f\d+)\)\s*$",
                  "", text.strip().casefold())
    return " ".join(text.rstrip(".…").split())



_CLICK_DECOR = frozenset({
    "blue", "green", "red", "white", "black", "gray", "grey", "dark", "light", "orange", "purple", "yellow",
    "small", "big", "large", "tiny", "top", "bottom", "left", "right", "upper", "lower", "center",
    "icon", "button", "link", "tab", "item", "option", "the", "a", "an",
    "बटन", "आइकन", "लिंक", "टैब", "पर", "पे", "को", "का", "की", "के", "वाला", "वाली",
})
_UNSAFE_EXTRA = frozenset({
    "kill", "delete", "remove", "close", "quit", "exit", "cancel", "no", "not", "don't", "dont",
    "never", "stop", "new", "all", "later", "debug", "as", "settings", "reset", "clear", "discard",
    "uninstall", "disable", "mute", "lock", "signout", "logout",
})



_ANCHOR_CTRL_PAT = re.compile(
    r"^(?:the\s+)?(.+?)\s+(toggle(?:\s+switch)?|switch|checkbox|check\s*box|slider|radio(?:\s+button)?|"
    r"remove\s+(?:button|icon)|delete\s+(?:button|icon)|edit\s+(?:button|icon)|details\s+(?:button|icon)|"
    r"star\s+(?:button|icon)|fork\s+(?:button|icon)|watch\s+(?:button|icon)|settings\s+(?:button|icon)|"
    r"close\s+(?:button|icon|x)|three\s*dots|menu\s*(?:button|icon)|dropdown(?:\s+arrow)?)$",
    re.I,
)


def extract_anchor_phrase(desc: str):
    """Split compound card/row targets like 'AI Detector - BitMind toggle switch' -> ('AI Detector - BitMind', 'toggle switch')."""
    s = " ".join(str(desc or "").split()).strip()
    if not s or len(s) < 6:
        return None, ""
    m = _ANCHOR_CTRL_PAT.match(s)
    if not m:
        return None, ""
    anchor = m.group(1).strip(" -:.,'\"")
    ctrl = m.group(2).strip()
    # Strip trailing connector words ("toggle switch for AI Detector" handled below too)
    anchor = re.sub(r"\s+(?:for|of|next\s+to|near|beside|on|in)$", "", anchor, flags=re.I).strip(" -:.,'\"")
    if len(anchor) >= 3 and not TINY.fullmatch(anchor):
        return anchor, ctrl
    return None, ""


def _sep_norm(text: str) -> str:
    """Normalize punctuation/separators for GitHub filenames/repos/titles ('main . py' -> 'main.py', 'a / b' -> 'a/b')."""
    s = str(text or "").casefold().strip()
    s = re.sub(r"\s*([./\\_-])\s*", r"\1", s)
    return " ".join(s.split())


def _strip_click_decor(text):
    toks = [t for t in re.findall(r"[\w'+.-]+", text.casefold()) if t not in _CLICK_DECOR]
    return " ".join(toks).strip()


def score_control(control, query, mode, bounds, hint=None, *, ocr=False, panel=False):
    """Hard exclusions precede ranking. A perfect text match cannot override a role exclusion."""
    name = control["name"].strip().casefold()
    role = control["role"].casefold()
    x, y = control["px"], control["py"]
    if not bounds.contains(x, y):
        return None
    u, v = bounds.unit(x, y)
    tokens = set(re.findall(r"\w+", query.casefold()))
    matches = len(tokens.intersection(re.findall(r"\w+", name)))
    exact = bool(name) and name == query.casefold()
    distance = math.dist((x, y), hint) / max(bounds.width, bounds.height) if hint else 0
    if mode == "click":
        allowed = PANEL_ROLES if panel else (BUTTONS | INPUTS)
        if not ocr and role not in allowed:
            return None
        wanted = label(strip_panel_chrome_words(query) if panel else query) or label(query)
        actual = label(name)
        if not wanted or not actual:
            return None
        if actual != wanted:
            if panel:
                syn_terms = set()
                for tok in re.findall(r"[\w-]+", wanted):
                    syn_terms.add(tok)
                    syn_terms.update(_PANEL_SYNONYMS.get(tok, ()))
                if not any(term == actual or re.search(rf"\b{re.escape(term)}\b", actual) for term in syn_terms if term):
                    return None
                score_bonus = 20 if actual.startswith(wanted) else 10
                return 35 + score_bonus + (role in BUTTONS) * 3 - distance
            if (role in ("page tab", "tab", "ocr", "link", "button", "push button") and
                    re.fullmatch(re.escape(wanted) + r"\s+\(?\d[\d.,]*[kKmMbB+]*\)?", actual)):
                if ocr and control.get("fragment"):
                    return None
                return 49 + (role in BUTTONS) * 3 - distance
            # Safe descriptive match: strip visual adjectives ("blue Sign in button" -> "Sign in")
            # and allow multi-word containment ONLY when no dangerous/negating extra word is introduced.
            core = _strip_click_decor(wanted)
            if not core:
                return None
            if actual == core or (_sep_norm(actual) == _sep_norm(wanted) and len(_sep_norm(wanted)) >= 3):
                if ocr and control.get("fragment"):
                    return None
                return 46 + (role in BUTTONS) * 3 - distance
            core_toks = re.findall(r"[\w'+]+", core)
            act_toks = re.findall(r"[\w'+]+", actual)
            if len(core_toks) >= 2 and all(t in act_toks for t in core_toks):
                extra = set(act_toks) - set(core_toks)
                if not (extra & _UNSAFE_EXTRA) and len(extra) <= 3:
                    if ocr and control.get("fragment"):
                        return None
                    return 40 + (role in BUTTONS) * 3 - distance
            return None
        if ocr and control.get("fragment"):
            return None
        return 50 + (role in BUTTONS) * 3 - distance
    if role == "password text" and "password" not in query.casefold() and not COMPOSER.search(name):
        return None
    if mode != "type" or role in BLOCKED or control.get("readonly") or NAV.search(name) or BRAND.fullmatch(name):
        return None
    search = bool(SEARCH.search(query))
    composer = bool(COMPOSER.search(name) or control.get("composer"))
    editable = control.get("editable") or role in INPUTS or (composer and control.get("focusable"))
    if not ocr and not editable:
        return None
    if not search and SEARCH.search(name):
        return None
    if search and not SEARCH.search(name) and not matches:
        return None
    if not plausible(x, y, bounds, query):
        return None
    if ocr:
        # OCR has no role information. Only accept actual placeholder phrases.
        if not re.match(r"^(?:ask\b|message\b|type (?:a|your)\b|search\b|reply\b|"
                        r"write (?:a|your)\b|send a message\b|enter (?:text|message)\b)", name):
            return None
        if not search and v < 0.35:
            return None
    elif role == "text" and not (control.get("editable") or control.get("focusable") or composer):
        return None
    if CHAT.search(query) and not composer and name and not search and not control.get("editable"):
        return None
    return (composer * 28 + bool(control.get("editable")) * 5 + exact * 12 + matches * 3
            + (1 - abs(0.5 - u)) * 4 + (0 if search else v * 8) - distance * 2)


def rank(controls, query, mode, bounds, hint=None, blocked=None, *, ocr=False, panel=False):
    best, high, tied = None, -math.inf, False
    for control in controls:
        if mode == "type" and blocked and blocked(control["px"], control["py"]):
            continue
        score = score_control(control, query, mode, bounds, hint, ocr=ocr, panel=panel)
        if score is not None and score > high:
            high, best, tied = score, control, False
        elif score is not None and score == high and mode == "click":
            tied |= (control["px"], control["py"]) != (best["px"], best["py"])
    if tied or (mode == "click" and best and blocked and blocked(best["px"], best["py"])):
        return None
    return best


_BADGE_TOK = re.compile(r"^(?:\(?\d[\d.,]*[kKmMbB+]*\)?|[•·|/>]+)$")


def ocr_candidates(words, left=0, top=0):
    def joined(a, b):
        _, _, ay, ar, ab = a
        _, bx, by, _, bb = b
        height = min(ab - ay, bb - by)
        return abs(ay + ab - by - bb) <= height and -2 <= bx - ar <= max(4, height * .65)

    for i, (word, x, y, right, bottom) in enumerate(words):
        phrase = word
        for j in range(i, min(len(words), i + 6)):
            if j > i:
                token, nx, ny, nr, nb = words[j]
                if abs(ny + nb - y - bottom) > max(14, bottom - y) or not -4 <= nx - right <= max(30, 2 * (bottom - y)):
                    break
                phrase += " " + token
                right = nr
            left_joined = (i > 0 and joined(words[i-1], words[i]) and not _BADGE_TOK.fullmatch(words[i-1][0]))
            right_joined = (j + 1 < len(words) and joined(words[j], words[j+1]) and not _BADGE_TOK.fullmatch(words[j+1][0]))
            fragment = left_joined or right_joined
            yield dict(name=phrase, role="ocr", px=left + (x + right) // 2, py=top + (y + bottom) // 2,
                       fragment=fragment)


class LinuxATSPIInspector:
    # libatspi uses one process-wide D-Bus connection.
    _busy = threading.Lock()
    _SHELL_APPS = ("plasmashell", "plasma", "xfce4-panel", "gnome-shell", "waybar", "polybar", "latte-dock", "lxqt-panel")

    def __init__(self):
        self._atspi = None
        try:
            import gi
            gi.require_version("Atspi", "2.0")
            from gi.repository import Atspi
            self._atspi = Atspi
            if hasattr(Atspi, "set_timeout"):
                Atspi.set_timeout(65, 120)
        except (ImportError, ValueError):
            pass

    @property
    def available(self):
        return self._atspi is not None

    def _active(self):
        api = self._atspi
        if api is None:
            return None
        try:
            desktop = api.get_desktop(0)
            for i in range(min(128, desktop.get_child_count())):
                app = desktop.get_child_at_index(i)
                if not app:
                    continue
                for j in range(min(64, app.get_child_count())):
                    win = app.get_child_at_index(j)
                    if win and win.get_state_set().contains(api.StateType.ACTIVE):
                        return win
        except Exception:
            return None

    def _panels(self):
        """Return visible desktop top-bar / panel / system-tray roots (e.g. KDE plasmashell)."""
        api = self._atspi
        if api is None:
            return []
        roots = []
        try:
            desktop = api.get_desktop(0)
            for i in range(min(128, desktop.get_child_count())):
                app = desktop.get_child_at_index(i)
                if not app:
                    continue
                app_name = (app.get_name() or "").casefold()
                if not any(s in app_name for s in self._SHELL_APPS):
                    continue
                for j in range(min(32, app.get_child_count())):
                    win = app.get_child_at_index(j)
                    if not win:
                        continue
                    try:
                        st = win.get_state_set()
                        if st is not None and st.contains(api.StateType.VISIBLE) and st.contains(api.StateType.SHOWING):
                            roots.append(win)
                    except Exception:
                        continue
        except Exception:
            return []
        return roots

    def controls(self, max_nodes=480, *, focused=False, timeout=.21, include_panels=False, panels_only=False):
        """One outstanding D-Bus walk at most. Discard late results, including focused text."""
        if not self._busy.acquire(blocking=False):
            return ()
        done = threading.Event()
        results = []
        deadline = time.monotonic() + timeout

        def scan():
            try:
                results.extend(self._walk(max_nodes, focused, deadline,
                                          include_panels=include_panels, panels_only=panels_only))
            finally:
                self._busy.release()
                done.set()

        threading.Thread(target=scan, name="hyperdive-atspi", daemon=True).start()
        if done.wait(timeout) and time.monotonic() <= deadline:
            return results
        return ()

    def _walk(self, max_nodes, focused, deadline=math.inf, *, include_panels=False, panels_only=False):
        api = self._atspi
        if panels_only:
            roots = [(r, False, False) for r in self._panels()]
        elif include_panels:
            roots = [(r, False, False) for r in self._panels()]
            act = self._active()
            if act is not None:
                roots.append((act, False, False))
        else:
            roots = [(self._active(), False, False)]
        stack = list(roots)
        allowed_roles = PANEL_ROLES if (panels_only or include_panels) else (INPUTS | BUTTONS)
        for _ in range(max_nodes):
            if not stack or time.monotonic() > deadline:
                break
            node, composer, nav = stack.pop()
            if not node:
                continue
            try:
                states = node.get_state_set()
                def has(key):
                    flag = getattr(api.StateType, key, None)
                    return flag is not None and states.contains(flag)
                if states is None or not has("SHOWING") or not has("VISIBLE") or has("DEFUNCT"):
                    continue
                role = (node.get_role_name() or "").casefold()
                name = (node.get_name() or "").strip()
                in_nav = nav or role in BLOCKED
                in_composer = composer or (role not in BLOCKED and bool(COMPOSER.search(name)))
                if not (has("EXPANDABLE") and not has("EXPANDED")):
                    count = min(node.get_child_count(), 96, max_nodes - len(stack))
                    for i in range(count - 1, -1, -1):
                        stack.append((node.get_child_at_index(i), in_composer, in_nav))
                if focused and not has("FOCUSED"):
                    continue
                editable = has("EDITABLE")
                if role not in allowed_roles and not (editable or (in_composer and has("FOCUSABLE"))):
                    continue
                ext = node.get_component_iface().get_extents(api.CoordType.SCREEN)
                if ext.width < 6 or ext.height < 6:
                    continue
                c = dict(name=name, role=role, px=ext.x + ext.width // 2, py=ext.y + ext.height // 2,
                         box=Bounds(ext.x, ext.y, ext.width, ext.height), editable=editable,
                         readonly=has("READ_ONLY") or nav, composer=in_composer,
                         focusable=has("FOCUSABLE"), focused=has("FOCUSED"))
                if focused and role != "password text":
                    try:
                        text = node.get_text_iface()
                        c["value"] = text.get_text(max(0, text.get_character_count() - 16384), -1)
                    except Exception:
                        pass
                yield c
                if focused:
                    return
            except Exception:
                # A disappearing window must never turn into a coordinate fallback.
                continue

    def find_control(self, tokens, hint_px=None, hint_py=None, max_nodes=480, *,
                     mode="click", bounds=None, blocked=None, focused=False,
                     include_panels=False, panels_only=False):
        hint = (hint_px, hint_py) if hint_px is not None and hint_py is not None else None
        return rank(
            self.controls(max_nodes, focused=focused, include_panels=include_panels, panels_only=panels_only),
            " ".join(tokens), mode,
            bounds or Bounds(0, 0, 1920, 1080), hint, blocked,
            panel=bool(panels_only or include_panels),
        )


@dataclass(frozen=True)
class Click:
    stamp: float
    tool: str
    px: int
    py: int
    control_name: str
    window_title: str
    frame_dhash: str
    changed: bool
    after_title: str


class ClickStagnationGuard:
    def __init__(self):
        self._recent = deque(maxlen=16)

    def record(self, px, py, changed, win_title, *, tool="hyperdive_click", control_name="",
               frame_dhash="", after_title=None, reset=False):
        self._recent.append(Click(time.monotonic(), tool, px, py, control_name, win_title,
                                  frame_dhash, bool(changed and not reset), after_title or win_title))

    def is_dead_spot(self, px, py, win_title, frame_dhash="", *, switching_tab=False):
        now = time.monotonic()
        for i, e in enumerate(reversed(self._recent)):
            if now - e.stamp > 18:
                break
            if win_title not in (e.window_title, e.after_title):
                continue
            if math.hypot(px - e.px, py - e.py) <= 45 and (i == 0 or not e.changed or
                    (not switching_tab and frame_dhash and frame_dhash == e.frame_dhash)):
                return True
        return False

    def pivot(self, reason):
        last = self._recent[-1] if self._recent else None
        return dict(ok=False, stagnation_blocked=True, state="LOOP_BREAKER_PIVOT",
                    banned_region=[last.px, last.py, 45] if last else None,
                    error=f"LOOP_BREAKER_PIVOT: {reason}",
                    next_strategy="Rescan editable controls, zoom the composer or use Tab. Never repeat the blocked click.")


def unintended_reset(before, after, target=""):
    reset = re.search(r"\bnew (?:chat|conversation|thread)\b", after, re.I)
    home = re.fullmatch(r"(?:Google )?(Gemini|ChatGPT|Claude)(?: [-—] (?:Brave|Chrome|Firefox))?", after, re.I)
    return bool(before != after and (reset or (home and home[1].casefold() in before.casefold()))
                and not re.search(r"\bnew (?:chat|conversation|thread)\b", target, re.I))


def extract_screen_labels(controls, ocr_words, bounds, limit=28):
    """Build a crisp, deduplicated list of visible clickable labels + screen positions for the AI."""
    out = []
    seen = set()

    def _add(name, role, px, py):
        clean = " ".join(str(name or "").split()).strip()
        if not clean or len(clean) < 2 or len(clean) > 40 or _BADGE_TOK.fullmatch(clean):
            return
        if role == "password text":
            return
        key = clean.casefold()
        if key in seen:
            return
        seen.add(key)
        u, v = bounds.unit(px, py)
        out.append({"label": clean, "role": role, "px": int(px), "py": int(py), "x": round(u * 1000), "y": round(v * 1000)})

    for c in (controls or ()):
        if bounds.contains(c["px"], c["py"]):
            _add(c.get("name"), c.get("role", "control"), c["px"], c["py"])
            if len(out) >= limit:
                return out

    # Group OCR words into clean horizontal phrases (1-3 words) favoring header/nav/buttons
    if ocr_words:
        i = 0
        n = len(ocr_words)
        while i < n and len(out) < limit:
            w0, x0, y0, r0, b0 = ocr_words[i]
            phrase = w0
            r_cur = r0
            j = i + 1
            while j < min(n, i + 3):
                wj, xj, yj, rj, bj = ocr_words[j]
                if _BADGE_TOK.fullmatch(wj):
                    break
                h = max(10, b0 - y0)
                if abs((yj + bj) - (y0 + b0)) <= h and -3 <= (xj - r_cur) <= max(18, int(h * 1.1)):
                    phrase += " " + wj
                    r_cur = rj
                    j += 1
                else:
                    break
            px = bounds.left + (x0 + r_cur) // 2
            py = bounds.top + (y0 + b0) // 2
            if bounds.contains(px, py) and re.search(r"[a-zA-Z\u0900-\u097F]{2,}", phrase):
                _add(phrase, "ocr", px, py)
            i = j
    return out
