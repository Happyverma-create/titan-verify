#!/usr/bin/env python3
"""HyperDive V33 BharatVoice — Zero-Dependency Hindi (Devanagari) & Hinglish Precision Engine.
Provides:
  - Devanagari numeral normalization (०-९ -> 0-9)
  - Hindi & Hinglish ordinal/number & timestamp parsing
  - Cross-lingual Hindi/Hinglish <-> English UI control alias expansion
  - Deterministic 0ms PureCursor local planning for natural Hindi & Hinglish commands
"""
import os
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote_plus
from hyperdive_speed import CURSOR_CTRL

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")

# Cross-lingual Hindi/Hinglish <-> English UI label map for pinpoint clicking on English & Hindi apps/websites
HINDI_UI_ALIASES: Dict[str, Tuple[str, ...]] = {
    "सब्सक्राइब": ("subscribe", "सदस्यता लें", "सदस्यता"),
    "सदस्यता": ("subscribe", "सदस्यता लें"),
    "सदस्यता लें": ("subscribe", "सदस्यता लें"),
    "अनसब्सक्राइब": ("unsubscribe", "सदस्यता छोड़ें"),
    "खोज": ("search", "खोजें", "खोज"),
    "खोजें": ("search", "खोजें", "खोज"),
    "सर्च": ("search", "खोजें", "खोज"),
    "लॉग इन": ("log in", "sign in", "login", "लॉग इन"),
    "लॉगिन": ("log in", "sign in", "login", "लॉग इन"),
    "साइन इन": ("sign in", "log in", "साइन इन"),
    "जारी रखें": ("continue", "next", "जारी रखें"),
    "आगे बढ़ें": ("next", "continue", "आगे बढ़ें"),
    "अगला": ("next", "अगला"),
    "पिछला": ("previous", "back", "पिछला"),
    "वापस": ("back", "वापस"),
    "भेजें": ("send", "submit", "भेजें"),
    "सबमिट": ("submit", "send", "सबमिट"),
    "बंद करें": ("close", "बंद करें"),
    "रद्द करें": ("cancel", "रद्द करें"),
    "कैंसल": ("cancel", "रद्द करें"),
    "पुष्टि करें": ("confirm", "पुष्टि करें"),
    "सहेजें": ("save", "सहेजें"),
    "सेव": ("save", "सहेजें"),
    "हटाएं": ("delete", "remove", "हटाएं"),
    "हटाएँ": ("delete", "remove", "हटाएं"),
    "डिलीट": ("delete", "remove", "हटाएं"),
    "पसंद": ("like", "पसंद"),
    "लाइक": ("like", "पसंद"),
    "शेयर": ("share", "साझा करें", "शेयर"),
    "साझा करें": ("share", "साझा करें"),
    "चलाएं": ("play", "चलाएं"),
    "चलाएँ": ("play", "चलाएं"),
    "प्ले": ("play", "चलाएं"),
    "रोकें": ("pause", "stop", "रोकें"),
    "पॉज़": ("pause", "रोकें"),
    "डाउनलोड": ("download", "डाउनलोड"),
    "फॉलो": ("follow", "फॉलो करें"),
    "फॉलो करें": ("follow", "फॉलो करें"),
    "रिप्लाई": ("reply", "जवाब दें"),
    "जवाब": ("reply", "जवाब दें"),
    "पोस्ट": ("post", "पोस्ट करें"),
    "कार्ट में जोड़ें": ("add to cart", "कार्ट में जोड़ें"),
    "अभी खरीदें": ("buy now", "अभी खरीदें"),
    "चेकआउट": ("checkout", "चेकआउट"),
    "सेटिंग्स": ("settings", "सेटिंग्स"),
    "हाँ": ("yes", "ok", "allow", "accept", "हाँ"),
    "हां": ("yes", "ok", "allow", "accept", "हाँ"),
    "नहीं": ("no", "cancel", "reject", "नहीं"),
    "ठीक है": ("ok", "confirm", "ठीक है"),
}

