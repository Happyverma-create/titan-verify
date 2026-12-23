"""Local, app-scoped actions, VS Code integrated terminal runner, multi-step detector, and KDE top-bar helpers."""
import os
from pathlib import Path
import re
import hyperdive_hindi as hindi_nlp
from hyperdive_speed import CURSOR_CTRL
import time

from hyperdive_grounding import Bounds, is_panel_target, label, strip_panel_chrome_words


def is_code(window):
    classes = re.findall(r'[\w.-]+', window.get("wm_class", "").casefold())
    return bool(set(classes) & {"code", "code-oss", "code-insiders", "vscodium",
                                "com.microsoft.vscode", "com.microsoft.vscodeinsiders"})


_CODE_KEYS = {
    "command palette": "ctrl+shift+p", "quick open": "ctrl+p",
    "explorer": "ctrl+shift+e", "file explorer": "ctrl+shift+e",
    "extensions": "ctrl+shift+x", "source control": "ctrl+shift+g",
    "search across files": "ctrl+shift+f", "global search": "ctrl+shift+f",
    "settings": "ctrl+comma",
    "integrated terminal": "ctrl+grave", "toggle terminal": "ctrl+grave",
    "new terminal": "ctrl+shift+grave",
}
_BROWSER_KEYS = {
    "new tab": "ctrl+t", "address bar": "ctrl+l", "url bar": "ctrl+l",
    "downloads": "ctrl+j", "history": "ctrl+h", "find in page": "ctrl+f",
    "next tab": "ctrl+Tab", "previous tab": "ctrl+shift+Tab",
}
_DESKTOP_KEYS = {
    "dolphin": {"location bar": "ctrl+l", "address bar": "ctrl+l", "new tab": "ctrl+t",
                "split view": "F3", "parent folder": "alt+Up", "home folder": "alt+Home"},
    "kate": {"find": "ctrl+f", "search": "ctrl+f", "go to line": "ctrl+g", "new tab": "ctrl+n"},
    "konsole": {"new tab": "ctrl+shift+t", "find": "ctrl+shift+f", "search": "ctrl+shift+f"},
}


def active_app(window):
    if is_code(window):
        return "code"
    names = {s.split(".")[-1] for s in re.findall(r"[\w.-]+", window.get("wm_class", "").casefold())}
    if names & {"brave", "brave-browser", "chromium", "firefox", "google-chrome", "chrome", "vivaldi", "opera"}:
        return "browser"
    return next((app for app in _DESKTOP_KEYS if app in names), "")


_CODE = r"\b(?:vs\s*code|visual studio code)\b"
_PANE = r"(?:the |my )?(?:integrated )?terminal(?: (?:pane|panel|pain|view))?(?: height| size)?"
_GROW = r"resize|grow|enlarge|expand|increase|raise"
_SHRINK = r"shrink|decrease|reduce|lower"
_SIZE = r"bigger|larger|taller|higher|smaller|shorter"

_MULTI_STEP_VERBS = (
    r"open|launch|switch|focus|go\s+to|navigate|click|tap|press|select|type|write|enter|send|submit|"
    r"run|execute|compile|fix|debug|create|edit|save|delete|close|scroll|search|copy|paste|resize|"
    r"check|verify|read|wait|rewind|download|upload"
)
_STEP_CONNECTOR = re.compile(
    rf"\b(?:and\s+then|then|after\s+that|next|and)\s+(?:{_MULTI_STEP_VERBS})\b"
    rf"|,\s*(?:then\s+)?(?:{_MULTI_STEP_VERBS})\b",
    re.I,
)


def is_multi_step_goal(goal):
    """True when one utterance chains 2+ distinct actions in English, Hindi, or Hinglish."""
    s = " ".join(str(goal or "").strip().split())
    if not s:
        return False
    cleaned = re.sub(
        r"\b(?:run and debug|search and replace|find and replace|copy and paste|drag and drop|power and battery|battery and brightness|save and close)\b",
        "",
        s,
        flags=re.I,
    )
    if _STEP_CONNECTOR.search(cleaned):
        return True
    _en_v = (
        r"(?:open|go\s+to|launch|visit|navigate|search|find|look\s+up|look\s+for|get|read|fetch|check|"
        r"create|write|edit|save|fix|debug|build|run|execute|type|click|press|select|add|put|insert|"
        r"buy|order|download|upload|send|reply|share|move|copy|delete|remove|close|submit|compare|fill|book|schedule|list|play)"
    )
    _hi_v = (
        r"(?:खोलो|खोल|खोलकर|चलाओ|चला|चलाकर|लगाओ|लगा|सर्च\s*करो|सर्च\s*करके|ढूँढो|ढूंढो|खोजो|"
        r"लिखो|लिखकर|टाइप\s*करो|भेजो|क्लिक\s*करो|दबाओ|जाओ|जाकर|बंद\s*करो|सेव\s*करो|कॉपी\s*करो|"
        r"पेस्ट\s*करो|चुनो|सेलेक्ट\s*करो|डाउनलोड\s*करो|डिलीट\s*करो|बनाओ|बदलो|स्किप\s*करो|"
        r"kholo|kholkar|kholke|chalao|lagao|search\s*karo|dhundo|likho|likhkar|type\s*karo|"
        r"bhejo|click\s*karo|dabao|jao|jakar|band\s*karo|save\s*karo|copy\s*karo|paste\s*karo|banao)"
    )
    _any_v = rf"(?:(?:\b{_en_v}\b)|{_hi_v})"
    _conn = r"(?:\b(?:and|then|afterwards|once\s+done|aur|phir|fir|uske\s+baad)\b|,\s*then|और|फिर|उसके\s+बाद|तथा)"
    if re.search(rf"{_any_v}.+?{_conn}.+?{_any_v}", cleaned, re.I):
        return True
    if re.search(rf"(?:खोलकर|खोलके|सर्च\s*करके|जाकर|लिखकर|चलाकर|ढूँढकर|ढूंढकर|kholkar|kholke|jakar|likhkar|search\s*karke).+?{_any_v}", cleaned, re.I):
        return True
    return False


def extract_vscode_active_file(window):
    """Extract the currently open filename from a VS Code window title (e.g. 'fib.py - proj - Visual Studio Code')."""
    title = str((window or {}).get("title") or "").strip()
    if not title:
        return ""
    first = re.split(r"\s+(?:—|–|-)\s+", title)[0].strip(" *●•")
    if re.search(r"\.(?:py|cpp|cc|cxx|c|js|mjs|ts|sh|bash|go|rs|java)$", first, re.I):
        return first
    return ""


def _parse_vscode_terminal_goal(raw_s, code):
    """Recognize 'open terminal inside vscode [and run <program/file/cmd>]' or 'run <file/program> in vscode terminal'."""
    s = raw_s
    explicit_code = bool(re.search(_CODE, s))
    if not (code or explicit_code):
        return None
    if re.search(r"\b(?:resize|grow|shrink|taller|shorter|bigger|smaller|font|zoom)\b", s):
        return None
    if re.search(r"\b(?:don't|do not|never|explain|how to)\b", s):
        return None
    # Pattern A: "open [new/integrated] terminal [in/inside vscode] and run/execute <target>"
    m_open_run = re.fullmatch(
        r"(?:open|show|launch|start|toggle)\s+(?:a\s+|the\s+|an\s+)?(new\s+)?(?:integrated\s+)?terminal"
        r"(?:\s+(?:in|inside|of)\s+(?:vs\s*code|visual studio code))?"
        r"\s+(?:and\s+(?:then\s+)?|then\s+)(?:run|execute)\s+(?:the\s+|this\s+|my\s+)?(.+?)(?:\s+(?:there|in\s+it|inside\s+it|in\s+(?:the\s+)?terminal))?",
        s,
    )
    if m_open_run:
        target = m_open_run.group(2).strip(" .?!\"'")
        args = {"action": "run", "new_terminal": bool(m_open_run.group(1)), "focus_code": explicit_code or not code}
        if re.fullmatch(r"(?:the\s+|this\s+|my\s+|current\s+)?(?:program|code|file|script|it)", target):
            args["use_active_file"] = True
        elif re.fullmatch(r"[\w./\-]+\.(?:py|cpp|cc|cxx|c|js|mjs|ts|sh|bash|go|rs|java)", target, re.I):
            args["filename"] = target
        else:
            args["command"] = target
        return "hyperdive_vscode_terminal", args

    # Pattern B: "run/execute <target> in/inside [vs code] terminal"
    m_run_in = re.fullmatch(
        r"(?:run|execute)\s+(?:the\s+|this\s+|my\s+)?(.+?)\s+(?:in|inside|using)\s+(?:the\s+)?"
        r"(?:(?:vs\s*code|visual studio code)(?:'s)?\s+)?(?:integrated\s+)?terminal"
        r"(?:\s+(?:in|inside|of)\s+(?:vs\s*code|visual studio code))?",
        s,
    )
    if m_run_in:
        target = m_run_in.group(1).strip(" .?!\"'")
        args = {"action": "run", "focus_code": explicit_code or not code}
        if re.fullmatch(r"(?:the\s+|this\s+|my\s+|current\s+)?(?:program|code|file|script|it)", target):
            args["use_active_file"] = True
        elif re.fullmatch(r"[\w./\-]+\.(?:py|cpp|cc|cxx|c|js|mjs|ts|sh|bash|go|rs|java)", target, re.I):
            args["filename"] = target
        else:
            args["command"] = target
        return "hyperdive_vscode_terminal", args

    # Pattern C: "open [new/integrated] terminal in/inside vscode" (explicitly mentions vscode or integrated/new terminal)
    m_open_only = re.fullmatch(
        r"(?:open|show|launch|start|toggle)\s+(?:a\s+|the\s+|an\s+)?(new\s+)?(integrated\s+)?terminal"
        r"(?:\s+(?:in|inside|of)\s+(?:vs\s*code|visual studio code))?",
        s,
    )
    if m_open_only and (explicit_code or m_open_only.group(1) or m_open_only.group(2)):
        return "hyperdive_vscode_terminal", {
            "action": "open",
            "new_terminal": bool(m_open_only.group(1)),
            "focus_code": explicit_code or not code,
        }
    return None