_HINDI_ORDINALS: Dict[str, int] = {
    "1": 1, "1st": 1, "pehla": 1, "pehli": 1, "pehle": 1, "pahla": 1, "pahli": 1, "पहला": 1, "पहली": 1, "पहले": 1, "प्रथम": 1,
    "2": 2, "2nd": 2, "dusra": 2, "dusri": 2, "dusre": 2, "doosra": 2, "doosri": 2, "doosre": 2, "दूसरा": 2, "दूसरी": 2, "दूसरे": 2,
    "3": 3, "3rd": 3, "teesra": 3, "teesri": 3, "teesre": 3, "tisra": 3, "tisri": 3, "tisre": 3, "तीसरा": 3, "तीसरी": 3, "तीसरे": 3,
    "4": 4, "4th": 4, "chautha": 4, "chauthi": 4, "chauthe": 4, "चौथा": 4, "चौथी": 4, "चौथे": 4,
    "5": 5, "5th": 5, "panchwa": 5, "panchva": 5, "panchve": 5, "पांचवा": 5, "पांचवां": 5, "पाँचवाँ": 5, "पाँचवे": 5, "पांचवे": 5,
    "6": 6, "6th": 6, "chhatha": 6, "chhathi": 6, "chhathe": 6, "छठा": 6, "छठी": 6, "छठे": 6,
    "7": 7, "7th": 7, "satwa": 7, "satva": 7, "सातवा": 7, "सातवां": 7, "सातवाँ": 7, "सातवें": 7,
    "8": 8, "8th": 8, "aathwa": 8, "athwa": 8, "आठवा": 8, "आठवां": 8, "आठवाँ": 8, "आठवें": 8,
    "9": 9, "9th": 9, "aakhiri": 9, "aakhri": 9, "akhiri": 9, "akhri": 9, "आखिरी": 9, "अंतिम": 9, "last": 9,
}
_HINDI_ORD_PAT = "|".join(sorted((re.escape(k) for k in _HINDI_ORDINALS), key=len, reverse=True))

_HINDI_NUMBER_WORDS: Dict[str, int] = {
    "एक": 1, "ek": 1, "दो": 2, "do": 2, "तीन": 3, "teen": 3, "चार": 4, "char": 4, "chaar": 4,
    "पांच": 5, "पाँच": 5, "paanch": 5, "panch": 5, "छह": 6, "छः": 6, "chhah": 6, "che": 6, "chhe": 6,
    "सात": 7, "saat": 7, "आठ": 8, "aath": 8, "नौ": 9, "nau": 9, "दस": 10, "das": 10,
    "पंद्रह": 15, "pandrah": 15, "बीस": 20, "bees": 20, "तीस": 30, "tees": 30,
    "पैंतालीस": 45, "साठ": 60, "saath": 60,
}