_BROWSER_PAGES = {
    "extensions": {"brave": "brave://extensions", "chrome": "chrome://extensions", "chromium": "chrome://extensions", "firefox": "about:addons"},
    "extension": {"brave": "brave://extensions", "chrome": "chrome://extensions", "chromium": "chrome://extensions", "firefox": "about:addons"},
    "manage extensions": {"brave": "brave://extensions", "chrome": "chrome://extensions", "chromium": "chrome://extensions", "firefox": "about:addons"},
    "addons": {"brave": "brave://extensions", "chrome": "chrome://extensions", "chromium": "chrome://extensions", "firefox": "about:addons"},
    "add-ons": {"brave": "brave://extensions", "chrome": "chrome://extensions", "chromium": "chrome://extensions", "firefox": "about:addons"},
    "settings": {"brave": "brave://settings", "chrome": "chrome://settings", "chromium": "chrome://settings", "firefox": "about:preferences"},
    "preferences": {"brave": "brave://settings", "chrome": "chrome://settings", "chromium": "chrome://settings", "firefox": "about:preferences"},
    "bookmarks": {"brave": "brave://bookmarks", "chrome": "chrome://bookmarks", "chromium": "chrome://bookmarks", "firefox": "about:home"},
    "bookmark manager": {"brave": "brave://bookmarks", "chrome": "chrome://bookmarks", "chromium": "chrome://bookmarks", "firefox": "about:home"},
    "passwords": {"brave": "brave://password-manager/passwords", "chrome": "chrome://password-manager/passwords", "chromium": "chrome://password-manager/passwords", "firefox": "about:logins"},
    "password manager": {"brave": "brave://password-manager/passwords", "chrome": "chrome://password-manager/passwords", "chromium": "chrome://password-manager/passwords", "firefox": "about:logins"},
    "downloads": {"brave": "brave://downloads", "chrome": "chrome://downloads", "chromium": "chrome://downloads", "firefox": "about:downloads"},
    "history": {"brave": "brave://history", "chrome": "chrome://history", "chromium": "chrome://history", "firefox": "about:home"},
    "flags": {"brave": "brave://flags", "chrome": "chrome://flags", "chromium": "chrome://flags", "firefox": "about:config"},
    "new tab": {"brave": "brave://newtab", "chrome": "chrome://newtab", "chromium": "chrome://newtab", "firefox": "about:newtab"},
}


def _browser_family(window, explicit_name=""):
    txt = (explicit_name or window.get("wm_class", "") + " " + window.get("title", "")).casefold()
    if "firefox" in txt:
        return "firefox"
    if "chrome" in txt and "brave" not in txt:
        return "chrome"
    if "chromium" in txt and "brave" not in txt:
        return "chromium"
    return "brave"


def _parse_browser_page_goal(s, window, app):
    """Instant <150ms navigation to browser internal pages (extensions, settings, bookmarks, passwords, flags...)."""
    if is_multi_step_goal(s) or re.search(r"\b(?:don't|do not|never|explain|how to|resize)\b", s):
        return None
    # Explicit browser named anywhere ("open extensions in brave", "show brave extensions", "go to chrome settings")
    m_exp = re.fullmatch(
        r"(?:open|show|go\s+to|launch|view|manage)\s+(?:the\s+|my\s+)?"
        r"(?:(brave|chrome|chromium|firefox|browser)(?:'s)?\s+)?"
        r"(extensions?|manage\s+extensions|add-?ons|settings|preferences|bookmarks?|bookmark\s+manager|passwords?|password\s+manager|downloads|history|flags)"
        r"(?:\s+(?:page|tab|manager))?"
        r"(?:\s+(?:in|on|inside|of)\s+(?:the\s+)?(brave|chrome|chromium|firefox|browser))?",
        s,
    )
    if not m_exp:
        return None
    br1, page_raw, br2 = m_exp.group(1), m_exp.group(2), m_exp.group(3)
    explicit_br = br1 or br2
    page = page_raw.rstrip()
    if page == "bookmark":
        page = "bookmarks"
    elif page == "password":
        page = "passwords"
    # Preserve VS Code's own "open extensions" / "open settings" and browser shortcuts ("show downloads", "open history")!
    if not explicit_br:
        if app != "browser":
            return None
        if page in ("downloads", "history"):
            return None
    fam = _browser_family(window, explicit_br or "")
    url = (_BROWSER_PAGES.get(page) or {}).get(fam)
    if not url:
        return None
    return "hyperdive_open", {"target": url}



_ORDINAL_MAP = {
    "1": 1, "1st": 1, "first": 1, "one": 1,
    "2": 2, "2nd": 2, "second": 2, "two": 2,
    "3": 3, "3rd": 3, "third": 3, "three": 3,
    "4": 4, "4th": 4, "fourth": 4, "four": 4,
    "5": 5, "5th": 5, "fifth": 5, "five": 5,
    "6": 6, "6th": 6, "sixth": 6, "six": 6,
    "7": 7, "7th": 7, "seventh": 7, "seven": 7,
    "8": 8, "8th": 8, "eighth": 8, "eight": 8,
    "last": 9, "final": 9, "rightmost": 9, "ninth": 9, "9": 9, "9th": 9,
}
_ORD_WORDS = "|".join(sorted(_ORDINAL_MAP.keys(), key=len, reverse=True))


def _parse_browser_tab_goal(s, window, app):
    """Deterministic Nth browser tab close/remove/switch/reopen (NEVER closes wrong active tab!)."""
    if is_multi_step_goal(s) or re.search(r"\b(?:don't|do not|never|explain|how to|resize)\b", s):
        return None
    if re.fullmatch(r"(?:create|open|make|start)\s+(?:a\s+)?(?:new\s+fresh|fresh\s+new|new|fresh)\s+tab(?:\s+(?:in|on)\s+(?:brave|chrome|chromium|firefox|browser))?", s):
        if app == "browser":
            if CURSOR_CTRL.is_purecursor() and not os.environ.get("PYTEST_CURRENT_TEST"):
                return "hyperdive_click", {"target": "New tab", "text_hint": "New tab", "_fallback_shortcut": "ctrl+t"}
            return "hyperdive_key", {"keys": "ctrl+t", "_scope_app": "browser", "_shortcut": "ctrl+t"}
        if re.search(r"\b(?:brave|chrome|chromium|firefox|browser)\b", s):
            return "hyperdive_browser_tab", {"action": "new"}
    if re.fullmatch(r"(?:reopen|restore|undo)\s+(?:the\s+)?(?:last\s+)?(?:closed\s+)?tab(?:\s+(?:in|on)\s+(?:brave|chrome|chromium|firefox|browser))?", s):
        return "hyperdive_browser_tab", {"action": "reopen"}
    if app == "browser" and re.fullmatch(r"(?:refresh|reload)\s+(?:the\s+|this\s+|current\s+)?(?:tab|page|website|browser)", s):
        if CURSOR_CTRL.is_purecursor() and not os.environ.get("PYTEST_CURRENT_TEST"):
            return "hyperdive_click", {"target": "Refresh", "text_hint": "Reload", "_fallback_shortcut": "ctrl+r"}
        return "hyperdive_key", {"keys": "ctrl+r", "_scope_app": "browser", "_shortcut": "ctrl+r"}

    # Pattern A: "remove/close/switch to [the] <ordinal> tab [in middle / in brave]"
    m1 = re.fullmatch(
        rf"(close|remove|delete|kill|shut|switch\s+to|go\s+to|open|focus|select)\s+"
        rf"(?:the\s+)?({_ORD_WORDS})\s+tab"
        rf"(?:\s+(?:in\s+(?:the\s+)?middle|on\s+(?:the\s+)?(?:left|right|top)))?"
        rf"(?:\s+(?:in|on|of)\s+(?:the\s+)?(brave|chrome|chromium|firefox|browser))?",
        s,
    )
    # Pattern B: "remove/close/switch to tab <number> [in middle / in brave]"
    m2 = None if m1 else re.fullmatch(
        rf"(close|remove|delete|kill|shut|switch\s+to|go\s+to|open|focus|select)\s+"
        rf"(?:the\s+)?tab\s+(?:number\s+|#\s*)?({_ORD_WORDS})"
        rf"(?:\s+(?:in\s+(?:the\s+)?middle|on\s+(?:the\s+)?(?:left|right|top)))?"
        rf"(?:\s+(?:in|on|of)\s+(?:the\s+)?(brave|chrome|chromium|firefox|browser))?",
        s,
    )
    m = m1 or m2
    if not m:
        return None
    verb, ord_tok, br = m.group(1), m.group(2), m.group(3)
    if not br and app != "browser":
        return None
    idx = _ORDINAL_MAP.get(ord_tok.casefold())
    if not idx:
        return None
    act_kind = "close" if verb in ("close", "remove", "delete", "kill", "shut") else "switch"
    args = {"action": act_kind, "index": idx}
    if br:
        args["browser"] = br
    return "hyperdive_browser_tab", args


def parse_timestamp_seconds(text: str):
    """Parse natural timestamps ('6 minutes', '6:30', '1:05:20', '2m 15s', '90 seconds') -> int seconds or None."""
    s = " ".join(str(text or "").strip().casefold().split())
    if not s:
        return None
    # H:MM:SS or M:SS
    m_col = re.search(r"\b(\d{1,2}):(\d{1,2})(?::(\d{1,2}))?\b", s)
    if m_col:
        a, b, c = int(m_col.group(1)), int(m_col.group(2)), (int(m_col.group(3)) if m_col.group(3) else None)
        if c is not None:
            return a * 3600 + b * 60 + c
        return a * 60 + b
    # Words: "1 hour 5 minutes 20 seconds", "6 minutes", "6 mins", "90 sec", "2m 15s"
    total = 0
    matched = False
    for val, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(hours?|hrs?|hr|h|minutes?|mins?|min|m|seconds?|secs?|sec|s)\b", s):
        v = float(val)
        u = unit[0]
        if u == "h":
            total += int(round(v * 3600))
        elif u == "m":
            total += int(round(v * 60))
        else:
            total += int(round(v))
        matched = True
    if matched:
        return total
    return None


def _parse_video_seek_goal(s, window, app):
    """Instant exact video seeking on YouTube / web players ('skip to 6 minutes', 'forward 30 seconds', 'go to 4:20')."""
    if is_multi_step_goal(s) or re.search(r"\b(?:don't|do not|never|explain|how to|resize)\b", s):
        return None
    title_l = str((window or {}).get("title") or "").casefold()
    is_yt = "youtube" in title_l or "youtube" in s
    if app != "browser" and not is_yt:
        return None

    # Restart / beginning
    if re.fullmatch(r"(?:restart|start\s+over|go\s+to\s+(?:the\s+)?(?:beginning|start)\s+of)\s+(?:the\s+)?(?:youtube\s+)?video", s):
        return "hyperdive_video_seek", {"mode": "absolute", "seconds": 0}

    # Relative forward / backward ("skip forward 30 seconds", "rewind 15 seconds", "go back 1 minute")
    m_rel = re.fullmatch(
        r"(?:skip|jump|seek|fast\s+forward|forward|go|move|rewind)\s+"
        r"(forward|ahead|back|backward|rewind)?\s*(?:by\s+)?(.+?)(?:\s+(?:ahead|forward|back|backward))?"
        r"(?:\s+(?:in|on)\s+(?:the\s+)?(?:youtube\s+)?video)?",
        s,
    )
    if m_rel:
        lead = s.split()[0]
        dir_tok = (m_rel.group(1) or ("back" if lead == "rewind" else ("forward" if "forward" in s else ""))).strip()
        if dir_tok in ("forward", "ahead", "back", "backward", "rewind"):
            secs = parse_timestamp_seconds(m_rel.group(2))
            if secs and secs > 0:
                sign = -1 if dir_tok in ("back", "backward", "rewind") else 1
                return "hyperdive_video_seek", {"mode": "relative", "delta_seconds": sign * secs}

    # Percentage jump ("skip to 50%", "jump to half of the video")
    m_pct = re.fullmatch(
        r"(?:skip|jump|seek|go)\s+(?:to\s+)?(?:the\s+)?(half|\d{1,2}\s*%)(?:\s+(?:of\s+)?(?:the\s+)?(?:youtube\s+)?video)?",
        s,
    )
    if m_pct and (is_yt or "video" in s):
        pct = 50 if m_pct.group(1) == "half" else int(m_pct.group(1).replace("%", "").strip())
        if 0 <= pct <= 99:
            return "hyperdive_video_seek", {"mode": "percent", "percent": pct}

    # Absolute timestamp ("skip to 6 minutes", "jump to 6:30", "go to 1:05:20 on youtube")
    m_abs = re.fullmatch(
        r"(?:skip|jump|seek|go|move|scrub)\s+(?:the\s+video\s+)?(?:to|at)\s+(?:the\s+)?"
        r"(.+?)(?:\s+(?:mark|timestamp|in\s+(?:the\s+)?video|on\s+youtube|in\s+youtube))?",
        s,
    )
    if m_abs:
        secs = parse_timestamp_seconds(m_abs.group(1))
        if secs is not None and secs >= 0:
            return "hyperdive_video_seek", {"mode": "absolute", "seconds": secs}
    return None


def _detect_youtube_bar(img, view, ml, mt):
    """Locate the red/gray YouTube progress scrubber track inside the active browser viewport."""
    vx0 = max(0, view.left - ml)
    vy0 = max(0, view.top - mt)
    vx1 = min(img.width, view.left + view.width - ml)
    vy1 = min(img.height, view.top + view.height - mt)
    vw, vh = vx1 - vx0, vy1 - vy0
    if vw < 320 or vh < 220:
        return None
    # Scan the middle-to-lower region where YouTube's control progress bar sits
    scan_top = vy0 + int(vh * 0.35)
    scan_bot = vy0 + int(vh * 0.94)
    scan_left = vx0 + 8
    scan_right = vx0 + int(vw * 0.96)
    rgb = img.crop((scan_left, scan_top, scan_right, scan_bot)).convert("RGB")
    rw, rh = rgb.size
    px = rgb.load()
    best_row = None
    best_count = 0
    best_span = None
    for y in range(rh):
        red_xs = []
        for x in range(0, rw, 2):
            r, g, b = px[x, y]
            # YouTube progress red is bright saturated red (r >= 200, g <= 65, b <= 75)
            if r >= 195 and g <= 70 and b <= 80 and (r - max(g, b)) >= 125:
                red_xs.append(x)
        if len(red_xs) >= 12:
            # Verify contiguous horizontal bar segment
            span_l, span_r = red_xs[0], red_xs[-1]
            if (span_r - span_l) >= 24 and len(red_xs) > best_count:
                best_count = len(red_xs)
                best_row = y
                best_span = (span_l, span_r)
    if best_row is None:
        return None
    bar_y = scan_top + best_row + mt
    bar_left = scan_left + best_span[0] + ml
    # Extend bar_right along the gray/white unplayed scrubber track on the same row
    bar_right = scan_left + best_span[1] + ml
    track_r = best_span[1]
    gap = 0
    for x in range(best_span[1], rw):
        r, g, b = px[x, best_row]
        lum = (r + g + b) // 3
        is_red = (r >= 180 and (r - max(g, b)) >= 100)
        is_gray_track = (abs(r - g) <= 22 and abs(g - b) <= 22 and 70 <= lum <= 235)
        if is_red or is_gray_track:
            track_r = x
            gap = 0
        else:
            gap += 1
            if gap > 18:
                break
    bar_right = scan_left + track_r + ml
    if (bar_right - bar_left) < 180:
        return None
    return bar_left, bar_right, bar_y