_HINDI_SITE_URLS: Dict[str, Tuple[str, str, str]] = {
    "youtube": ("youtube", "https://www.youtube.com", "https://www.youtube.com/results?search_query={q}"),
    "यूट्यूब": ("youtube", "https://www.youtube.com", "https://www.youtube.com/results?search_query={q}"),
    "यूटूब": ("youtube", "https://www.youtube.com", "https://www.youtube.com/results?search_query={q}"),
    "google": ("google", "https://www.google.com", "https://www.google.com/search?q={q}"),
    "गूगल": ("google", "https://www.google.com", "https://www.google.com/search?q={q}"),
    "wikipedia": ("wikipedia", "https://hi.wikipedia.org", "https://hi.wikipedia.org/w/index.php?search={q}"),
    "विकिपीडिया": ("wikipedia", "https://hi.wikipedia.org", "https://hi.wikipedia.org/w/index.php?search={q}"),
    "reddit": ("reddit", "https://www.reddit.com", "https://www.reddit.com/search/?q={q}"),
    "रेडिट": ("reddit", "https://www.reddit.com", "https://www.reddit.com/search/?q={q}"),
    "github": ("github", "https://github.com", "https://github.com/search?q={q}&type=repositories"),
    "गिटहब": ("github", "https://github.com", "https://github.com/search?q={q}&type=repositories"),
    "whatsapp": ("whatsapp", "https://web.whatsapp.com", "https://web.whatsapp.com"),
    "व्हाट्सएप": ("whatsapp", "https://web.whatsapp.com", "https://web.whatsapp.com"),
    "व्हाट्सऐप": ("whatsapp", "https://web.whatsapp.com", "https://web.whatsapp.com"),
    "gmail": ("gmail", "https://mail.google.com", "https://mail.google.com"),
    "जीमेल": ("gmail", "https://mail.google.com", "https://mail.google.com"),
    "amazon": ("amazon", "https://www.amazon.in", "https://www.amazon.in/s?k={q}"),
    "अमेज़न": ("amazon", "https://www.amazon.in", "https://www.amazon.in/s?k={q}"),
    "अमेजन": ("amazon", "https://www.amazon.in", "https://www.amazon.in/s?k={q}"),
}
_SITE_PAT = "|".join(sorted((re.escape(k) for k in _HINDI_SITE_URLS), key=len, reverse=True))

_HINDI_APPS: Dict[str, str] = {
    "ब्रेव": "brave", "ब्राउज़र": "brave", "ब्राउजर": "brave", "browser": "brave", "brave": "brave",
    "टर्मिनल": "konsole", "कंसोल": "konsole", "कॉनसोल": "konsole", "terminal": "konsole", "konsole": "konsole",
    "कोड": "code", "वीएस कोड": "code", "vs code": "code", "vscode": "code",
    "कैलकुलेटर": "calculator", "calculator": "calculator",
    "सेटिंग्स": "settings", "सेटिंग": "settings", "settings": "settings",
    "फाइल्स": "dolphin", "फाइल मैनेजर": "dolphin", "डॉल्फिन": "dolphin", "files": "dolphin",
    "स्पॉटिफाई": "spotify", "spotify": "spotify",
}
_APP_PAT = "|".join(sorted((re.escape(k) for k in _HINDI_APPS), key=len, reverse=True))

_MULTI_STEP_HI = re.compile(
    r"(?:(?:^|\s)(?:और\s+फिर|फिर|उसके\s+बाद|aur\s+phir|uske\s+baad|phir)(?:\s|$)"
    r"|(?:और|aur)\s+(?:सब्सक्राइब|सदस्यता|क्लिक|चलाओ|प्ले|खोलो|कॉपी|बंद|खरीदो|subscribe|click|play|open|copy))",
    re.I,
)


def normalize_devanagari_digits(text: str) -> str:
    return str(text or "").translate(_DEVANAGARI_DIGITS)


def contains_devanagari(text: str) -> bool:
    return bool(_DEVANAGARI_RE.search(str(text or "")))


def expand_ui_query(query: str) -> List[str]:
    """Return ordered candidate labels expanding Hindi/Hinglish UI terms to English & Devanagari matches."""
    raw = " ".join(normalize_devanagari_digits(query).strip().split())
    if not raw:
        return []
    out: List[str] = [raw]
    low = raw.casefold()
    # Direct exact alias lookup
    for k, vals in HINDI_UI_ALIASES.items():
        if low == k or k in low:
            for v in vals:
                if v not in out:
                    out.append(v)
    return out