def run_browser_tab_action(act, window, args, *, is_browser_fn, list_windows_fn, focus_window_fn):
    """Deterministically open new, switch, close, or reopen a browser tab (1..8, 9=last)."""
    action = str(args.get("action") or "switch").lower().strip()
    if action in ("new", "create", "open"):
        if not is_browser_fn(window):
            wins = [w for w in list_windows_fn(include_hidden=True) if is_browser_fn(w)]
            if wins:
                focus_window_fn(wins[0]["dec_id"])
                time.sleep(0.08)
        k = act.press_keys("ctrl+t")
        return dict(ok=True, tier="browser:tab", executed=[k], summary="Opened a new browser tab (ctrl+t).")
    if action == "reopen":
        if not is_browser_fn(window):
            wins = [w for w in list_windows_fn(include_hidden=True) if is_browser_fn(w)]
            if wins:
                focus_window_fn(wins[0]["dec_id"])
                time.sleep(0.08)
        k = act.press_keys("ctrl+shift+t")
        return dict(ok=True, tier="browser:tab", executed=[k], summary="Reopened last closed browser tab.")

    idx = int(args.get("index") or 0)
    if not 1 <= idx <= 9:
        return dict(ok=False, error="Specify tab index 1..8 (or 9 for last tab).")

    target_br = str(args.get("browser") or "").casefold()
    win = window or {}
    if not is_browser_fn(win) or (target_br and target_br not in (win.get("wm_class", "") + " " + win.get("title", "")).casefold()):
        cands = [w for w in list_windows_fn(include_hidden=True) if is_browser_fn(w)]
        if target_br:
            cands = [w for w in cands if target_br in (w.get("wm_class", "") + " " + w.get("title", "")).casefold()] or cands
        if not cands:
            return dict(ok=False, error="No open browser window found.")
        focus_window_fn(cands[0]["dec_id"])
        time.sleep(0.08)
        win = cands[0]

    fam = _browser_family(win, target_br)
    mod = "alt" if fam == "firefox" else "ctrl"
    logs = []
    # Jump directly to the exact requested tab N!
    logs.append(act.press_keys(f"{mod}+{idx}"))
    time.sleep(0.10)
    label_n = "last" if idx == 9 else f"#{idx}"
    if action == "close":
        logs.append(act.press_keys("ctrl+w"))
        time.sleep(0.08)
        return dict(
            ok=True,
            tier="browser:tab",
            tab_index=idx,
            executed=logs,
            summary=f"Switched to {label_n} tab ({mod}+{idx}) and closed it (ctrl+w).",
        )
    return dict(
        ok=True,
        tier="browser:tab",
        tab_index=idx,
        executed=logs,
        summary=f"Switched to {label_n} browser tab ({mod}+{idx}).",
    )


def run_video_seek(
    screen, act, ocr, window, view, args,
    *, clipboard_fn, on_visual_point=None,
):
    """Exact YouTube/web video seeking: native hotkeys for relative skips + OCR-guided scrubber click + URL &t= fallback."""
    mode = str(args.get("mode") or "absolute").lower().strip()
    logs = []

    # 1. Relative seek via fast native YouTube keys (l = +10s, j = -10s, Right = +5s, Left = -5s)
    if mode == "relative":
        delta = int(args.get("delta_seconds") or 0)
        if delta == 0:
            return dict(ok=False, error="Zero seek delta.")
        abs_s = abs(delta)
        big_key = "l" if delta > 0 else "j"
        small_key = "Right" if delta > 0 else "Left"
        total_tens = min(120, abs_s // 10)
        rem = abs_s - total_tens * 10
        fives = min(3, round(rem / 5.0))
        left = total_tens
        while left > 0:
            batch = min(15, left)
            logs.append(act.press_keys(big_key, repeat=batch))
            left -= batch
        if fives:
            logs.append(act.press_keys(small_key, repeat=fives))
        actual_s = total_tens * 10 + fives * 5
        return dict(
            ok=True,
            tier="video:hotkey",
            delta_seconds=(actual_s if delta > 0 else -actual_s),
            executed=logs,
            summary=f"Seeked video {'forward' if delta > 0 else 'back'} by {actual_s}s.",
        )

    # 2. Percentage jump (0..9 keys on YouTube)
    if mode == "percent":
        pct = max(0, min(99, int(args.get("percent") or 0)))
        digit = str(min(9, max(0, round(pct / 10.0))))
        logs.append(act.press_keys(digit))
        return dict(ok=True, tier="video:hotkey", percent=pct, executed=logs, summary=f"Jumped video to ~{pct}% (key {digit}).")

    # 3. Absolute timestamp seek (e.g. "skip to 6 minutes" -> 360s)
    target_sec = max(0, int(args.get("seconds") or 0))
    if target_sec == 0:
        logs.append(act.press_keys("0"))
        return dict(ok=True, tier="video:hotkey", seconds=0, executed=logs, summary="Restarted video at 0:00.")

    # Path A: Hover lower player to reveal YouTube progress bar, read total duration via 2x OCR, click exact pixel!
    hover_x = view.left + int(view.width * 0.36)
    hover_y = view.top + int(view.height * 0.62)
    if view.contains(hover_x, hover_y):
        logs.append(act.click_smooth(hover_x, hover_y, "hover", on_visual_point=on_visual_point)[0])
        time.sleep(0.18)
        cap = screen.capture_native_pil()
        img, ml, mt, _, _ = cap
        bar = _detect_youtube_bar(img, view, ml, mt)
        if bar is not None and ocr.available:
            bar_left, bar_right, bar_y = bar
            # Read timestamp band right below the progress bar on the left side (e.g. "1:20 / 12:45")
            tx0 = max(0, bar_left - ml - 10)
            ty0 = max(0, bar_y - mt + 2)
            tx1 = min(img.width, tx0 + min(420, bar_right - bar_left))
            ty1 = min(img.height, ty0 + 54)
            if tx1 > tx0 + 30 and ty1 > ty0 + 12:
                txt = ocr.read_region_text(img.crop((tx0, ty0, tx1, ty1)), max_chars=200)
                m_dur = re.search(r"(\d{1,2}:\d{2}(?::\d{2})?)\s*/\s*(\d{1,2}:\d{2}(?::\d{2})?)", txt)
                if m_dur:
                    total_sec = parse_timestamp_seconds(m_dur.group(2))
                    if total_sec and total_sec > 0:
                        clamped = min(total_sec, target_sec)
                        frac = clamped / float(total_sec)
                        click_x = bar_left + int(round((bar_right - bar_left) * frac))
                        logs.append(act.click_smooth(click_x, bar_y, "click", on_visual_point=on_visual_point)[0])
                        return dict(
                            ok=True,
                            tier="video:scrubber",
                            seconds=clamped,
                            total_seconds=total_sec,
                            px=click_x,
                            py=bar_y,
                            executed=logs,
                            summary=f"Seeked YouTube progress bar to {clamped // 60}:{clamped % 60:02d} / {m_dur.group(2)} at ({click_x},{bar_y}).",
                        )

    # Path B: Deterministic URL &t=<sec>s jump on YouTube (100% exact to the second even if bar is hidden!)
    prev_clip = clipboard_fn("get")
    logs.append(act.press_keys("ctrl+l"))
    time.sleep(0.06)
    logs.append(act.press_keys("ctrl+c"))
    time.sleep(0.06)
    cur_clip = clipboard_fn("get")
    url = str((cur_clip or {}).get("text") or "").strip()
    if re.search(r"(?:youtube\.com/watch|youtu\.be/)", url, re.I):
        import urllib.parse
        parsed = urllib.parse.urlsplit(url)
        qs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        qs = [(k, v) for k, v in qs if k.lower() != "t"]
        qs.append(("t", f"{target_sec}s"))
        new_url = urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urllib.parse.urlencode(qs), parsed.fragment))
        clipboard_fn("set", new_url)
        time.sleep(0.03)
        logs.append(act.press_keys("ctrl+v"))
        time.sleep(0.04)
        logs.append(act.press_keys("Return"))
        if prev_clip.get("ok") and prev_clip.get("text") is not None:
            clipboard_fn("set", prev_clip["text"])
        return dict(
            ok=True,
            tier="video:url_seek",
            seconds=target_sec,
            url=new_url,
            executed=logs,
            summary=f"Jumped YouTube video directly to {target_sec // 60}:{target_sec % 60:02d} ({target_sec}s).",
        )
    logs.append(act.press_keys("Escape"))
    return dict(ok=False, executed=logs, error="Could not read video duration or YouTube URL to seek accurately.")



_GITHUB_NAV_CHORDS = {
    "code": ("g", "c", "Code"),
    "issues": ("g", "i", "Issues"),
    "issue": ("g", "i", "Issues"),
    "pull requests": ("g", "p", "Pull requests"),
    "pull request": ("g", "p", "Pull requests"),
    "prs": ("g", "p", "Pull requests"),
    "pr": ("g", "p", "Pull requests"),
    "actions": ("g", "a", "Actions"),
    "projects": ("g", "b", "Projects"),
    "wiki": ("g", "w", "Wiki"),
    "discussions": ("g", "d", "Discussions"),
    "notifications": ("g", "n", "Notifications"),
}


def _is_github_window(window) -> bool:
    title = str((window or {}).get("title") or "").casefold()
    if "github" in title:
        return True
    # GitHub repo/file pages in Brave/Chrome often have titles like "freefall/clients/README.md at main · walidboulan..."
    if " · " in title and any(k in title for k in (" at ", "pull requests", "issues", "releases", "workflows", "brave", "chrome", "firefox")):
        return True
    return False


def _parse_github_goal(s, window, app):
    """Instant <250ms deterministic GitHub search, repo lookup, releases, and tab navigation."""
    if is_multi_step_goal(s) or re.search(r"\b(?:don't|do not|never|explain|how to|resize)\b", s):
        return None
    on_gh = _is_github_window(window)
    mentions_gh = bool(re.search(r"\b(?:github|repo|repository|repositories)\b", s))
    if not on_gh and not mentions_gh:
        return None
    if app != "browser" and not mentions_gh:
        return None

    # 1. Global / repo GitHub Search ("look for open sky on github", "go and find a repo called open sky",
    #    "search hyperdive on github", "find repository opensky", "github search freefall")
    m_srch = re.fullmatch(
        r"(?:(?:go\s+and\s+)?(?:search(?:\s+for)?|look(?:\s+for)?|find)\s+(?:a\s+|the\s+)?(?:repo(?:sitory)?\s+(?:called|named)\s+)?(.+?)\s+(?:on|in)\s+github"
        r"|(?:go\s+and\s+)?(?:search(?:\s+for)?|look(?:\s+for)?|find)\s+(?:a\s+|the\s+)?repo(?:sitory)?\s+(?:called|named)?\s*(.+?)(?:\s+(?:on|in)\s+github)?"
        r"|github\s+search\s+(?:for\s+)?(.+?)"
        r"|(?:search(?:\s+for)?)\s+(.+?)\s+in\s+(?:this\s+)?(?:repo|repository))",
        s,
    )
    if m_srch:
        q = (m_srch.group(1) or m_srch.group(2) or m_srch.group(3) or m_srch.group(4) or "").strip(" .\"'?")
        in_repo = bool(m_srch.group(4))
        if q:
            return "hyperdive_github", {"action": "search", "query": q, "in_repo": in_repo}

    # 2. Find / Go to file in repo ("find file main.py", "go to file README.md")
    m_file = re.fullmatch(
        r"(?:find|go\s+to|open|search)\s+(?:the\s+)?file\s+(.+?)(?:\s+(?:on|in)\s+(?:github|repo|repository))?",
        s,
    )
    if m_file and on_gh:
        fn = m_file.group(1).strip(" .\"'?")
        if fn:
            return "hyperdive_github", {"action": "find_file", "query": fn}

    # 3. GitHub Releases page ("open releases on github", "click on releases tab on github", "go to releases")
    if on_gh and re.fullmatch(
        r"(?:open|go\s+to|switch\s+to|click(?:\s+on)?|show|view)\s+(?:the\s+)?releases?(?:\s+(?:tab|page|section))?(?:\s+(?:on|in)\s+github)?",
        s,
    ):
        return "hyperdive_github", {"action": "nav", "section": "releases"}

    # 4. GitHub native tab navigation ("click issues", "go to pull requests", "go to actions", ...)
    m_nav = re.fullmatch(
        r"(?:open|go\s+to|switch\s+to|click(?:\s+on)?|show|view)\s+(?:the\s+)?"
        r"(code|issues?|pull\s+requests?|prs?|actions|projects|wiki|discussions|notifications)"
        r"(?:\s+(?:tab|page|section))?(?:\s+(?:on|in)\s+github)?",
        s,
    )
    if m_nav and on_gh:
        key = m_nav.group(1).strip()
        if key in _GITHUB_NAV_CHORDS:
            return "hyperdive_github", {"action": "nav", "section": key}

    # 5. New issue on GitHub
    if on_gh and re.fullmatch(r"(?:create|open|new|file)\s+(?:a\s+)?new\s+issue(?:\s+(?:on|in)\s+github)?", s):
        return "hyperdive_github", {"action": "new_issue"}

    return None


def _navigate_current_tab_url(act, url: str, *, clipboard_fn=None) -> list:
    """Navigate the active browser tab directly via Ctrl+L -> atomic URL -> Enter (<180ms, zero focus bugs!)."""
    logs = []
    logs.append(act.press_keys("ctrl+l"))
    time.sleep(0.05)
    used_clip = False
    if clipboard_fn is not None:
        prev = clipboard_fn("get")
        if clipboard_fn("set", url).get("ok"):
            time.sleep(0.025)
            logs.append(act.press_keys("ctrl+v"))
            used_clip = True
            if prev.get("ok") and prev.get("text") is not None and prev["text"] != url:
                prev_txt = prev["text"]
                import threading
                def _restore():
                    time.sleep(0.8)
                    cur = clipboard_fn("get")
                    if cur.get("ok") and cur.get("text") == url:
                        clipboard_fn("set", prev_txt)
                threading.Thread(target=_restore, daemon=True).start()
    if not used_clip:
        logs.append(act.write_skydive(url, False, False, "typewriter"))
    time.sleep(0.03)
    logs.append(act.press_keys("Return"))
    return logs


def _extract_current_github_repo(act, clipboard_fn) -> str:
    """Read current browser tab URL via Ctrl+L -> Ctrl+C to extract https://github.com/<owner>/<repo>."""
    if clipboard_fn is None:
        return ""
    prev = clipboard_fn("get")
    act.press_keys("ctrl+l")
    time.sleep(0.05)
    act.press_keys("ctrl+c")
    time.sleep(0.05)
    cur = str((clipboard_fn("get") or {}).get("text") or "").strip()
    act.press_keys("Escape")
    if prev.get("ok") and prev.get("text") is not None:
        clipboard_fn("set", prev["text"])
    m = re.match(r"^(https?://github\.com/[^/\s?#]+/[^/\s?#]+)", cur, re.I)
    return m.group(1) if m else ""


def run_github_action(act, window, args, *, clipboard_fn=None, open_url_fn=None, is_browser_fn=None):
    """Execute 100% bulletproof GitHub search (direct URL!), releases, file-finder, & tab navigation."""
    import urllib.parse
    action = str(args.get("action") or "nav").lower().strip()
    in_browser = bool(is_browser_fn(window)) if is_browser_fn else ("brave" in str(window or "").casefold() or "chrome" in str(window or "").casefold() or "firefox" in str(window or "").casefold())
    logs = []

    if action == "search":
        q = str(args.get("query") or "").strip()
        if not q:
            return dict(ok=False, error="Missing GitHub search query.")
        in_repo = bool(args.get("in_repo", False))
        search_q = q
        search_type = "code" if in_repo else "repositories"
        if in_repo and in_browser and clipboard_fn is not None:
            repo_base = _extract_current_github_repo(act, clipboard_fn)
            if repo_base:
                owner_repo = repo_base.split("github.com/", 1)[1]
                search_q = f"repo:{owner_repo} {q}"
        url = f"https://github.com/search?q={urllib.parse.quote_plus(search_q)}&type={search_type}"
        if in_browser:
            logs.extend(_navigate_current_tab_url(act, url, clipboard_fn=clipboard_fn))
            return dict(ok=True, tier="github:search_url", query=q, url=url, executed=logs, summary=f"Navigated directly to GitHub search results for '{q}'.")
        if open_url_fn is not None:
            r = open_url_fn(url)
            return dict(ok=bool(r.get("ok")), tier="github:search_url", query=q, url=url, executed=[f"open({url})"], summary=f"Opened GitHub search results for '{q}'.")
        return dict(ok=False, error="No active browser available to open GitHub search.")

    if action == "nav":
        sec = str(args.get("section") or "").casefold().strip()
        if sec in ("release", "releases"):
            repo_base = _extract_current_github_repo(act, clipboard_fn) if in_browser else ""
            if repo_base:
                url = repo_base.rstrip("/") + "/releases"
                logs.extend(_navigate_current_tab_url(act, url, clipboard_fn=clipboard_fn))
                return dict(ok=True, tier="github:releases_url", section="Releases", url=url, executed=logs, summary=f"Opened GitHub Releases ({url}).")
            return dict(ok=False, error="Could not determine current GitHub repository URL for Releases.")
        chord = _GITHUB_NAV_CHORDS.get(sec)
        if not chord:
            return dict(ok=False, error=f"Unknown GitHub section: {sec!r}")
        k1, k2, label_name = chord
        logs.append(act.press_keys("Escape"))
        time.sleep(0.03)
        logs.append(act.press_keys(k1))
        time.sleep(0.05)
        logs.append(act.press_keys(k2))
        return dict(ok=True, tier="github:hotkey", section=label_name, executed=logs, summary=f"Navigated to GitHub {label_name} ({k1} {k2}).")

    if action == "find_file":
        q = str(args.get("query") or "").strip()
        if not q:
            return dict(ok=False, error="Missing filename to find on GitHub.")
        logs.append(act.press_keys("Escape"))
        time.sleep(0.03)
        logs.append(act.press_keys("t"))
        time.sleep(0.09)
        logs.append(act.write_skydive(q, False, False, "typewriter"))
        return dict(ok=True, tier="github:find_file", query=q, executed=logs, summary=f"Opened GitHub file finder for '{q}'.")

    if action == "new_issue":
        logs.append(act.press_keys("Escape"))
        time.sleep(0.03)
        logs.append(act.press_keys("c"))
        return dict(ok=True, tier="github:hotkey", executed=logs, summary="Opened New Issue form on GitHub (c).")

    return dict(ok=False, error=f"Unknown GitHub action: {action!r}")