def parse_hindi_timestamp_seconds(text: str) -> Optional[int]:
    """Parse Hindi/Hinglish timestamps: '6 मिनट', 'छह मिनट 30 सेकंड', '३० सेकंड', '1 घंटा 5 मिनट', '4:20'."""
    s = normalize_devanagari_digits(str(text or "")).strip().casefold()
    if not s:
        return None
    # Replace Hindi number words when adjacent to time units
    for w, num in _HINDI_NUMBER_WORDS.items():
        s = re.sub(rf"(?<!\w){re.escape(w)}(?=\s*(?:घंट|घण्ट|ghant|मिनट|min|सेकंड|सेकेंड|सेकण्ड|sec))", str(num), s)
    m_col = re.search(r"\b(\d{1,2}):(\d{1,2})(?::(\d{1,2}))?\b", s)
    if m_col:
        a, b, c = int(m_col.group(1)), int(m_col.group(2)), (int(m_col.group(3)) if m_col.group(3) else None)
        return (a * 3600 + b * 60 + c) if c is not None else (a * 60 + b)

    total = 0
    matched = False
    for val, unit in re.findall(
        r"(\d+(?:\.\d+)?)\s*(घंटे|घंटा|घण्टे|घण्टा|ghante|ghanta|hours?|hrs?|hr|"
        r"मिनट|मिनटों|minute|minutes|mins?|min|"
        r"सेकंड|सेकेंड|सेकण्ड|seconds?|secs?|sec)",
        s,
        re.I,
    ):
        v = float(val)
        ul = unit.casefold()
        if ul.startswith(("घं", "घण", "gh", "h")):
            total += int(round(v * 3600))
        elif ul.startswith(("मि", "m")):
            total += int(round(v * 60))
        else:
            total += int(round(v))
        matched = True
    return total if matched else None


def _strip_polite_hi(s: str) -> str:
    s = normalize_devanagari_digits(s).strip(" .?!।,'\"")
    s = re.sub(r"^(?:कृपया|प्लीज|प्लीज़|जरा|ज़रा|भाई|यार|हाइपरडाइव|hyperdive|please|plz|zara|jara|bhai|yaar)\s+", "", s, flags=re.I)
    s = re.sub(r"\s+(?:कृपया|प्लीज|प्लीज़|ना|प्लीज|please|plz|yaar|bhai)$", "", s, flags=re.I)
    return " ".join(s.split()).strip(" .?!।")


def _cursor_first_live() -> bool:
    return CURSOR_CTRL.is_purecursor() and not bool(os.environ.get("PYTEST_CURRENT_TEST"))