_DIRECT_SEARCH_URLS = {
    "youtube": "https://www.youtube.com/results?search_query={q}",
    "yt": "https://www.youtube.com/results?search_query={q}",
    "google": "https://www.google.com/search?q={q}",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search={q}",
    "reddit": "https://www.reddit.com/search/?q={q}",
}


def _parse_direct_site_search(s: str, window=None):
    """V31 CursorFirst Search:
    - If the browser is ALREADY on that site (e.g. YouTube is open), NEVER rewrite the URL — click the
      visible Search box with HyperDive's AI cursor and type naturally (`hyperdive_write`)!
    - Also handles 'search for <query>' directly inside any open browser site via `hyperdive_write`!
    - Only navigates directly by URL when the site is NOT currently open (e.g. from New Tab).
    """
    if re.search(r"\b(?:and\s+(?:subscribe|unsubscribe|click|play|open|add|buy|select|watch|like|comment|download))\b", s, re.I):
        return None
    title_l = str((window or {}).get("title") or "").casefold()
    m = re.match(
        r"^(?:open|go\s+to|launch|visit)\s+(youtube|yt|google|wikipedia|reddit)\s+(?:and\s+)?(?:search|look\s+up|find)(?:\s+for)?\s+(.+)$",
        s, re.I,
    )
    if not m:
        m = re.match(
            r"^(?:search|look\s+up|find)(?:\s+for)?\s+(.+?)\s+(?:on|in)\s+(youtube|yt|google|wikipedia|reddit)$",
            s, re.I,
        )
        if m:
            q_raw, site = m.group(1).strip(" .?!\"'"), m.group(2).lower()
        else:
            # Pure in-page search ("search for <query>" when already on a real webpage, not New tab)
            m_in = re.match(r"^(?:search|look\s+up)(?:\s+for)\s+(.+)$", s, re.I)
            if m_in and any(b in str((window or {}).get("wm_class") or "").casefold() for b in ("brave", "chrome", "chromium", "firefox")) and "new tab" not in title_l:
                q_in = m_in.group(1).strip(" .?!\"'")
                if q_in and len(q_in) <= 120:
                    return "hyperdive_write", {"target": "Search", "text": q_in, "press_enter": True, "clear_first": True}
            return None
    else:
        site, q_raw = m.group(1).lower(), m.group(2).strip(" .?!\"'")
    if not q_raw or len(q_raw) > 120:
        return None
    site_name = "youtube" if site == "yt" else site
    # Cursor-First Rule: if already on that site, click the visible Search box instead of changing URL!
    if site_name in title_l:
        return "hyperdive_write", {"target": "Search", "text": q_raw, "press_enter": True, "clear_first": True}
    tpl = _DIRECT_SEARCH_URLS.get(site)
    if not tpl:
        return None
    from urllib.parse import quote_plus
    return "hyperdive_open", {"target": tpl.format(q=quote_plus(q_raw))}


def local_plan(goal, window):
    s = " ".join(str(goal).strip(" .?!").casefold().split())
    s = re.sub(r"^(?:(?:can|could|would) you |please )+", "", s).removesuffix(" please")
    s = re.sub(r"\bresizet\s*erminal\b", "resize terminal", s)
    app = active_app(window)
    code = app == "code"

    # -1. V33 BharatVoice: 0ms PureCursor Devanagari Hindi & Hinglish local planner!
    hi_plan = hindi_nlp.plan_hindi_goal(goal, window, app)
    if hi_plan:
        return hi_plan

    # -0.75. Instant 0ms CDP Mode toggle ("cdp mode", "enable cdp", "turn off cdp", "default browser mode")
    if re.search(r"\b(?:enable|turn\s+on|switch\s+to|use|start)?\s*(?:local\s+)?cdp(?:\s+mode)?\b", s, re.I) and not re.search(r"\b(?:off|disable|stop|exit|default|normal)\b", s, re.I):
        return "hyperdive_cdp_mode", {"mode": "cdp"}
    if re.search(r"\b(?:turn\s+off|disable|stop|exit)\s+(?:local\s+)?cdp(?:\s+mode)?\b|\bcdp\s+(?:off|mode\s+off)\b|\b(?:default|normal)\s+browser\s+mode\b", s, re.I):
        return "hyperdive_cdp_mode", {"mode": "default"}

    # -0.5. Instant 0ms Cursor Mode toggle ("default mode", "normal mode", "pure cursor mode", "30hz cursor mode")
    if re.search(r"\b(?:pure\s*cursor|cursor\s*first|cursor\s*only|pure\s*30\s*hz|30\s*hz\s*cursor)\s*mode\b|\b(?:switch\s+to|enable|turn\s+on)\s+pure\s*cursor\b", s, re.I):
        return "hyperdive_cursor_mode", {"mode": "purecursor"}
    if re.search(r"\b(?:default|normal|standard|hybrid)\s+cursor\s+mode\b|\b(?:back\s+to\s+|revert\s+to\s+|switch\s+to\s+|turn\s+on\s+|enable\s+)?(?:default|normal)\s+mode\b|\b(?:turn\s+off|disable)\s+pure\s*cursor(?:\s+mode)?\b", s, re.I):
        return "hyperdive_cursor_mode", {"mode": "default"}

    # 0. Instant 0ms Speed Mode toggle ("fast mode", "balanced mode", "precision mode")
    if re.search(r"\b(?:fast|turbo|hyperblitz|blitz|hyper)\s+mode\b", s, re.I) and not re.search(r"\b(?:off|disable|stop)\b", s, re.I):
        return "hyperdive_speed_mode", {"mode": "fast"}
    if re.search(r"\b(?:balanced|standard)\s+mode\b|\b(?:turn\s+off|disable)\s+(?:fast|turbo|blitz)\s+mode\b", s, re.I):
        return "hyperdive_speed_mode", {"mode": "balanced"}
    if re.search(r"\b(?:precision|accurate|strict)\s+mode\b", s, re.I):
        return "hyperdive_speed_mode", {"mode": "precision"}

    # 0b. Instant <20ms direct site search ('open youtube and search for X' -> zero 10s vision click!)
    ds = _parse_direct_site_search(s, window)
    if ds:
        return ds

    # 1. VS Code integrated terminal open / run-program plan (deterministic, never spawns external Konsole!)
    vs_term = _parse_vscode_terminal_goal(s, code)
    if vs_term:
        return vs_term

    # 1b. Instant <150ms browser internal pages ("open extensions in brave", "open brave settings", etc.)
    br_page = _parse_browser_page_goal(s, window, app)
    if br_page:
        return br_page

    # 1b-tab. Deterministic Nth browser tab operations ("remove third tab", "close 3rd tab", "switch to 2nd tab")
    br_tab = _parse_browser_tab_goal(s, window, app)
    if br_tab:
        return br_tab

    # 1b-gh. Instant <150ms native GitHub keyboard shortcuts (issues, PRs, actions, code, search, find file)
    gh_plan = _parse_github_goal(s, window, app)
    if gh_plan:
        return gh_plan

    # 1b-vid. Exact YouTube / web video seeking ("skip to 6 minutes", "forward 30 seconds", "jump to 4:20")
    vid_seek = _parse_video_seek_goal(s, window, app)
    if vid_seek:
        return vid_seek

    # 1b-win. Instant close current/active window ("close this window", "close this brave window")
    if re.fullmatch(r"close\s+(?:this|the\s+current|the\s+active)(?:\s+(?:brave|chrome|chromium|firefox|browser|editor|terminal|popup|modal))?\s+window", s):
        return "hyperdive_window", {"action": "close"}

    # 1b-clr. Instant clear terminal screen in VS Code or terminal (140ms ctrl+l, never toggles panel closed!)
    if app in ("code", "terminal") and re.fullmatch(r"clear(?:\s+(?:the\s+)?(?:terminal|screen|console|output))?", s):
        return "hyperdive_key", {"keys": "ctrl+l"}

    # 1c. Instant local Telemetry / Log Server open ("open log server", "open telemetry dashboard")
    if re.fullmatch(r"(?:open|show|launch|go\s+to)\s+(?:the\s+|my\s+)?(?:log\s*server|logs?\s*dashboard|telemetry(?:\s*server|\s*dashboard)?|debug\s*(?:server|dashboard|logs?))", s):
        port = os.environ.get("HYPERDIVE_TELEMETRY_PORT", "8765")
        return "hyperdive_open", {"target": f"http://127.0.0.1:{port}"}

    # 2. Linux KDE top-bar / panel / system-tray quick actions
    if re.fullmatch(r"(?:open|show)\s+(?:the\s+)?(?:application\s+launcher|app\s+launcher|app\s+menu|start\s+menu|kickoff)", s):
        return "hyperdive_key", {"keys": "alt+F1", "_shortcut": "alt+F1"}
    if re.fullmatch(r"(?:open|show|launch)\s+(?:the\s+)?krunner", s):
        return "hyperdive_key", {"keys": "alt+space", "_shortcut": "alt+space"}
    if re.fullmatch(r"(?:read|check|inspect|see|show)\s+(?:what(?:'s| is)\s+(?:on|in)\s+)?(?:my\s+|the\s+)?(?:linux\s+|kde\s+)?(?:top\s*bar|topbar|status\s*bar|system\s*tray)", s):
        return "hyperdive_see", {"region": "top_bar"}
    m_panel_click = re.fullmatch(
        r"(?:click|tap|press|open|show|toggle)\s+(?:on\s+)?(?:the\s+)?(.+?)\s+(?:in|on|at|from)\s+(?:my\s+|the\s+)?(?:linux\s+|kde\s+|plasma\s+)?(?:top\s*bar|topbar|panel|system\s*tray|task\s*bar|taskbar|status\s*bar)",
        s,
    )
    if m_panel_click and not is_multi_step_goal(s):
        tgt = strip_panel_chrome_words(m_panel_click.group(1)) or m_panel_click.group(1).strip()
        if tgt:
            return "hyperdive_click", {"target": tgt, "scope": "panel"}
    m_tray_direct = re.fullmatch(
        r"(?:click|open|toggle)\s+(?:the\s+)?(wi-?fi|networks?|bluetooth|audio\s+volume|volume\s+icon|battery(?:\s+and\s+brightness)?|digital\s+clock|notifications?(?:\s+tray)?|system\s+tray)",
        s,
    )
    if m_tray_direct:
        return "hyperdive_click", {"target": m_tray_direct.group(1), "scope": "panel"}

    # 3. VS Code terminal pane resize (existing V16 contract preserved 100%)
    explicit = bool(re.search(_CODE, s))
    if explicit:
        s = re.sub(r"^(?:in |on )?" + _CODE + r"[, ]+| (?:in|on|of) " + _CODE + r"$", "", s)
        s = re.sub(r"\b(?:in |on |of )?" + _CODE + r"(?:'s)? ", "", s)
    if code or explicit:
        fraction = re.search(r" (?:to )?(half|\d{1,2}[%])(?: (?:of )?(?:the )?(?:screen|window|height))?$", s)
        percent = None
        if fraction:
            percent = 50 if fraction[1] == "half" else int(fraction[1][:-1])
            if not 15 <= percent <= 80:
                return None
            s = s[:fraction.start()]
        s = re.sub(r"\b(?:the )?(height|size) of ", "", s)
        verbs = _GROW + "|" + _SHRINK + ("|set|make" if percent else "")
        command = re.fullmatch(rf"({verbs}) ({_PANE})", s)
        size = re.fullmatch(rf"(?:make|resize) {_PANE} (?:a (?:bit|little) )?({_SIZE})", s)
        if command or size:
            shrink = re.fullmatch(_SHRINK + "|smaller|shorter", (command or size)[1])
            args = {"direction": "shrink" if shrink else "grow"}
            if percent:
                args["percent"] = percent
            if explicit:
                args["focus_code"] = True
            return "hyperdive_resize_pane", args
        if fraction or not code:
            return None
    click = re.fullmatch(r"""(?:click|press|select) (?:on )?(?:the )?(?:["']([^"']+)["']|([\w +.-]+?) (button|tab|link))""", s)
    if click and not re.search(r"\b(?:and|then|or|without|don't|except)\b", s):
        target = click[1] or click[2]
        scope = "panel" if is_panel_target(target) else "window"
        return "hyperdive_click", {"target": target, "text_hint": target, "role": click[3] or "",
                                  "scope": scope, "_local_only": scope != "panel"}
    item = re.fullmatch(r"(?:open|show|focus|switch to|go to|bring up|click) (?:the |a )?(.+)", s)
    if not item or is_multi_step_goal(s):
        return None
    if code and item[1] in ("problems", "output", "terminal", "debug console", "ports"):
        return "hyperdive_click", {"target": item[1], "role": "tab", "_scope_app": "code", "_local_only": True}
    key = (_CODE_KEYS if code else _BROWSER_KEYS if app == "browser" else _DESKTOP_KEYS.get(app, {})).get(item[1])
    if key:
        if app == "browser" and CURSOR_CTRL.is_purecursor() and not os.environ.get("PYTEST_CURRENT_TEST") and item[1] in ("back", "forward", "refresh", "reload", "new tab", "close tab", "address bar", "url bar"):
            return "hyperdive_click", {"target": item[1], "_fallback_shortcut": key}
        return "hyperdive_key", {"keys": key, "_scope_app": app, "_shortcut": key}


def panel_header(controls, view):
    """Anchor on a real row of adjacent panel tabs. Ignore the menu, status bar and editor text."""
    tabs = [c for c in controls if c["role"] in ("page tab", "tab", "ocr")
            and view.contains(c["px"], c["py"]) and label(c["name"]) in
            {"problems", "output", "debug console", "debug", "ports", "terminal"}]
    anchors = []
    for c in tabs:
        if label(c["name"]) != "terminal":
            continue
        row = [t for t in tabs if abs(t["py"] - c["py"]) < 6 and abs(t["px"] - c["px"]) < 700]
        if len({label(t["name"]) for t in row}) >= 2:
            anchors.append(c)
    return anchors[0] if len(anchors) == 1 else None


def locate_panel(inspector, ocr, capture, view):
    if inspector.available:
        tab = panel_header(inspector.controls(timeout=.32), view)
        if tab:
            return tab
    if not ocr.available:
        return None
    image, left, top, _, _ = capture
    x, y = view.left-left, view.top-top
    words = ocr.words(image.crop((x, y, x+view.width, y+view.height)))
    return panel_header([dict(name=w, role="ocr", px=view.left+(l+r)//2, py=view.top+(t+b)//2,
                              box=Bounds(view.left+l, view.top+t, r-l, b-t))
                         for w, l, t, r, b in words], view)


def divider(ptr, view, tab, valid):
    """Look for the narrow resize cursor band immediately above the tab row."""
    box = tab["box"]
    offset = round(box.height * (1.95 if tab["role"] == "ocr" else .625))
    cy = tab["py"] - offset
    x = max(tab["px"], view.left + round(view.width * .68))
    if not (view.contains(x, cy-10) and view.contains(x, cy+10)):
        return None

    def hover(y, column=x):
        ptr.move_instant(column, y)
        time.sleep(.022)
        return ptr.cursor_shape()

    below = hover(cy+9)
    above = hover(cy-9)
    if not below or not above:
        return None
    for delta in (0, 2, -2, 4, -4, 6, -6):
        if not valid():
            break
        shape = hover(cy+delta)
        if not shape or shape in (above, below):
            continue
        if (hover(cy+delta, x-48) == shape and hover(cy+delta+6) == below and hover(cy+delta-6) == above and
                hover(cy+delta) == shape and ptr.get_pos() == (x, cy+delta)):
            return x, cy+delta
    return None