def plan_hindi_goal(goal: str, window: Optional[Dict[str, Any]], app: str) -> Optional[Tuple[str, Dict[str, Any]]]:
    """0ms PureCursor deterministic planner for Devanagari Hindi & Romanized Hinglish commands.
    Returns (tool_name, args) or None if the query should go to the full AI brain.
    """
    raw_clean = _strip_polite_hi(str(goal or ""))
    if not raw_clean:
        return None
    low = raw_clean.casefold()
    # Guard against multi-step or explanatory/negative requests
    if _MULTI_STEP_HI.search(low) or re.search(r"(?:मत\s+करो|नहीं\s+करना|कैसे\s+करें|समझाओ|बताओ\s+कि|mat\s+karo|kaise\s+kare)", low):
        return None

    title_l = str((window or {}).get("title") or "").casefold()
    is_br = app == "browser" or any(b in str((window or {}).get("wm_class") or "").casefold() for b in ("brave", "chrome", "chromium", "firefox"))

    # -0.5. CDP mode toggles in Hindi & Hinglish
    if re.search(r"(?:सीडीपी|cdp)(?:\s*(?:मोड|mode))?(?:\s+(?:ऑन|चालू|लगाओ|करो|on|chalu|karo))*$", low) and not re.search(r"(?:बंद|ऑफ|हटाओ|off|band)", low):
        return "hyperdive_cdp_mode", {"mode": "cdp"}
    if re.search(r"(?:सीडीपी|cdp)(?:\s*(?:मोड|mode))?\s+(?:बंद|ऑफ|हटाओ|off|band)", low):
        return "hyperdive_cdp_mode", {"mode": "default"}

    # 0. Cursor mode toggles (Default/Normal vs PureCursor 30Hz in Hindi & Hinglish!)
    if re.search(r"(?:प्योर\s*कर्सर|कर्सर\s*मोड|pure\s*cursor)(?:\s*(?:मोड|mode))?(?:\s+(?:ऑन|चालू|लगाओ|करो|on|chalu|karo))*$", low) and not re.search(r"(?:बंद|ऑफ|off|band)", low):
        return "hyperdive_cursor_mode", {"mode": "purecursor"}
    if re.search(r"(?:डिफ़ॉल्ट|डिफॉल्ट|नॉर्मल|नार्मल|सामान्य|default|normal)\s*(?:मोड|mode)", low) or re.search(r"(?:प्योर\s*कर्सर|pure\s*cursor)(?:\s*(?:मोड|mode))?\s+(?:बंद|ऑफ|हटाओ|off|band)", low):
        return "hyperdive_cursor_mode", {"mode": "default"}

    # 1. Speed mode toggles
    if re.search(r"(?:फास्ट|टर्बो|तेज़|तेज|fast|turbo)\s+(?:मोड|mode)(?:\s+(?:ऑन|चालू|लगाओ|करो|करें|on|chalu|karo))*$", low) and not re.search(r"(?:बंद|ऑफ|हटाओ|off|band)", low):
        return "hyperdive_speed_mode", {"mode": "fast"}
    if re.search(r"(?:बैलेंस्ड|नॉर्मल|सामान्य|balanced|normal)\s+(?:मोड|mode)", low):
        return "hyperdive_speed_mode", {"mode": "balanced"}
    if re.search(r"(?:प्रीसिजन|प्रिसिजन|सटीक|precision)\s+(?:मोड|mode)", low):
        return "hyperdive_speed_mode", {"mode": "precision"}

    # 2. Undo / Cancel
    if re.fullmatch(r"(?:अंडू|अनडू|undo)(?:\s+(?:करो|कर|करें|दो|karo|kar|do))?", low):
        return "hyperdive_undo", {"kind": "undo", "repeat": 1}
    if re.fullmatch(r"(?:कैंसल|रद्द|बंद\s+कर|रोको\s+सब|cancel)(?:\s+(?:करो|करें|karo))?", low):
        return "hyperdive_cancel", {}

    # 3. Real Cursor Visual Select & Copy ("<X> कॉपी करो", "<X> को सेलेक्ट करके कॉपी करो", "<X> copy karo")
    m_copy = re.fullmatch(
        r"(.+?)(?:\s+(?:को|का|की|के|ko))?\s+(?:सेलेक्ट\s+(?:करके\s+)?कॉपी|कॉपी|select\s+(?:karke\s+)?copy|copy)\s+(?:करो|कर|करें|कर\s+दो|karo|kar|kar\s+do)",
        raw_clean,
        re.I,
    )
    if m_copy:
        tgt = m_copy.group(1).strip(" .?!।\"'")
        if tgt and len(tgt) <= 120:
            return "hyperdive_select_copy", {"target": tgt, "copy": True}

    # 4. Hover Only ("<X> पर होवर करो", "<X> के ऊपर कर्सर ले जाओ", "<X> par hover karo")
    m_hov = re.fullmatch(
        r"(.+?)\s+(?:पर|पे|के\s+ऊपर|par|pe)\s+(?:होवर|कर्सर\s+ले\s+जाओ|कर्सर\s+रखो|hover)(?:\s+(?:करो|करें|karo))?",
        raw_clean,
        re.I,
    )
    if m_hov:
        tgt = m_hov.group(1).strip(" .?!।\"'")
        if tgt and len(tgt) <= 100:
            return "hyperdive_click", {"target": tgt, "text_hint": tgt, "click_type": "hover"}

    # 5. PureCursor Click ("<X> पर क्लिक करो", "<X> दबाओ", "<X> pe click karo", "<X> par click karo")
    m_clk = re.fullmatch(
        r"(.+?)(?:\s+(?:बटन|लिंक|आइकन|टैब))?\s*(?:पर|पे|को|par|pe|ko)?\s*(?:क्लिक|दबाओ|दबाएं|दबाएँ|टैप|click|dabao)(?:\s+(?:करो|करें|कर\s+दो|karo|kar\s+do))?",
        raw_clean,
        re.I,
    )
    if m_clk and re.search(r"(?:क्लिक|दबाओ|दबाएं|दबाएँ|टैप|click|dabao)", low):
        tgt = re.sub(r"\s+(?:पर|पे|को|par|pe|ko|बटन|button|लिंक|link|आइकन|icon)$", "", m_clk.group(1).strip(" .?!।\"'"), flags=re.I).strip()
        if tgt and len(tgt) <= 100:
            return "hyperdive_click", {"target": tgt, "text_hint": tgt}

    # 6. Cursor-First Search (Site-specific OR In-page! Preserves Devanagari & original case in `text`)
    m_site_srch = re.fullmatch(
        rf"({_SITE_PAT})\s+(?:पर|पे|में|par|pe|mein|me)\s+(.+?)\s+(?:सर्च|खोजो|खोजें|ढूंढो|ढूँढो|search|khojo|dhundo)(?:\s+(?:करो|करें|karo))?",
        raw_clean,
        re.I,
    )
    if m_site_srch:
        site_tok, q_raw = m_site_srch.group(1).casefold(), m_site_srch.group(2).strip(" .?!।\"'")
        info = _HINDI_SITE_URLS.get(site_tok)
        if info and q_raw:
            site_key, _home, search_tpl = info
            if is_br and site_key in title_l:
                return "hyperdive_write", {"target": "Search", "text": q_raw, "press_enter": True, "clear_first": True}
            return "hyperdive_open", {"target": search_tpl.format(q=quote_plus(q_raw))}

    # In-page search ("<query> सर्च करो" / "<query> खोजो" / "<query> search karo")
    m_in_srch = re.fullmatch(
        r"(.+?)\s+(?:सर्च|खोजो|खोजें|ढूंढो|ढूँढो|search|khojo)(?:\s+(?:करो|करें|कर\s+दो|karo|kar\s+do))?",
        raw_clean,
        re.I,
    )
    if m_in_srch and is_br and "new tab" not in title_l:
        q_in = m_in_srch.group(1).strip(" .?!।\"'")
        if q_in and len(q_in) <= 120:
            return "hyperdive_write", {"target": "Search", "text": q_in, "press_enter": True, "clear_first": True}

    # 7. Browser Tab & PureCursor Chrome Controls (New tab, Refresh, Back, Forward, Nth Tab Close/Switch, Reopen)
    if re.fullmatch(r"(?:नया|नयी|नई|naya|new)\s+(?:टैब|tab)\s+(?:खोलो|खोलें|बनाओ|kholo|banao|open\s+karo)", low):
        if is_br:
            if _cursor_first_live():
                return "hyperdive_click", {"target": "New tab", "text_hint": "New tab", "_fallback_shortcut": "ctrl+t"}
            return "hyperdive_key", {"keys": "ctrl+t", "_scope_app": "browser", "_shortcut": "ctrl+t"}
        return "hyperdive_browser_tab", {"action": "new"}

    if is_br and re.fullmatch(r"(?:पेज\s+|टैब\s+|page\s+)?(?:रिफ्रेश|रीलोड|ताज़ा|refresh|reload)(?:\s+(?:करो|करें|karo))?", low):
        if _cursor_first_live():
            return "hyperdive_click", {"target": "Refresh", "text_hint": "Reload", "_fallback_shortcut": "ctrl+r"}
        return "hyperdive_key", {"keys": "ctrl+r", "_scope_app": "browser", "_shortcut": "ctrl+r"}

    if is_br and re.fullmatch(r"(?:वापस|पीछे|पिछले\s+पेज\s+पर|wapas|vaapas|piche|peeche)\s+(?:जाओ|जाएं|जाएँ|चलो|jao|chalo)", low):
        if _cursor_first_live():
            return "hyperdive_click", {"target": "Back", "text_hint": "Back", "_fallback_shortcut": "alt+Left"}
        return "hyperdive_key", {"keys": "alt+Left", "_scope_app": "browser", "_shortcut": "alt+Left"}

    if is_br and re.fullmatch(r"(?:आगे|अगले\s+पेज\s+पर|aage)\s+(?:जाओ|बढ़ो|जाएं|jao|badho)", low):
        if _cursor_first_live():
            return "hyperdive_click", {"target": "Forward", "text_hint": "Forward", "_fallback_shortcut": "alt+Right"}
        return "hyperdive_key", {"keys": "alt+Right", "_scope_app": "browser", "_shortcut": "alt+Right"}

    if re.fullmatch(r"(?:बंद\s+(?:हुआ\s+)?टैब|पिछला\s+टैब|band\s+tab)\s+(?:वापस\s+)?(?:खोलो|खोलें|kholo|wapas\s+kholo)", low):
        return "hyperdive_browser_tab", {"action": "reopen"}

    m_tab = re.fullmatch(
        rf"({_HINDI_ORD_PAT})\s+(?:टैब|tab)(?:\s+(?:को|पर|पे|ko|par|pe))?\s+(बंद\s+करो|बंद\s+करें|हटाओ|हटाएं|band\s+karo|hatao|खोलो|खोलें|जाओ|पर\s+जाओ|kholo|jao)",
        low,
    )
    if m_tab and is_br:
        idx = _HINDI_ORDINALS.get(m_tab.group(1))
        act_tok = m_tab.group(2)
        if idx:
            act_kind = "close" if any(k in act_tok for k in ("बंद", "हटा", "band", "hatao")) else "switch"
            return "hyperdive_browser_tab", {"action": act_kind, "index": idx}

    # 8. Smooth Scroll (Up / Down)
    if re.fullmatch(r"(?:थोड़ा\s+|थोड[़ा]\s+|thoda\s+|ज्यादा\s+|zyada\s+)?(?:नीचे|niche|neeche)\s+(?:स्क्रॉल\s+करो|स्क्रॉल\s+करें|स्क्रॉल|जाओ|ले\s+जाओ|scroll\s+karo|scroll|jao)", low):
        amt = 10 if any(k in low for k in ("ज्यादा", "zyada")) else 6
        return "hyperdive_scroll", {"direction": "down", "amount": amt}
    if re.fullmatch(r"(?:थोड़ा\s+|थोड[़ा]\s+|thoda\s+|ज्यादा\s+|zyada\s+)?(?:ऊपर|उपर|upar|oopar)\s+(?:स्क्रॉल\s+करो|स्क्रॉल\s+करें|स्क्रॉल|जाओ|ले\s+जाओ|scroll\s+karo|scroll|jao)", low):
        amt = 10 if any(k in low for k in ("ज्यादा", "zyada")) else 6
        return "hyperdive_scroll", {"direction": "up", "amount": amt}

    # 9. Exact YouTube / Video Seek in Hindi & Hinglish
    is_yt = "youtube" in title_l or "यूट्यूब" in low or "youtube" in low
    if is_br or is_yt:
        if re.fullmatch(r"(?:वीडियो\s+|video\s+)?(?:शुरू\s+से|शुरुआत\s+से|shuru\s+se)\s+(?:चलाओ|लगाओ|करो|chalao|karo)", low):
            return "hyperdive_video_seek", {"mode": "absolute", "seconds": 0}
        if re.fullmatch(r"(?:आधा|आधे|aadha|aadhe)\s+(?:वीडियो|video)(?:\s+(?:पर\s+ले\s+जाओ|पर\s+जाओ|स्किप\s+करो|pe\s+jao|skip\s+karo))?", low):
            return "hyperdive_video_seek", {"mode": "percent", "percent": 50}
        m_rel = re.fullmatch(
            r"(?:वीडियो\s+(?:को\s+)?|video\s+(?:ko\s+)?)?(.+?)\s+(आगे|पीछे|aage|piche|peeche)\s+(?:बढ़ाओ|बढाओ|करो|ले\s+जाओ|स्किप\s+करो|badhao|karo|jao|skip\s+karo)",
            low,
        )
        if m_rel:
            secs = parse_hindi_timestamp_seconds(m_rel.group(1))
            if secs and secs > 0:
                sign = -1 if m_rel.group(2) in ("पीछे", "piche", "peeche") else 1
                return "hyperdive_video_seek", {"mode": "relative", "delta_seconds": sign * secs}
        m_abs = re.fullmatch(
            r"(?:वीडियो\s+(?:को\s+)?|video\s+(?:ko\s+)?)?(.+?)\s+(?:पर|पे|par|pe)\s+(?:ले\s+जाओ|जाओ|स्किप\s+करो|करो|le\s+jao|jao|skip\s+karo)",
            low,
        )
        if m_abs:
            secs = parse_hindi_timestamp_seconds(m_abs.group(1))
            if secs is not None and secs >= 0:
                return "hyperdive_video_seek", {"mode": "absolute", "seconds": secs}

    # 10. Media & Volume Controls
    if re.fullmatch(r"(?:वीडियो|गाना|म्यूजिक|video|gaana|music)\s+(?:चलाओ|चलाएं|रोको|रोकें|पॉज़\s+करो|बंद\s+करो|chalao|roko|pause\s+karo|play\s+karo)", low):
        if any(k in low for k in ("चला", "chalao", "play")):
            return "hyperdive_media", {"action": "play"}
        return "hyperdive_media", {"action": "pause"}
    if re.fullmatch(r"(?:आवाज़|आवाज|वॉल्यूम|aawaz|awaz|volume)\s+(?:बढ़ाओ|बढाओ|तेज़\s+करो|तेज\s+करो|badhao|tez\s+karo)", low):
        return "hyperdive_media", {"action": "vol_up"}
    if re.fullmatch(r"(?:आवाज़|आवाज|वॉल्यूम|aawaz|awaz|volume)\s+(?:कम\s+करो|घटाओ|धीमी\s+करो|kam\s+karo)", low):
        return "hyperdive_media", {"action": "vol_down"}
    if re.fullmatch(r"(?:आवाज़\s+|आवाज\s+|वॉल्यूम\s+)?(?:म्यूट|mute)\s+(?:करो|करें|karo)", low):
        return "hyperdive_media", {"action": "mute"}
    if re.fullmatch(r"(?:आवाज़\s+|आवाज\s+|वॉल्यूम\s+)?(?:अनम्यूट|unmute)\s+(?:करो|करें|karo)", low):
        return "hyperdive_media", {"action": "unmute"}

    # 11. Window Close & Open App / Site
    if re.fullmatch(r"(?:यह|ये|इस|ye|yeh|is)\s+(?:विंडो|खिड़की|window)\s+(?:बंद\s+करो|बंद\s+करें|band\s+karo)", low):
        return "hyperdive_window", {"action": "close"}

    m_open_site = re.fullmatch(rf"({_SITE_PAT})\s+(?:खोलो|खोलें|चालू\s+करो|चलाओ|kholo|open\s+karo)", low)
    if m_open_site:
        info = _HINDI_SITE_URLS.get(m_open_site.group(1))
        if info:
            return "hyperdive_open", {"target": info[1]}

    m_open_app = re.fullmatch(rf"({_APP_PAT})\s+(?:खोलो|खोलें|चालू\s+करो|kholo|open\s+karo)", low)
    if m_open_app:
        target_app = _HINDI_APPS.get(m_open_app.group(1))
        if target_app:
            return "hyperdive_open", {"target": target_app}

    return None