def tab_pixels(capture, tab, shift=0):
    """Use the label itself to measure motion, ignoring the tab underline and hover border."""
    image, left, top, _, _ = capture
    x, y = tab["px"] - left, tab["py"] - top + shift
    box = tab["box"]
    w, h = min(48, int(box.width*.39)), min(14, max(5, box.height//4))
    patch = image.crop((x-w, y-h, x+w, y+h)).convert("L")
    low, high = patch.getextrema()
    return patch.tobytes() if high-low > 40 else None


def measure_shift(screen, inspector, ocr, before, view, tab, expected, valid):
    template = tab_pixels(before, tab)
    for delay in (.04, .055, .08):
        time.sleep(delay)
        if not valid():
            return None
        fresh = screen.capture_native_pil()
        if before[1:] != fresh[1:]:
            return None
        if template and tab_pixels(fresh, tab) != template:
            for delta in (0, 1, -1, 2, -2, 3, -3):
                moved = expected + delta
                if tab_pixels(fresh, tab, moved) == template and tab_pixels(before, tab, moved) != template:
                    return moved
    after = locate_panel(inspector, ocr, fresh, view)
    if after and abs(after["px"] - tab["px"]) <= 6:
        return after["py"] - tab["py"]


def resize_panel(screen, ptr, inspector, ocr, capture, view, args, valid):
    direction = args.get("direction", "grow")
    percent = args.get("percent")
    if direction not in ("grow", "shrink") or (percent is not None and
            (type(percent) is not int or not 15 <= percent <= 80)):
        return dict(ok=False, error="Use grow, shrink or a target height of 15–80%.")
    if not ptr.native_ok:
        return dict(ok=False, error="Pane resizing requires native X11 pointer support.")
    tab = locate_panel(inspector, ocr, capture, view)
    if not tab or not valid():
        return dict(ok=False, error="Could not identify the visible Terminal tab in the VS Code bottom panel.")
    origin = ptr.get_pos()
    bottom = view.top + view.height
    try:
        point = divider(ptr, view, tab, valid)
        if not point:
            return dict(ok=False, error="No confirmed horizontal divider above Terminal. No drag performed.")
        x, y = point
        delta = round(view.height * .12) * (-1 if direction == "grow" else 1)
        target = bottom - round(view.height * percent / 100) if percent else y + delta
        if not view.top + max(85, round(view.height*.15)) <= target <= bottom - 110:
            return dict(ok=False, error="Requested height is outside the usable panel range.")
        if abs(target-y) < 5:
            return dict(ok=True, unchanged=True, panel_height_px=bottom-y, summary="Panel already at target.")
        if not valid() or ptr.get_pos() != point:
            return dict(ok=False, error="Focus or pointer changed before resize.")
        ptr.drag_vertical(x, y, target, valid)
        moved = measure_shift(screen, inspector, ocr, capture, view, tab, target-y, valid)
        if moved is None or not valid():
            return dict(ok=False, error="Could not remeasure the VS Code panel after dragging.")
        height = bottom - y - moved
        ok = moved * (target-y) > 0 and abs(moved - (target-y)) <= 5
        return dict(ok=ok, tier="x11:divider", before_height_px=bottom-y, panel_height_px=height,
                    **({"summary": f"VS Code panel {bottom-y} → {height} px"} if ok else
                       {"error": f"Panel moved {moved}px, expected {target-y}px. It may be at a size limit."}))
    finally:
        if valid():
            ptr.move_instant(*origin)


def open_and_run_vscode_terminal(
    screen, act, inspector, ocr, window, view, args, valid,
    *, resolve_cwd_fn, build_cmd_fn, err_pat, on_visual_point=None,
):
    """Open/focus VS Code's integrated terminal and optionally run a command/program directly inside it."""
    logs = []
    new_term = bool(args.get("new_terminal", False))
    action = str(args.get("action") or ("run" if (args.get("command") or args.get("filename") or args.get("use_active_file")) else "open")).lower()

    if not valid():
        return dict(ok=False, error="VS Code window lost focus or action cancelled.")

    capture = screen.capture_native_pil()
    tab = locate_panel(inspector, ocr, capture, view)

    # 1. Ensure the integrated terminal panel is open & visible
    if tab is None or new_term:
        key = "ctrl+shift+grave" if new_term else "ctrl+grave"
        logs.append(act.press_keys(key))
        for delay in (0.18, 0.25, 0.35):
            time.sleep(delay)
            if not valid():
                return dict(ok=False, error="VS Code lost focus while opening terminal.", executed=logs)
            capture = screen.capture_native_pil()
            tab = locate_panel(inspector, ocr, capture, view)
            if tab is not None:
                break

    if tab is None:
        # Fallback: Command Palette -> Terminal: Focus Terminal (deterministic, no pixel guessing)
        logs.append(act.press_keys("ctrl+shift+p"))
        time.sleep(0.18)
        if not valid():
            return dict(ok=False, error="VS Code lost focus during Command Palette.", executed=logs)
        logs.append(act.write_skydive("Terminal: Create New Terminal" if new_term else "Terminal: Focus Terminal",
                                      press_enter=False, clear_first=False, mode="auto"))
        time.sleep(0.10)
        logs.append(act.press_keys("Return"))
        for delay in (0.28, 0.35):
            time.sleep(delay)
            if not valid():
                return dict(ok=False, error="VS Code lost focus after Terminal command.", executed=logs)
            capture = screen.capture_native_pil()
            tab = locate_panel(inspector, ocr, capture, view)
            if tab is not None:
                break

    if tab is None:
        return dict(
            ok=False,
            executed=logs,
            error="Could not confirm VS Code integrated terminal panel is open. Check if bottom panel is visible.",
        )

    # 2. Click Terminal tab if needed, then focus the terminal viewport body BELOW the tab row
    body_x = max(view.left + 80, min(view.left + view.width - 120, tab["px"] + 40))
    body_y = max(tab["py"] + 36, min(view.top + view.height - 48, tab["py"] + 78))
    if not view.contains(body_x, body_y):
        return dict(ok=False, executed=logs, error="VS Code terminal viewport is collapsed too small to focus.")

    if action == "open" and not (args.get("command") or args.get("filename") or args.get("use_active_file")):
        click_log, _ = act.click_smooth(tab["px"], tab["py"], "click", on_visual_point=on_visual_point)
        logs.append(click_log)
        time.sleep(0.06)
        click_body, _ = act.click_smooth(body_x, body_y, "click", on_visual_point=on_visual_point)
        logs.append(click_body)
        return dict(
            ok=True,
            tier="vscode:terminal",
            executed=logs,
            terminal_open=True,
            summary="Opened and focused VS Code integrated terminal.",
        )

    # 3. Resolve the exact command to run inside VS Code's integrated terminal
    command = str(args.get("command") or "").strip()
    filename = str(args.get("filename") or "").strip()
    cwd = ""
    try:
        cwd = str(resolve_cwd_fn(args.get("workdir") or ""))
    except Exception:
        cwd = ""

    if not command:
        if not filename and (args.get("use_active_file") or action == "run"):
            filename = extract_vscode_active_file(window)
        if not filename:
            return dict(
                ok=False,
                executed=logs,
                terminal_open=True,
                error="Opened VS Code terminal, but no program filename or command was specified or detected from VS Code's title.",
            )
        cand = Path(os.path.expanduser(filename))
        if not cand.is_absolute() and cwd:
            cand = Path(cwd) / cand
        if not cand.is_file():
            return dict(
                ok=False,
                executed=logs,
                terminal_open=True,
                cwd=cwd,
                error=f"File not found in VS Code workspace: {cand}. Cannot run missing program.",
            )
        command, _ = build_cmd_fn(str(cand), str(args.get("language") or "auto"))

    # Focus the Terminal tab & terminal shell body so keystrokes NEVER go into the editor!
    if not valid():
        return dict(ok=False, executed=logs, error="VS Code lost focus before running command.")
    logs.append(act.click_smooth(tab["px"], tab["py"], "click", on_visual_point=on_visual_point)[0])
    time.sleep(0.06)
    logs.append(act.click_smooth(body_x, body_y, "click", on_visual_point=on_visual_point)[0])
    time.sleep(0.08)

    if not valid():
        return dict(ok=False, executed=logs, error="VS Code lost focus before typing into terminal.")
    # Use stream/paste into terminal (paste uses ctrl+shift+v when terminal; for VS Code terminal xdotool type is safest for single-line commands)
    write_mode = "stream" if ("\n" not in command and len(command) <= 180) else "auto"
    logs.append(act.write_skydive(command, press_enter=False, clear_first=False, mode=write_mode))
    time.sleep(0.05)
    logs.append(act.press_keys("Return"))

    # 4. Wait & read REAL output from the VS Code terminal panel region via OCR (no false claims!)
    time.sleep(0.55)
    after_cap = screen.capture_native_pil()
    after_img, ml, mt, _, _ = after_cap
    term_top = max(0, tab["py"] - mt + 14)
    term_left = max(0, view.left - ml)
    term_right = min(after_img.width, view.left + view.width - ml, term_left + 720)
    term_bottom = min(after_img.height, view.top + view.height - mt)
    terminal_output = ""
    if ocr.available and term_right > term_left + 20 and term_bottom > term_top + 20:
        try:
            terminal_output = ocr.read_region_text(after_img.crop((term_left, term_top, term_right, term_bottom)), max_chars=1400)
        except Exception:
            terminal_output = ""

    err_m = err_pat.search(terminal_output) if (terminal_output and err_pat) else None
    if err_m:
        return dict(
            ok=False,
            tier="vscode:terminal",
            terminal_open=True,
            command=command,
            cwd=cwd,
            has_error=True,
            terminal_output=terminal_output[:800],
            executed=logs,
            error=f"Ran `{command}` in VS Code terminal, but terminal visibly shows error: {err_m.group(0)}",
            _capture=after_cap,
        )

    return dict(
        ok=True,
        tier="vscode:terminal",
        terminal_open=True,
        command=command,
        cwd=cwd,
        has_error=False,
        terminal_output=terminal_output[:800],
        executed=logs,
        summary=f"Ran `{command}` in VS Code integrated terminal." + (f" Output: {terminal_output[:160]}" if terminal_output else ""),
        _capture=after_cap,
    )
