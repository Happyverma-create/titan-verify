(() => {
  "use strict";

  if (typeof window.__titanModeCleanup === "function") {
    try { window.__titanModeCleanup(); } catch (_) {}
  }

  const BRIDGE_URL = "http://127.0.0.1:50888/mode";
  const STORAGE_MODE_KEY = "titan_verify_active_mode_v1";
  const STORAGE_EFFORT_KEY = "titan_verify_active_effort_v1";
  const STORAGE_AUTO_KEY = "titan_verify_active_auto_v1";
  const STORAGE_THEME_KEY = "titan_verify_claude_theme_v1";
  const STORAGE_QUOTA_KEY = "titan_verify_helium_usage_v1";

  // Mode dropdown strictly switches titan-verify execution modes (never changes Helium reasoning)
  const MODELS = [
       {
         id: "intelligence",
         name: "Fable 5.2",
         badge: "Intelligence",
         desc: "Most capable — /intelligence 5-provider fusion + Red-Team + Arbiter"
       },
       {
         id: "titan-max",
         name: "Opus 5.5",
         badge: "Titan Max",
         desc: "Deep reasoning — /titan-max local TDD + cloud critic cascade"
       },
       {
         id: "titan-gpu",
         name: "Sonnet 5.5",
         badge: "Titan GPU",
         desc: "Balanced speed & depth — /titan-gpu OpenRouter & Kaggle Dual-T4"
       },
       {
         id: "titan",
         name: "Haiku 5.5",
         badge: "Titan",
         desc: "Fastest verified edits — /titan local TDD, polyglot checks & mutation"
       },
       {
         id: "base",
         name: "Gemini Helium",
         badge: "Base Mode",
         desc: "Direct Gemini Helium without verification gates"
       }
     ];

  // Effort dropdown drives Antigravity's native Gemini Helium reasoning level (xHigh / Extra High -> Max)
  const EFFORTS = [
    { id: "low",    label: "Low",    desc: "Gemini Helium Low reasoning" },
    { id: "medium", label: "Medium", desc: "Gemini Helium Medium reasoning" },
    { id: "high",   label: "High",   desc: "Gemini Helium High reasoning" },
    { id: "max",    label: "Max",    desc: "Gemini Helium Extra High (xHigh) reasoning" }
  ];

  const CLAUDE_STARBURST_SVG = `
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
      <path d="M12 2v20M2 12h20M4.93 4.93l14.14 14.14M19.07 4.93L4.93 19.07M8.17 2.76l7.66 18.48M21.24 8.17L2.76 15.83M15.83 2.76L8.17 21.24M2.76 8.17l18.48 7.66"
            stroke="#D97757" stroke-width="2.2" stroke-linecap="round"/>
    </svg>
  `;

  let currentMode = localStorage.getItem(STORAGE_MODE_KEY) || "intelligence";
  if (!MODELS.some((m) => m.id === currentMode)) currentMode = "intelligence";
  let currentEffort = localStorage.getItem(STORAGE_EFFORT_KEY) || "high";
  if (!EFFORTS.some((e) => e.id === currentEffort)) currentEffort = "high";
  let autoEnabled = localStorage.getItem(STORAGE_AUTO_KEY) !== "false";
  let currentTheme = localStorage.getItem(STORAGE_THEME_KEY) || "dark";
  let bridgeOnline = false;
  let openPopup = null;
  let nativeComputerBtn = null;
  let nativeProjectBtn = null;
  let capturedQuotaText = null;
  let nativeModelLabel = "";
  let effortStatusNote = "";
  let switchingEffort = false;

  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  function clickWithRealCoords(el) {
    if (!el || !el.isConnected) return;
    try { el.focus({ preventScroll: true }); } catch (_) {}
    const r = el.getBoundingClientRect();
    const cx = Math.round(r.left + Math.max(1, r.width) / 2);
    const cy = Math.round(r.top + Math.max(1, r.height) / 2);
    const base = {
      bubbles: true,
      cancelable: true,
      composed: true,
      view: window,
      clientX: cx,
      clientY: cy,
      screenX: cx,
      screenY: cy,
      button: 0,
      buttons: 1,
      pointerId: 1,
      pointerType: "mouse",
      isPrimary: true
    };
    try {
      el.dispatchEvent(new PointerEvent("pointerover", base));
      el.dispatchEvent(new MouseEvent("mouseover", base));
      el.dispatchEvent(new PointerEvent("pointerenter", { ...base, bubbles: false }));
      el.dispatchEvent(new PointerEvent("pointerdown", base));
      el.dispatchEvent(new MouseEvent("mousedown", base));
      el.dispatchEvent(new PointerEvent("pointerup", { ...base, buttons: 0 }));
      el.dispatchEvent(new MouseEvent("mouseup", { ...base, buttons: 0 }));
      el.dispatchEvent(new MouseEvent("click", { ...base, buttons: 0 }));
    } catch (_) {
      el.click();
    }
  }

  function parseEffortFromText(txt) {
    if (!txt) return null;
    if (/extra\s*high|\bx\s*-?\s*high\b|\b(?:extra|max)\b/i.test(txt)) return "max";
    if (/\bmedium\b|\bmed\b/i.test(txt)) return "medium";
    if (/\blow\b|\bminimal\b/i.test(txt)) return "low";
    if (/\bhigh\b/i.test(txt)) return "high";
    return null;
  }

  function matchesTargetEffort(txt, effortId) {
       const clean = (txt || "").replace(/\s+/g, " ").trim();
       if (!clean) return false;
       if (effortId === "max") return /extra[\s-]*high|x[\s-]*high|\b(?:extra|max)\b/i.test(clean);
       if (effortId === "high") return /(?:\b|helium)high\b/i.test(clean) && !/extra[\s-]*high|x[\s-]*high/i.test(clean);
       if (effortId === "medium") return /(?:\b|helium)(?:medium|med)\b/i.test(clean);
       if (effortId === "low") return /(?:\b|helium)(?:low|minimal)\b/i.test(clean);
       return false;
     }



  function syncEffortFromNativeTrigger() {
    const trig = document.querySelector('[data-testid="model-selector-trigger"]');
    if (!trig) return;
    const raw = (trig.textContent || "").replace(/\s+/g, " ").trim();
    if (raw && raw !== nativeModelLabel) {
      nativeModelLabel = raw;
      const quotaMatch = raw.match(/(\d+%)/);
      if (quotaMatch) capturedQuotaText = quotaMatch[1];
      const detected = parseEffortFromText(raw);
      if (detected && detected !== currentEffort) {
        currentEffort = detected;
        localStorage.setItem(STORAGE_EFFORT_KEY, currentEffort);
        render();
      }
    }
  }

  function spacedText(el) {
       const parts = [];
       const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
       let n;
       while ((n = w.nextNode())) {
         const t = (n.nodeValue || "").trim();
         if (t) parts.push(t);
       }
       const joined = parts.join(" ").replace(/\s+/g, " ").trim();
       const aria = (el.getAttribute("aria-label") || "").trim();
       return joined || aria;
     }

     function collectNewInteractive(trig, beforeNodes) {
       const inputBox = document.querySelector('[data-testid="agent-input-box"]');
       const results = [];
       const seen = new Set();
       const skipTags = new Set(["SVG", "PATH", "CIRCLE", "RECT", "LINE", "POLYLINE", "POLYGON", "G", "DEFS", "USE", "STYLE", "SCRIPT"]);

       const visit = (el) => {
         if (!el || el.nodeType !== 1 || !el.isConnected || seen.has(el)) return;
         seen.add(el);
         if (el === trig || el === inputBox || (inputBox && el.contains(inputBox))) return;
         if (host.contains(el) || el.closest("#titan-mode-switcher-host, #titan-clawd-stage")) return;
         if (skipTags.has(el.tagName)) return;

         if (el.shadowRoot) {
           for (const sEl of el.shadowRoot.querySelectorAll("*")) visit(sEl);
         }

         if ((el.tagName === "INPUT" && el.type === "range") || el.getAttribute("role") === "slider") {
           results.push({ el, text: "__SLIDER__", isSlider: true, len: 0, visible: true });
           return;
         }

         const label = spacedText(el);
         if (!label || label.length > 160) return;

         const qm = label.match(/(\d+%\s*(?:left|remaining|used)?)/i);
         if (qm) capturedQuotaText = qm[1].trim();

         const r = el.getBoundingClientRect();
         const cs = window.getComputedStyle(el);
         const visible = r.width > 0 && r.height > 0 && cs.display !== "none" && cs.visibility !== "hidden";
         const role = el.getAttribute("role") || "";
         const isInteractive = ["BUTTON", "LI", "LABEL", "INPUT", "A"].includes(el.tagName) ||
           ["menuitem", "menuitemradio", "option", "radio", "tab", "button"].includes(role) ||
           el.hasAttribute("data-radix-collection-item") || el.hasAttribute("tabindex") ||
           cs.cursor === "pointer" || el.children.length === 0;

         if (isInteractive) {
           results.push({ el, text: label, isSlider: false, len: label.length, visible });
         }
       };

       let newNodeCount = 0;
       for (const el of document.querySelectorAll("body *")) {
         if (!beforeNodes.has(el)) {
           newNodeCount++;
           visit(el);
         }
       }

       results.sort((a, b) => (Number(b.visible) - Number(a.visible)) || (a.len - b.len));
       return { results, newNodeCount };
     }

     function setRangeSliderEffort(slider, effortId) {
       const map = { low: 0, medium: 1, high: 2, max: 3 };
       const ratio = (map[effortId] ?? 2) / 3;
       if (slider.tagName === "INPUT" && slider.type === "range") {
         const min = Number(slider.min || 0), max = Number(slider.max || 3);
         const targetVal = Math.round(min + ratio * (max - min));
         const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value")?.set;
         if (setter) setter.call(slider, String(targetVal)); else slider.value = String(targetVal);
         slider.dispatchEvent(new Event("input", { bubbles: true }));
         slider.dispatchEvent(new Event("change", { bubbles: true }));
         return;
       }
       const r = slider.getBoundingClientRect();
       const cx = Math.round(r.left + Math.max(2, Math.min(r.width - 2, r.width * ratio)));
       const cy = Math.round(r.top + r.height / 2);
       const opts = { bubbles: true, cancelable: true, composed: true, view: window, clientX: cx, clientY: cy, button: 0, buttons: 1, pointerId: 1, pointerType: "mouse", isPrimary: true };
       slider.dispatchEvent(new PointerEvent("pointerdown", opts));
       slider.dispatchEvent(new MouseEvent("mousedown", opts));
       slider.dispatchEvent(new PointerEvent("pointerup", { ...opts, buttons: 0 }));
       slider.dispatchEvent(new MouseEvent("mouseup", { ...opts, buttons: 0 }));
       slider.dispatchEvent(new MouseEvent("click", { ...opts, buttons: 0 }));
     }

     function hoverElement(el) {
       const r = el.getBoundingClientRect();
       const opts = {
         bubbles: true, cancelable: true, composed: true, view: window,
         clientX: Math.round(r.left + Math.max(1, r.width) / 2),
         clientY: Math.round(r.top + Math.max(1, r.height) / 2),
         pointerId: 1, pointerType: "mouse", isPrimary: true
       };
       try {
         el.dispatchEvent(new PointerEvent("pointerover", opts));
         el.dispatchEvent(new MouseEvent("mouseover", opts));
         el.dispatchEvent(new PointerEvent("pointerenter", { ...opts, bubbles: false }));
         el.dispatchEvent(new MouseEvent("mouseenter", { ...opts, bubbles: false }));
         el.dispatchEvent(new PointerEvent("pointermove", opts));
         el.dispatchEvent(new MouseEvent("mousemove", opts));
       } catch (_) {}
     }

     function pickEffortCandidate(pool, effortId, inSubmenu) {
       // 1. Exact Helium + target effort item (e.g. "Gemini Helium High")
       let hit = pool.find((c) => !c.isSlider && /helium/i.test(c.text) && matchesTargetEffort(c.text, effortId));
       if (hit) return hit;

       // Only use generic effort controls inside the Helium submenu.
       if (!inSubmenu) return null;
       hit = pool.find((c) => !c.isSlider && /^(low|minimal|medium|med|high|extra(?: high)?|x[- ]?high|max)$/i.test(c.text.trim()) && matchesTargetEffort(c.text, effortId));
       if (hit) return hit;
       // 3. Slider fallback
       return pool.find((c) => c.isSlider) || null;
     }

     async function setNativeHeliumEffort(effortId) {
       if (switchingEffort) return;
       const trig = document.querySelector('[data-testid="model-selector-trigger"]');
       if (!trig) { effortStatusNote = "Native Helium trigger not found"; render(); return; }
       const clickEl = trig.matches("button, [role='button']") ? trig : (trig.querySelector("button, [role='button']") || trig);

       switchingEffort = true;
       effortStatusNote = "Updating Gemini Helium reasoning...";
       render();

       document.documentElement.setAttribute("data-titan-silent-pick", "true");
       trig.setAttribute("data-titan-anchor-probe", "true");
       await sleep(50);

       const beforeNodes = new Set(document.querySelectorAll("body *"));
       let topItems = [];
       let subItems = [];
       let newNodeCount = 0;

       try {
         clickEl.click();
         let candidates = [];
         for (let i = 0; i < 8; i++) {
           await sleep(50);
           const scan = collectNewInteractive(clickEl, beforeNodes);
           newNodeCount = Math.max(newNodeCount, scan.newNodeCount);
           if (scan.results.length > 0) {
             candidates = scan.results;
             break;
           }
         }
         topItems = [...new Set(candidates.map((c) => c.text))].slice(0, 40);

         let target = pickEffortCandidate(candidates, effortId, false);

         // If top menu only shows the single Helium row + current effort badge, open its submenu/pill
         if (!target && candidates.length > 0) {
           const hCand = candidates.find((c) => /helium/i.test(c.text));
           if (hCand) {
             const hRow = hCand.el.closest('button, [role="menuitem"], [role="option"], [data-radix-collection-item], li') || hCand.el;
             const beforeSub = new Set(document.querySelectorAll("body *"));

             // Step A: Hover + ArrowRight (Radix SubTrigger opens without closing menu)
             hoverElement(hRow);
             try { hRow.focus({ preventScroll: true }); } catch (_) {}
             hRow.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", code: "ArrowRight", bubbles: true }));
             for (let i = 0; i < 5; i++) {
               await sleep(55);
               const subScan = collectNewInteractive(clickEl, beforeSub);
               if (subScan.results.length > 0) {
                 subItems = [...new Set(subScan.results.map((c) => c.text))].slice(0, 30);
                 target = pickEffortCandidate(subScan.results, effortId, true);
                 if (target) break;
               }
             }

             // Step B: Click any nested button/pill inside the Helium row (e.g. the "Low" effort badge)
             if (!target) {
               const innerTrigger = [...hRow.querySelectorAll('button, [role="button"], [aria-haspopup], [tabindex]')].find(
                 (b) => b !== hRow
               ) || [...hRow.querySelectorAll("span, div")].find(
                 (s) => s.children.length === 0 && parseEffortFromText(s.textContent || "") !== null
               );
               if (innerTrigger) {
                 innerTrigger.click();
                 for (let i = 0; i < 6; i++) {
                   await sleep(55);
                   const subScan = collectNewInteractive(clickEl, beforeSub);
                   if (subScan.results.length > 0) {
                     subItems = [...new Set(subScan.results.map((c) => c.text))].slice(0, 30);
                     target = pickEffortCandidate(subScan.results, effortId, true);
                     if (target) break;
                   }
                 }
               }
             }
             if (!target && hRow.isConnected) {
               hRow.click();
               await sleep(130);
               target = pickEffortCandidate(collectNewInteractive(clickEl, beforeSub).results, effortId, true);
             }
           }
         }

         if (target) {
           if (target.isSlider) {
             setRangeSliderEffort(target.el, effortId);
           } else {
             const clickTarget = target.el.closest('button, [role="menuitem"], [role="menuitemradio"], [role="option"], [role="radio"], [role="tab"], [data-radix-collection-item], li, label') || target.el;
             clickTarget.click();
             await sleep(110);
             if (parseEffortFromText(spacedText(trig)) !== effortId && clickTarget.isConnected) {
               clickWithRealCoords(clickTarget);
               await sleep(110);
             }
           }
           for (let i = 0; i < 6; i++) {
             await sleep(60);
             if (parseEffortFromText(spacedText(trig)) === effortId) break;
           }
         }

         const dump = { requested: effortId, newNodeCount, topItems, subItems, picked: target ? target.text : null };
         window.__titanLastPopoverDump = dump;
         console.log("[titan-effort]", dump);
         fetch("http://127.0.0.1:50888/debug", {
           method: "POST",
           headers: { "Content-Type": "text/plain" },
           body: JSON.stringify(dump)
         }).catch(() => {});

         document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", bubbles: true }));
         await sleep(60);
       } finally {
         trig.removeAttribute("data-titan-anchor-probe");
         document.documentElement.removeAttribute("data-titan-silent-pick");
         switchingEffort = false;
       }

       const afterText = spacedText(trig);
       nativeModelLabel = afterText;
       const verified = /helium/i.test(afterText) ? parseEffortFromText(afterText) : null;
       const preview = (subItems.length ? subItems : topItems).slice(0, 4).join(" | ").slice(0, 64);
       if (verified === effortId) {
         currentEffort = effortId;
         localStorage.setItem(STORAGE_EFFORT_KEY, currentEffort);
         effortStatusNote = `Verified: ${afterText}`;
       } else if (verified) {
         currentEffort = verified;
         localStorage.setItem(STORAGE_EFFORT_KEY, currentEffort);
         effortStatusNote = preview ? `Saw(${newNodeCount}): ${preview}` : `Empty(${newNodeCount}) ${afterText}`;
       } else {
         effortStatusNote = preview ? `Saw(${newNodeCount}): ${preview}` : (afterText ? `Native: ${afterText}` : "Use link below");
       }
       syncBridge();
     }







  function openNativeHeliumPickerVisibly() {
    const trig = document.querySelector('[data-testid="model-selector-trigger"]');
    if (!trig) return;
    openPopup = null;
    render();
    trig.setAttribute("data-titan-temp-visible", "true");
    setTimeout(() => {
      clickWithRealCoords(trig);
      const cleanup = () => {
        setTimeout(() => {
          trig.removeAttribute("data-titan-temp-visible");
          syncEffortFromNativeTrigger();
          render();
        }, 220);
        document.removeEventListener("click", cleanup, true);
      };
      setTimeout(() => document.addEventListener("click", cleanup, true), 150);
    }, 40);
  }

  function getQuotaState() {
    const now = Date.now();
    const windowMs = 5 * 60 * 60 * 1000;
    let data = { count: 0, resetAt: now + windowMs, limit: 50 };
    try {
      const saved = JSON.parse(localStorage.getItem(STORAGE_QUOTA_KEY) || "null");
      if (saved && typeof saved.resetAt === "number" && saved.resetAt > now) {
        data = { ...data, ...saved };
      } else {
        localStorage.setItem(STORAGE_QUOTA_KEY, JSON.stringify(data));
      }
    } catch (_) {}
    return data;
  }

  function recordHeliumTurn() {
    const q = getQuotaState();
    q.count = Math.min(q.limit, (q.count || 0) + 1);
    try { localStorage.setItem(STORAGE_QUOTA_KEY, JSON.stringify(q)); } catch (_) {}
    render();
  }

  const themeStyle = document.createElement("style");
  themeStyle.id = "titan-claude-quick-theme";
  document.head.appendChild(themeStyle);

  function applyClaudeTheme(theme) {
    currentTheme = theme === "light" ? "light" : "dark";
    localStorage.setItem(STORAGE_THEME_KEY, currentTheme);
    const isDark = currentTheme === "dark";

    const bg = isDark ? "#171716" : "#faf9f5";
    const sidebar = isDark ? "#1f1f1e" : "#efede6";
    const promptBg = isDark ? "#2b2b29" : "#ffffff";
    const promptBorder = isDark ? "#3a3a37" : "#dcd7ca";
    const promptFocus = isDark ? "#4e4e4a" : "#c96442";
    const seam = isDark ? "#2a2a28" : "#e2ded2";
    const fg = isDark ? "#ecebe6" : "#141413";
    const mutedFg = isDark ? "#8f8d87" : "#5c5a54";
    const newBtnBg = isDark ? "#2b2b29" : "#ffffff";
    const newBtnBorder = isDark ? "#353532" : "#dcd7ca";
    const accent = isDark ? "#d97757" : "#c96442";

    themeStyle.textContent = `
      :root, html, body {
        --background: ${bg} !important;
        --foreground: ${fg} !important;
        --primary: ${accent} !important;
        --primary-foreground: #ffffff !important;
        --secondary: ${promptBg} !important;
        --muted: ${sidebar} !important;
        --muted-foreground: ${mutedFg} !important;
        --border: ${seam} !important;
        --card: ${isDark ? "#1d1d1c" : "#ffffff"} !important;
        --card-border: ${seam} !important;
        --sidebar: ${sidebar} !important;
        --sidebar-secondary: ${promptBg} !important;
        --sidebar-muted: ${mutedFg} !important;
        --focus-ring-color: ${accent} !important;
        color-scheme: ${isDark ? "dark" : "light"} !important;
      }

      html, body, #root, main, [role="main"] {
        background-color: ${bg} !important;
        color: ${fg} !important;
        font-family: Inter, ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif !important;
      }

      aside, nav, [data-testid="conversation-list-sidebar"] {
        background-color: ${sidebar} !important;
        border-color: ${seam} !important;
      }

      [data-testid="new-conversation-button"] {
        background-color: ${newBtnBg} !important;
        border: 1px solid ${newBtnBorder} !important;
        color: ${fg} !important;
        border-radius: 8px !important;
      }

      [data-testid="new-conversation-button"]:hover {
        background-color: ${isDark ? "#333330" : "#f5f3ec"} !important;
      }

      [data-testid="conversation-row-sidebar"] {
        border-radius: 7px !important;
        color: ${isDark ? "#d4d2cc" : "#1f1f1e"} !important;
        font-size: 13px !important;
      }

      [data-testid="conversation-row-sidebar"]:hover {
        background-color: ${isDark ? "#292927" : "#e5e2d8"} !important;
      }

      /* Keep native model-selector-trigger parked offscreen normally */
      [data-testid="model-selector-trigger"]:not([data-titan-temp-visible="true"]):not([data-titan-anchor-probe="true"]) {
        position: fixed !important;
        left: -9999px !important;
        top: 0 !important;
        width: 1px !important;
        height: 1px !important;
        opacity: 0 !important;
        overflow: hidden !important;
        pointer-events: none !important;
      }

      /* While programmatically switching Helium effort, anchor trigger on-screen invisibly so popovers open reliably */
      [data-testid="model-selector-trigger"][data-titan-anchor-probe="true"] {
        position: fixed !important;
        right: 90px !important;
        bottom: 54px !important;
        width: auto !important;
        height: auto !important;
        opacity: 0.001 !important;
        pointer-events: auto !important;
        z-index: 2147483644 !important;
      }

      [data-testid="model-selector-trigger"][data-titan-temp-visible="true"] {
        position: fixed !important;
        right: 28px !important;
        bottom: 58px !important;
        z-index: 2147483645 !important;
        opacity: 1 !important;
        pointer-events: auto !important;
        background: #2b2b29 !important;
        border: 1px solid #3f3f3c !important;
        border-radius: 8px !important;
        padding: 4px 10px !important;
      }

      /* Cloak native popover during silent effort switch */
      html[data-titan-silent-pick="true"] [role="menu"],
      html[data-titan-silent-pick="true"] [role="listbox"],
      html[data-titan-silent-pick="true"] [data-radix-popper-content-wrapper],
      html[data-titan-silent-pick="true"] [data-floating-ui-portal] {
        opacity: 0.001 !important;
      }

      [data-titan-hidden="true"] {
        display: none !important;
      }

      /* Strip outer double-box shells wrapping agent-input-box */
      [data-titan-outer-shell="true"] {
        background: transparent !important;
        background-color: transparent !important;
        border: none !important;
        box-shadow: none !important;
        outline: none !important;
        padding: 0 !important;
      }

      /* Single-line Claude Code prompt bar (#2B2B29, block shell so editor keeps full width & typing) */
         [data-testid="agent-input-box"] {
           background-color: ${promptBg} !important;
           background: ${promptBg} !important;
           border: 1px solid ${promptBorder} !important;
           border-radius: 10px !important;
           box-shadow: 0 1px 4px rgba(0, 0, 0, 0.22) !important;
           outline: none !important;
           padding: 8px 10px !important;
           min-height: 40px !important;
           display: block !important;
           box-sizing: border-box !important;
           cursor: text !important;
         }

         [data-testid="agent-input-box"]:focus-within {
           border-color: ${promptFocus} !important;
         }

         [data-testid="agent-input-box"] > div,
         [data-testid="agent-input-box"] > form {
           width: 100% !important;
         }

         [data-testid="agent-input-box"] div:not([role="button"]),
         [data-testid="agent-input-box"] form {
           background: transparent !important;
           background-color: transparent !important;
           border: none !important;
           box-shadow: none !important;
           outline: none !important;
           border-radius: 0 !important;
           min-height: 0 !important;
           padding-top: 0 !important;
           padding-bottom: 0 !important;
           margin-top: 0 !important;
           margin-bottom: 0 !important;
         }

         [data-titan-flex-row="true"] {
           display: flex !important;
           flex-direction: row !important;
           align-items: center !important;
           justify-content: space-between !important;
           gap: 8px !important;
           width: 100% !important;
           min-height: 24px !important;
           padding: 0 !important;
           margin: 0 !important;
         }

         [data-titan-editor-col="true"] {
           order: 0 !important;
           flex: 1 1 0% !important;
           min-width: 120px !important;
           display: block !important;
           position: relative !important;
           padding: 0 !important;
           margin: 0 !important;
         }

         [data-titan-contents="true"] {
           display: contents !important;
         }

         [data-testid="agent-input-box"] textarea,
         [data-testid="agent-input-box"] [contenteditable="true"] {
           background: transparent !important;
           color: ${fg} !important;
           font-size: 13.5px !important;
           line-height: 22px !important;
           min-height: 22px !important;
           width: 100% !important;
           display: block !important;
           padding: 0 !important;
           margin: 0 !important;
           pointer-events: auto !important;
           user-select: text !important;
           -webkit-user-select: text !important;
         }

         [data-testid="agent-input-box"] [contenteditable="true"] p {
           margin: 0 !important;
           padding: 0 !important;
           line-height: 22px !important;
         }

         [data-titan-placeholder-abs="true"] {
           top: 50% !important;
           bottom: auto !important;
           transform: translateY(-50%) !important;
           margin: 0 !important;
           padding: 0 !important;
           line-height: 22px !important;
         }

         [data-titan-editor-col="true"] [data-titan-placeholder-abs="true"] {
           left: 0 !important;
         }

         [data-titan-placeholder-leaf="true"] {
           margin: 0 !important;
           padding: 0 !important;
           line-height: 22px !important;
         }

         /* Left "+" button inline */
      [data-titan-cc-plus="true"] {
        order: -1 !important;
        flex: 0 0 auto !important;
        width: 24px !important;
        height: 24px !important;
        min-width: 24px !important;
        min-height: 24px !important;
        padding: 0 !important;
        margin: 0 !important;
        background: transparent !important;
        border: none !important;
        color: ${isDark ? "#9e9c96" : "#5c5a54"} !important;
        display: inline-flex !important;
        align-items: center !important;
        justify-content: center !important;
        border-radius: 6px !important;
      }

      [data-titan-cc-plus="true"]:hover {
        background: ${isDark ? "rgba(255,255,255,0.08)" : "rgba(0,0,0,0.06)"} !important;
        color: ${fg} !important;
      }

      /* Right voice/send button inline — removes the glaring white circle completely */
      [data-titan-cc-action="true"],
      [data-titan-cc-action="true"] div,
      [data-titan-cc-action="true"] span {
        background: transparent !important;
        background-color: transparent !important;
        border: none !important;
        box-shadow: none !important;
      }

      [data-titan-cc-action="true"] {
        order: 2 !important;
        flex: 0 0 auto !important;
        width: 26px !important;
        height: 26px !important;
        min-width: 26px !important;
        min-height: 26px !important;
        padding: 0 !important;
        margin: 0 !important;
        border-radius: 7px !important;
        color: ${mutedFg} !important;
        display: inline-flex !important;
        align-items: center !important;
        justify-content: center !important;
        opacity: 0.55 !important;
        transition: opacity 120ms ease, background-color 120ms ease !important;
      }

      [data-titan-cc-action="true"]:hover {
        opacity: 1 !important;
        background-color: ${isDark ? "#383835" : "#e5e2d8"} !important;
        color: ${fg} !important;
      }

      [data-titan-cc-action="true"] svg {
        color: currentColor !important;
      }

      [data-testid="send-button"]:not(:disabled) {
        opacity: 1 !important;
        background-color: ${accent} !important;
        background: ${accent} !important;
        color: #ffffff !important;
      }

      /* Bottom-left footer controls */
      #titan-claude-footer button {
        background: transparent !important;
        border: none !important;
        box-shadow: none !important;
        color: ${mutedFg} !important;
        font-size: 12px !important;
        padding: 3px 6px !important;
        border-radius: 6px !important;
        display: inline-flex !important;
        align-items: center !important;
        gap: 4px !important;
      }

      #titan-claude-footer button:hover {
        background: ${isDark ? "rgba(255,255,255,0.06)" : "rgba(0,0,0,0.05)"} !important;
        color: ${fg} !important;
      }

      #titan-claude-footer button:focus:not(:focus-visible) {
        outline: none !important;
        box-shadow: none !important;
      }

      pre {
        background-color: ${isDark ? "#121211" : "#f4f2eb"} !important;
        border: 1px solid ${seam} !important;
        border-radius: 10px !important;
        padding: 12px 14px !important;
        font-family: "JetBrains Mono", "Fira Code", ui-monospace, SFMono-Regular, Menlo, monospace !important;
      }

      ::-webkit-scrollbar { width: 7px; height: 7px; }
      ::-webkit-scrollbar-thumb { background: rgba(236, 235, 230, 0.12); border-radius: 999px; }
      ::-webkit-scrollbar-thumb:hover { background: ${accent}; }
    `;
  }

  // Claude Code Bottom-Right Controls: [Mode Model] [Helium Effort] [Auto toggle]
  const host = document.createElement("div");
  host.id = "titan-mode-switcher-host";
  const shadow = host.attachShadow({ mode: "open" });

  shadow.innerHTML = `
    <style>
      :host {
        font-family: Inter, ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        display: inline-flex;
        align-items: center;
        position: relative;
        z-index: 2147483600;
      }
      .bar {
        display: inline-flex; align-items: center; gap: 6px;
        color: #c2c0ba; padding: 1px 2px;
      }
      .bar.floating {
        position: fixed; right: 18px; bottom: 16px;
        background: #2b2b29; border: 1px solid #3a3a37;
        border-radius: 999px; padding: 4px 10px;
        box-shadow: 0 8px 24px rgba(0,0,0,0.45);
      }
      .bar.light { color: #5c5a54; }
      button {
        appearance: none; border: none; background: transparent; color: inherit;
        cursor: pointer; font-size: 12px; font-weight: 500; border-radius: 6px;
        padding: 3px 6px; display: inline-flex; align-items: center; gap: 4px;
        line-height: 1.2; white-space: nowrap;
      }
      button:hover { background: rgba(255, 255, 255, 0.07); color: #ecebe6; }
      .bar.light button:hover { background: rgba(0, 0, 0, 0.06); color: #141413; }
      .effort-btn { color: #8c8a83; font-weight: 400; }
      .effort-btn:hover { color: #ecebe6; }
      .auto-btn { color: #b5b3ad; font-weight: 400; gap: 6px; padding-right: 4px; }
      .pill {
        width: 24px; height: 13px; border-radius: 999px;
        background: #353532; position: relative; display: inline-block;
        transition: background 140ms ease;
      }
      .pill::after {
        content: ""; position: absolute; top: 2px; left: 2px;
        width: 9px; height: 9px; border-radius: 50%;
        background: #8f8d87; transition: transform 140ms ease, background 140ms ease;
      }
      .pill.on { background: #52524d; }
      .pill.on::after { transform: translateX(11px); background: #ecebe6; }
      .menu {
        position: absolute; right: 0; bottom: calc(100% + 8px); width: 326px;
        background: #232321; color: #ecebe6; border: 1px solid #353532;
        border-radius: 10px; padding: 6px; display: none;
        box-shadow: 0 16px 40px rgba(0,0,0,0.65);
      }
      .menu.narrow { width: 274px; }
      .menu.light { background: #ffffff; color: #141413; border-color: #dcd7ca; }
      .menu.open { display: block; }
      .hdr-row { display: flex; align-items: center; justify-content: space-between; padding: 4px 9px 4px; }
      .hdr { font-size: 10.5px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em; color: #7e7c76; }
      .theme-chip { font-size: 10.5px; color: #8f8d87; padding: 2px 6px; border-radius: 5px; }
      .item {
        width: 100%; text-align: left; border-radius: 7px; padding: 7px 9px;
        display: flex; flex-direction: column; align-items: flex-start; gap: 2px;
      }
      .item.active { background: rgba(217, 119, 87, 0.14); }
      .row { width: 100%; display: flex; align-items: center; justify-content: space-between; }
      .title { display: inline-flex; align-items: center; gap: 6px; font-weight: 600; font-size: 12.5px; }
      .check { color: #d97757; font-size: 12px; width: 14px; display: inline-block; }
      .badge { font-size: 10px; padding: 1px 6px; border-radius: 5px; background: rgba(255,255,255,0.06); color: #8f8d87; }
      .menu.light .badge { background: rgba(0,0,0,0.06); color: #5c5a54; }
      .desc { font-size: 11px; opacity: 0.72; padding-left: 20px; white-space: normal; }
      .quota-box {
        margin-top: 6px; padding: 8px 9px; border-radius: 8px;
        background: rgba(0, 0, 0, 0.28); border: 1px solid rgba(255, 255, 255, 0.06);
      }
      .menu.light .quota-box { background: #f5f3ec; border-color: #e2ded2; }
      .quota-top { display: flex; align-items: center; justify-content: space-between; font-size: 11px; margin-bottom: 5px; }
      .quota-label { font-weight: 600; color: #d2d0ca; }
      .menu.light .quota-label { color: #1f1f1e; }
      .quota-val { color: #8f8d87; font-size: 10.5px; }
      .quota-track { width: 100%; height: 5px; border-radius: 999px; background: rgba(255, 255, 255, 0.1); overflow: hidden; }
      .menu.light .quota-track { background: rgba(0, 0, 0, 0.1); }
      .quota-fill { height: 100%; border-radius: 999px; background: linear-gradient(90deg, #d97757, #e3886a); transition: width 200ms ease; }
      .quota-sub { display: flex; align-items: center; justify-content: space-between; font-size: 10px; color: #7e7c76; margin-top: 5px; }
      .reset-btn { font-size: 10px; padding: 1px 5px; color: #d97757; border-radius: 4px; }
      .effort-foot {
        margin-top: 5px; padding: 6px 9px 2px; border-top: 1px solid rgba(255,255,255,0.06);
        font-size: 10px; color: #8f8d87; display: flex; flex-direction: column; gap: 4px;
      }
      .native-link { align-self: flex-start; font-size: 10.5px; color: #d97757; padding: 2px 0; }
    </style>
    <div class="menu" id="modelMenu" role="listbox" aria-label="Modes"></div>
    <div class="menu narrow" id="effortMenu" role="listbox" aria-label="Gemini Helium Effort"></div>
    <div class="bar" id="bar">
      <button id="modelBtn" title="Select Titan Verify mode">
        <span id="activeModelLabel">Fable 5.2</span>
      </button>
      <button id="effortBtn" class="effort-btn" title="Change Gemini Helium reasoning effort">
        <span id="activeEffortLabel">High</span>
      </button>
      <button id="autoBtn" class="auto-btn" title="Permission mode"><span id="permDot" style="width:6px;height:6px;border-radius:50%;background:#3b82f6;display:inline-block;flex-shrink:0"></span><span id="permLabel">Accept edits</span><svg width="10" height="10" viewBox="0 0 12 12" fill="none" aria-hidden="true" style="opacity:0.7;flex-shrink:0"><path d="M3 4.5L6 7.5L9 4.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg><span class="pill" id="autoPill" style="display:none"></span></button>
    </div>
  `;

  const bar = shadow.getElementById("bar");
  const modelMenu = shadow.getElementById("modelMenu");
  const effortMenu = shadow.getElementById("effortMenu");
  const modelBtn = shadow.getElementById("modelBtn");
  const effortBtn = shadow.getElementById("effortBtn");
  const autoBtn = shadow.getElementById("autoBtn");
  const autoPill = shadow.getElementById("autoPill");
  const activeModelLabel = shadow.getElementById("activeModelLabel");
  const activeEffortLabel = shadow.getElementById("activeEffortLabel");

  async function syncBridge() {
    const payload = JSON.stringify({ mode: currentMode, effort: currentEffort, auto: autoEnabled });
    bridgeOnline = false;
    try {
      const res = await fetch(BRIDGE_URL, {
        method: "POST",
        headers: { "Content-Type": "text/plain" },
        body: payload,
      });
      if (res.ok) {
        bridgeOnline = true;
        render();
        return;
      }
    } catch (err) {
      console.warn("[titan-bridge] cors fetch failed:", err);
    }
    try {
      await fetch(BRIDGE_URL, {
        method: "POST",
        mode: "no-cors",
        headers: { "Content-Type": "text/plain" },
        body: payload,
      });
      bridgeOnline = true;
    } catch (err) {
      console.warn("[titan-bridge] no-cors fetch failed:", err);
    }
    try {
      const q = new URLSearchParams({
        mode: currentMode,
        effort: currentEffort,
        auto: String(autoEnabled),
        t: String(Date.now())
      });
      const img = new Image();
      img.onload = () => { bridgeOnline = true; render(); };
      img.onerror = () => { render(); };
      img.src = `http://127.0.0.1:50888/set?${q.toString()}`;
    } catch (_) {}
    render();
  }
    /* TITAN_STARTUP_BRIDGE_SYNC */
    setTimeout(() => { try { syncBridge(); } catch (_) {} }, 1500);


  function render() {
    const isLight = currentTheme === "light";
    bar.classList.toggle("light", isLight);
    modelMenu.classList.toggle("light", isLight);
    effortMenu.classList.toggle("light", isLight);
    modelMenu.classList.toggle("open", openPopup === "model");
    effortMenu.classList.toggle("open", openPopup === "effort");

    const activeModel = MODELS.find((m) => m.id === currentMode) || MODELS[0];
    const activeEffort = EFFORTS.find((e) => e.id === currentEffort) || EFFORTS[2];
    activeModelLabel.textContent = activeModel.name;
    activeEffortLabel.textContent = activeEffort.label;
    autoPill.classList.toggle("on", autoEnabled);

    modelMenu.innerHTML = `
      <div class="hdr-row">
        <span class="hdr">Mode</span>
        <button class="theme-chip" id="themeToggleChip" title="Switch Dark / Light theme">${isLight ? "☾ Dark" : "☀ Light"}</button>
      </div>
    `;
    modelMenu.querySelector("#themeToggleChip").onclick = (ev) => {
      ev.stopPropagation();
      applyClaudeTheme(isLight ? "dark" : "light");
      render();
    };

    for (const m of MODELS) {
      const isSelected = m.id === currentMode;
      const btn = document.createElement("button");
      btn.className = `item${isSelected ? " active" : ""}`;
      btn.innerHTML = `
        <div class="row">
          <span class="title"><span class="check">${isSelected ? "✓" : ""}</span>${m.name}</span>
          <span class="badge">${m.badge}</span>
        </div>
        <div class="desc">${m.desc}</div>
      `;
      btn.onclick = (ev) => {
        ev.stopPropagation();
        currentMode = m.id;
        localStorage.setItem(STORAGE_MODE_KEY, currentMode);
        openPopup = null;
        syncBridge();
        if (!/helium/i.test(nativeModelLabel || "")) setNativeHeliumEffort(currentEffort);
      };
      modelMenu.appendChild(btn);
    }

    const q = getQuotaState();
    const pct = Math.min(100, Math.round((q.count / q.limit) * 100));
    const minsLeft = Math.max(1, Math.round((q.resetAt - Date.now()) / 60000));
    const hrs = Math.floor(minsLeft / 60);
    const mins = minsLeft % 60;
    const resetText = hrs > 0 ? `Resets in ${hrs}h ${mins}m` : `Resets in ${mins}m`;

    const qBox = document.createElement("div");
    qBox.className = "quota-box";
    qBox.innerHTML = `
      <div class="quota-top">
        <span class="quota-label">Gemini Helium Usage Limit</span>
        <span class="quota-val">${capturedQuotaText || `${q.count} / ${q.limit} (${pct}%)`}</span>
      </div>
      <div class="quota-track"><div class="quota-fill" style="width:${pct}%"></div></div>
      <div class="quota-sub">
        <span>${bridgeOnline ? "Synced: " + activeModel.badge : "Bridge offline"} · ${resetText}</span>
        <button class="reset-btn" id="resetQuotaBtn" title="Reset session counter">Reset</button>
      </div>
    `;
    qBox.querySelector("#resetQuotaBtn").onclick = (ev) => {
      ev.stopPropagation();
      localStorage.removeItem(STORAGE_QUOTA_KEY);
      render();
    };
    modelMenu.appendChild(qBox);

    effortMenu.innerHTML = `<div class="hdr-row"><span class="hdr">Gemini Helium Reasoning</span></div>`;
    for (const ef of EFFORTS) {
      const isSelected = ef.id === currentEffort;
      const btn = document.createElement("button");
      btn.className = `item${isSelected ? " active" : ""}`;
      btn.innerHTML = `
        <div class="row">
          <span class="title"><span class="check">${isSelected ? "✓" : ""}</span>${ef.label}</span>
          ${ef.id === "max" ? '<span class="badge">xHigh</span>' : ""}
        </div>
        <div class="desc">${ef.desc}</div>
      `;
      btn.onclick = (ev) => {
        ev.stopPropagation();
        openPopup = null;
        setNativeHeliumEffort(ef.id);
      };
      effortMenu.appendChild(btn);
    }

    const efFoot = document.createElement("div");
    efFoot.className = "effort-foot";
    efFoot.innerHTML = `
      <span>${effortStatusNote || (nativeModelLabel ? `Engine: ${nativeModelLabel}` : "Controls Gemini Helium reasoning")}</span>
      <button class="native-link" id="openNativeModelBtn">Open native Helium menu ↗</button>
    `;
    efFoot.querySelector("#openNativeModelBtn").onclick = (ev) => {
      ev.stopPropagation();
      openNativeHeliumPickerVisibly();
    };
    effortMenu.appendChild(efFoot);
  }

  modelBtn.onclick = (e) => {
    e.stopPropagation();
    openPopup = openPopup === "model" ? null : "model";
    render();
  };
  effortBtn.onclick = (e) => {
    e.stopPropagation();
    syncEffortFromNativeTrigger();
    openPopup = openPopup === "effort" ? null : "effort";
    render();
  };
  autoBtn.onclick = (e) => {
    e.stopPropagation();
    autoEnabled = !autoEnabled;
    localStorage.setItem(STORAGE_AUTO_KEY, String(autoEnabled));
    openPopup = null;
    syncBridge();
  };
// ORION_SHADOW_PERM_START
{
  const _permDot = shadow.getElementById("permDot");
  const _permLabel = shadow.getElementById("permLabel");
  const _PERM_BRIDGE = "http://127.0.0.1:50888";
  const _PERM_ROUTE = "/execution-mode";
  const _PERM_MENU_ID = "orion-cc-perm-menu";

  const _PERM_MODES = [
    {
      id: "default",
      label: "Manual",
      color: "#f59e0b",
      nativeTargets: [/^request\s+review\b/i],
      desc: "Sandbox Off · Asks every time · Workspace only",
    },
    {
      id: "acceptEdits",
      label: "Accept edits",
      color: "#3b82f6",
      nativeTargets: [/^default\b/i, /^request\s+review\b/i],
      desc: "Sandbox On · Runs in sandbox; asks outside · Workspace + temp",
    },
    {
      id: "auto",
      label: "Auto",
      color: "#10b981",
      nativeTargets: [/^auto(\s*\(preview\))?\b/i],
      desc: "Sandbox On · Safe commands auto-run; risky ones ask · Workspace + temp",
    },
    {
      id: "bypassPermissions",
      label: "Bypass permissions",
      color: "#ef4444",
      nativeTargets: [/^turbo(\s+mode)?\b/i],
      desc: "Sandbox Off · Runs everything, no prompting · Whole disk",
    },
  ];

  const _PERM_ALIAS = {
    default: "default", manual: "default", request_review: "default", "request review": "default",
    acceptedits: "acceptEdits", accept_edits: "acceptEdits", balanced: "acceptEdits",
    auto: "auto", autonomous: "auto", "auto (preview)": "auto",
    bypasspermissions: "bypassPermissions", bypass_permissions: "bypassPermissions", turbo: "bypassPermissions", "turbo mode": "bypassPermissions",
  };

  let _permCurrent = "acceptEdits";
  let _permOpen = false;
  let _syncBusy = false;

  function _normPerm(v) {
    return _PERM_ALIAS[String(v || "acceptEdits").trim().toLowerCase()] || "acceptEdits";
  }

  function _getPermObj(id) {
    return _PERM_MODES.find((m) => m.id === id) || _PERM_MODES[1];
  }

  function _renderPermBtn() {
    const m = _getPermObj(_permCurrent);
    if (_permDot) _permDot.style.background = m.color;
    if (_permLabel) _permLabel.textContent = m.label;
    autoBtn.title = m.label + " (" + m.id + ") — " + m.desc;
  }

  function _closePermMenu() {
    _permOpen = false;
    const el = document.getElementById(_PERM_MENU_ID);
    if (el) el.remove();
  }

  function _fireNativeClick(el) {
    if (!el) return;
    const opts = { bubbles: true, cancelable: true, composed: true, button: 0, view: window };
    try { el.dispatchEvent(new PointerEvent("pointerdown", { ...opts, pointerType: "mouse", isPrimary: true })); } catch (_e) {}
    try { el.dispatchEvent(new MouseEvent("mousedown", opts)); } catch (_e) {}
    try { el.dispatchEvent(new PointerEvent("pointerup", { ...opts, pointerType: "mouse", isPrimary: true })); } catch (_e) {}
    try { el.dispatchEvent(new MouseEvent("mouseup", opts)); } catch (_e) {}
    try { el.click(); } catch (_e) {}
  }

  function _firstLine(el) {
    const raw = (el && (el.innerText || el.textContent) || "").trim();
    const lines = raw.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
    return lines[0] || "";
  }

  function _findNativePermissionTrigger() {
    const EXCLUDE_RE = /\b(plan|planning|fast|effort|thinking|reasoning|helium|fable|opus|sonnet|haiku|send|stop|attach|upload|image)\b/i;
    const PRESET_RE = /^(request\s+review|default|auto(\s*\(preview\))?|turbo(\s+mode)?|from\s+settings)$/i;
    const ARIA_PERM_RE = /(permission|execution|preset|sandbox|terminal\s+policy|approval)/i;

    const candidates = Array.from(document.querySelectorAll('button, [role="button"], [role="combobox"]'));
    let best = null;
    let bestScore = -1;

    for (const el of candidates) {
      if (!el || !el.isConnected) continue;
      if (el.closest("#" + _PERM_MENU_ID)) continue;
      const root = el.getRootNode && el.getRootNode();
      if (root && root === shadow) continue;

      const txt = (el.textContent || "").replace(/\s+/g, " ").trim();
      const aria = ((el.getAttribute("aria-label") || "") + " " + (el.getAttribute("title") || "") + " " + (el.getAttribute("data-testid") || "")).trim();
      if (EXCLUDE_RE.test(txt) || EXCLUDE_RE.test(aria)) continue;

      const isPresetTxt = PRESET_RE.test(txt);
      const isPermAria = ARIA_PERM_RE.test(aria);
      if (!isPresetTxt && !isPermAria) continue;

      let score = 0;
      if (isPresetTxt) score += 12;
      if (isPermAria) score += 10;
      if (el.getAttribute("aria-haspopup")) score += 6;
      if (el.hasAttribute("aria-expanded")) score += 5;

      const r = el.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) {
        if (r.width <= 220 && r.height <= 48) score += 4;
        if (r.top >= window.innerHeight * 0.45) score += 6;
      }
      // Boost triggers inside a composer/input container (even when hidden by Claude Code CSS)
      let p = el.parentElement;
      for (let d = 0; d < 6 && p; d++, p = p.parentElement) {
        if (p.querySelector && p.querySelector('textarea, [contenteditable="true"]')) {
          score += 8;
          break;
        }
      }

      if (score > bestScore) {
        bestScore = score;
        best = el;
      }
    }
    return best;
  }

  function _findNativePermissionItems() {
    const sel = '[role="menuitem"], [role="menuitemradio"], [role="option"], [data-radix-collection-item], [role="menu"] button, [role="listbox"] button, [data-radix-popper-content-wrapper] button, [data-radix-popper-content-wrapper] [tabindex]';
    const raw = Array.from(document.querySelectorAll(sel)).filter((el) => {
      if (!el || !el.isConnected || el.closest("#" + _PERM_MENU_ID)) return false;
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.height > 0;
    });
    if (!raw.length) return [];

    // Group items by their nearest popup/menu container and verify it is the real Permissions menu (NOT Plan/Fast)
    const groups = new Map();
    for (const el of raw) {
      const box = el.closest('[role="menu"], [role="listbox"], [data-radix-popper-content-wrapper], [role="dialog"]') || el.parentElement;
      if (!box) continue;
      if (!groups.has(box)) groups.set(box, []);
      groups.get(box).push(el);
    }

    for (const [, items] of groups.entries()) {
      const joined = items.map((i) => _firstLine(i).toLowerCase()).join(" | ");
      if (/\bplanning\b|\bfast\b/.test(joined) && !/\bturbo\b|\brequest\s+review\b/.test(joined)) {
        continue;
      }
      let hits = 0;
      if (/\brequest\s+review\b/.test(joined)) hits++;
      if (/\bturbo\b/.test(joined)) hits++;
      if (/\bauto\b/.test(joined)) hits++;
      if (/\bdefault\b/.test(joined)) hits++;
      if (hits >= 2) return items;
    }
    return [];
  }

  async function _applyNativeAntigravityPermission(modeId) {
    if (_syncBusy) return false;
    _syncBusy = true;
    try {
      const m = _getPermObj(modeId);
      const trigger = _findNativePermissionTrigger();
      if (!trigger) {
        console.warn("[McCarthy V15] Native Antigravity permissions picker not found in DOM; updated GEMINI.md only.");
        return false;
      }

      // Already set to the exact first-choice native preset? Skip opening menu
      const curTxt = (trigger.textContent || "").replace(/\s+/g, " ").trim();
      if (m.nativeTargets[0] && m.nativeTargets[0].test(curTxt)) {
        return true;
      }

      _fireNativeClick(trigger);

      let items = [];
      for (let attempt = 0; attempt < 10; attempt++) {
        await new Promise((r) => setTimeout(r, 45));
        items = _findNativePermissionItems();
        if (items.length) break;
      }

      if (!items.length) {
        // Safety: close whatever popped up so we never leave a stray menu open
        document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
        console.warn("[McCarthy V15] Opened native trigger but no Request Review / Auto / Turbo menu appeared; aborted safely.");
        return false;
      }

      let chosen = null;
      for (const rx of m.nativeTargets) {
        chosen = items.find((el) => rx.test(_firstLine(el)));
        if (chosen) break;
      }

      if (!chosen) {
        document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
        return false;
      }

      _fireNativeClick(chosen);
      return true;
    } catch (err) {
      console.warn("[McCarthy V15] Native permission switch error:", err);
      return false;
    } finally {
      _syncBusy = false;
    }
  }

  async function _selectPermMode(id) {
    const norm = _normPerm(id);
    _permCurrent = norm;
    _renderPermBtn();
    _closePermMenu();

    // 1. Switch Antigravity's real native composer permissions preset
    await _applyNativeAntigravityPermission(norm);

    // 2. Persist and sync GEMINI.md via titan_mode_bridge
    try {
      const r = await fetch(_PERM_BRIDGE + _PERM_ROUTE, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ exec_mode: norm, execution_mode: norm, mode: norm }),
      });
      if (r.ok) {
        const d = await r.json().catch(() => ({}));
        const ret = d.exec_mode || d.execution_mode;
        if (ret) {
          _permCurrent = _normPerm(ret);
          _renderPermBtn();
        }
      }
    } catch (_e) {}
  }

  function _openPermMenu() {
    _closePermMenu();
    _permOpen = true;
    const rect = autoBtn.getBoundingClientRect();
    const menu = document.createElement("div");
    menu.id = _PERM_MENU_ID;
    Object.assign(menu.style, {
      position: "fixed",
      zIndex: "999999",
      width: "296px",
      background: "#1c1c1e",
      border: "1px solid rgba(255,255,255,0.12)",
      borderRadius: "10px",
      padding: "6px",
      boxShadow: "0 12px 32px rgba(0,0,0,0.55)",
      fontFamily: "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif",
      color: "#e4e4e7",
    });

    const hdr = document.createElement("div");
    hdr.textContent = "PERMISSION MODE";
    Object.assign(hdr.style, {
      fontSize: "10px",
      fontWeight: "600",
      letterSpacing: "0.06em",
      color: "#71717a",
      padding: "4px 8px 6px",
    });
    menu.appendChild(hdr);

    for (const m of _PERM_MODES) {
      const active = m.id === _permCurrent;
      const row = document.createElement("button");
      row.type = "button";
      Object.assign(row.style, {
        width: "100%",
        textAlign: "left",
        background: active ? "rgba(255,255,255,0.08)" : "transparent",
        border: "none",
        borderRadius: "7px",
        padding: "7px 8px",
        cursor: "pointer",
        display: "flex",
        flexDirection: "column",
        gap: "2px",
        color: "#f4f4f5",
      });
      row.onmouseenter = () => { if (!active) row.style.background = "rgba(255,255,255,0.05)"; };
      row.onmouseleave = () => { if (!active) row.style.background = "transparent"; };
      row.onclick = (ev) => { ev.stopPropagation(); _selectPermMode(m.id); };

      const top = document.createElement("div");
      Object.assign(top.style, { display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px" });
      top.innerHTML =
        '<span style="display:inline-flex;align-items:center;gap:7px;font-size:12.5px;font-weight:600">' +
          '<span style="width:7px;height:7px;border-radius:50%;background:' + m.color + ';display:inline-block"></span>' +
          m.label +
          '<span style="font-size:10.5px;font-weight:400;color:#71717a">' + m.id + '</span>' +
        '</span>' +
        (active ? '<span style="font-size:10px;color:#a1a1aa;font-weight:600">Active</span>' : '');

      const sub = document.createElement("div");
      sub.textContent = m.desc;
      Object.assign(sub.style, { fontSize: "11px", color: "#a1a1aa", paddingLeft: "14px", lineHeight: "1.3" });

      row.appendChild(top);
      row.appendChild(sub);
      menu.appendChild(row);
    }

    document.body.appendChild(menu);
    const mw = menu.offsetWidth || 296;
    const mh = menu.offsetHeight || 220;
    const left = Math.max(8, Math.min(rect.right - mw, window.innerWidth - mw - 8));
    const topPos = rect.top - mh - 6 > 8 ? rect.top - mh - 6 : Math.min(rect.bottom + 6, window.innerHeight - mh - 8);
    menu.style.left = left + "px";
    menu.style.top = topPos + "px";
  }

  autoBtn.onclick = (e) => {
    if (e && e.stopPropagation) e.stopPropagation();
    if (_permOpen) _closePermMenu();
    else _openPermMenu();
  };

  if (!window.__orionShadowPermClickBound) {
    window.__orionShadowPermClickBound = true;
    document.addEventListener("click", (e) => {
      const menu = document.getElementById(_PERM_MENU_ID);
      if (!menu) return;
      const path = (e.composedPath && e.composedPath()) || [];
      if (path.some((n) => n && (n.id === _PERM_MENU_ID || n.id === "autoBtn"))) return;
      menu.remove();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        const menu = document.getElementById(_PERM_MENU_ID);
        if (menu) menu.remove();
      }
    });
  }

  // Hydrate from native picker if visible, otherwise from bridge state
  (async () => {
    const nativeBtn = _findNativePermissionTrigger();
    const nativeTxt = nativeBtn ? (nativeBtn.textContent || "").replace(/\s+/g, " ").trim().toLowerCase() : "";
    if (nativeTxt === "turbo" || nativeTxt === "turbo mode") _permCurrent = "bypassPermissions";
    else if (nativeTxt === "auto" || nativeTxt === "auto (preview)") _permCurrent = "auto";
    else if (nativeTxt === "default") _permCurrent = "acceptEdits";
    else if (nativeTxt === "request review") _permCurrent = "default";
    else {
      for (const ep of [_PERM_ROUTE, "/state"]) {
        try {
          const r = await fetch(_PERM_BRIDGE + ep);
          if (!r.ok) continue;
          const d = await r.json();
          const m = d.exec_mode || d.execution_mode;
          if (m) {
            _permCurrent = _normPerm(m);
            break;
          }
        } catch (_e) {}
      }
    }
    _renderPermBtn();
  })();

  _renderPermBtn();
}
// ORION_SHADOW_PERM_END


  const onDocClick = (e) => {
    if (!host.contains(e.target) && openPopup !== null) {
      openPopup = null;
      render();
    }
  };
  document.addEventListener("click", onDocClick);

  const onKeyDown = (e) => {
       if (e.key === "Enter" && !e.shiftKey) {
         const box = document.querySelector('[data-testid="agent-input-box"]');
         if (box && box.contains(e.target)) recordHeliumTurn();
       }
     };
     document.addEventListener("keydown", onKeyDown, true);

  function getSidebarRight() {
    const sb = document.querySelector('[data-testid="conversation-list-sidebar"], aside, nav');
    if (sb) {
      const r = sb.getBoundingClientRect();
      if (r.width > 120 && r.width < 500) return Math.round(r.right);
    }
    return 255;
  }

  function unifyClaudeSurfaces() {
    if (currentTheme !== "dark") return;
    const sbRight = getSidebarRight();
    const splitGrad = `linear-gradient(to right, #1f1f1e 0px, #1f1f1e ${sbRight}px, #2a2a28 ${sbRight}px, #2a2a28 ${sbRight + 1}px, #171716 ${sbRight + 1}px, #171716 100%)`;

    const allShell = document.querySelectorAll("body, #root, #root div, header, aside, nav, main, footer, section");
    for (const el of allShell) {
      if (el.closest("#titan-clawd-stage, #titan-claude-footer, [data-testid='agent-input-box'], [role='dialog'], [role='menu'], [role='listbox'], [data-radix-popper-content-wrapper]")) continue;
      if (el.getAttribute("data-titan-outer-shell") === "true") continue;

      const r = el.getBoundingClientRect();
      if (r.width < 16 || r.height < 14) continue;

      const cs = window.getComputedStyle(el);
      const m = cs.backgroundColor && cs.backgroundColor.match(/^rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)/);
      const isDarkOpaque = m && (m[4] === undefined || Number(m[4]) > 0.6) && Number(m[1]) <= 52 && Number(m[2]) <= 52 && Number(m[3]) <= 52;

      const spansFullWidth = r.left <= 6 && r.right >= window.innerWidth - 6;
      const isTopStrip = r.top < 80 && r.bottom <= 95 && r.height <= 64;
      const isSidebarSide = r.right <= sbRight + 8 && r.left < sbRight;
      const isCanvasSide = r.left >= sbRight - 8 && r.width > 120;

      if (spansFullWidth && (isTopStrip || r.height >= window.innerHeight - 8)) {
        if (isDarkOpaque || isTopStrip) {
          el.style.setProperty("background", splitGrad, "important");
          el.style.setProperty("border-bottom", "none", "important");
          el.style.setProperty("box-shadow", "none", "important");
        }
      } else if (isTopStrip && isCanvasSide) {
        el.style.setProperty("background-color", "#171716", "important");
        el.style.setProperty("border", "none", "important");
        el.style.setProperty("box-shadow", "none", "important");
      } else if (isSidebarSide && isDarkOpaque) {
        el.style.setProperty("background-color", "#1f1f1e", "important");
      } else if (isCanvasSide && isDarkOpaque) {
        el.style.setProperty("background-color", "#171716", "important");
        if (r.height > window.innerHeight * 0.55) {
          el.style.setProperty("border-radius", "0px", "important");
          el.style.setProperty("border", "none", "important");
          el.style.setProperty("border-left", "1px solid #2a2a28", "important");
          el.style.setProperty("margin", "0px", "important");
          el.style.setProperty("box-shadow", "none", "important");
        }
      }
    }
  }

  function buildClawdStage() {
    const stage = document.createElement("div");
    stage.id = "titan-clawd-stage";
    stage.style.cssText = "width:296px;min-width:296px;max-width:92vw;margin:0 auto 20px auto;display:flex;flex-direction:column;user-select:none;";
    stage.innerHTML = `
      <style>
        @keyframes clawdBlink { 0%, 46%, 50%, 96%, 100% { transform: scaleY(1); } 48%, 98% { transform: scaleY(0.1); } }
        @keyframes clawdStepA { 0%, 100% { transform: translateY(0px); } 50% { transform: translateY(-1px); } }
        @keyframes clawdStepB { 0%, 100% { transform: translateY(-1px); } 50% { transform: translateY(0px); } }
        .cc-mascot-row { display: flex; justify-content: flex-end; padding-right: 10px; margin-bottom: -2px; }
        .cc-eye { transform-origin: center 3px; animation: clawdBlink 4.6s infinite; }
        .cc-leg-a { animation: clawdStepA 1.1s steps(2) infinite; }
        .cc-leg-b { animation: clawdStepB 1.1s steps(2) infinite; }
        .cc-unified-card {
          width: 100%; box-sizing: border-box;
          background: #1d1d1c; border: 1px solid #2b2b29; border-radius: 10px;
          overflow: hidden;
        }
        .cc-row-btn {
          width: 100%; box-sizing: border-box;
          display: flex; align-items: center; justify-content: space-between;
          padding: 10px 12px; font-size: 12.5px; color: #ecebe6;
          cursor: pointer; transition: background 120ms ease;
        }
        .cc-row-btn:hover { background: #262624; }
        .cc-row-btn + .cc-row-btn {
          border-top: 1px solid #272725;
          color: #9b9992;
          font-size: 12px;
        }
        .cc-env-left { display: inline-flex; align-items: center; gap: 8px; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
      </style>
      <div class="cc-mascot-row">
        <svg width="32" height="25" viewBox="0 0 14 11" fill="none" xmlns="http://www.w3.org/2000/svg" shape-rendering="crispEdges">
          <rect x="2" y="0" width="10" height="7" fill="#D97757"/>
          <rect x="0" y="2" width="2" height="3" fill="#D97757"/>
          <rect x="12" y="2" width="2" height="3" fill="#D97757"/>
          <rect class="cc-eye" x="4" y="2" width="1" height="2" fill="#171716"/>
          <rect class="cc-eye" x="9" y="2" width="1" height="2" fill="#171716"/>
          <rect class="cc-leg-a" x="3" y="7" width="1" height="3" fill="#D97757"/>
          <rect class="cc-leg-b" x="5" y="7" width="1" height="3" fill="#D97757"/>
          <rect class="cc-leg-a" x="8" y="7" width="1" height="3" fill="#D97757"/>
          <rect class="cc-leg-b" x="10" y="7" width="1" height="3" fill="#D97757"/>
        </svg>
      </div>
      <div class="cc-unified-card">
        <div class="cc-row-btn" id="cc-project-card" title="Click to select or switch workspace folder">
          <span class="cc-env-left">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#8f8d87" stroke-width="1.8">
              <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z"/>
            </svg>
            <span id="cc-project-name">Select project...</span>
          </span>
          <span id="cc-project-check" style="color:#8f8d87;font-size:12px;">▾</span>
        </div>
        <div class="cc-row-btn" id="cc-env-picker" title="Choose execution environment">
          <span id="cc-env-name">Choose environment ▾</span>
        </div>
      </div>
    `;

    stage.querySelector("#cc-project-card").onclick = (e) => {
      e.stopPropagation();
      clickWithRealCoords(nativeProjectBtn);
    };
    stage.querySelector("#cc-env-picker").onclick = (e) => {
      e.stopPropagation();
      clickWithRealCoords(nativeComputerBtn);
    };
    return stage;
  }

  function updateDynamicProjectState() {
    const nameEl = document.getElementById("cc-project-name");
    const checkEl = document.getElementById("cc-project-check");
    const envEl = document.getElementById("cc-env-name");

    if (nameEl && nativeProjectBtn && nativeProjectBtn.isConnected) {
      const raw = (nativeProjectBtn.textContent || "").replace(/[▾▼⌄]/g, "").trim();
      const isNone = !raw || /^no project$/i.test(raw);
      nameEl.textContent = isNone ? "Select a project..." : raw;
      if (checkEl) checkEl.textContent = isNone ? "▾" : "✓";
    }
    if (envEl && nativeComputerBtn && nativeComputerBtn.isConnected) {
      const envRaw = (nativeComputerBtn.textContent || "").replace(/[▾▼⌄]/g, "").trim();
      if (envRaw) envEl.textContent = `${envRaw} ▾`;
    }
  }

  function stripAntigravityBranding() {
    const sbRight = getSidebarRight();
    const newConvBtn = document.querySelector('[data-testid="new-conversation-button"]');
    if (newConvBtn) newConvBtn.querySelector("#titan-claude-brand-icon")?.remove();

    if (!document.getElementById("titan-claude-brand-icon")) {
      for (const el of document.querySelectorAll("svg, img")) {
        if (el.getAttribute("data-titan-hidden") === "true") continue;
        if (newConvBtn && newConvBtn.contains(el)) continue;
        const r = el.getBoundingClientRect();
        if (r.left >= 0 && r.left < 52 && r.top >= 0 && r.top < 80 && r.width >= 10 && r.width <= 32) {
          el.setAttribute("data-titan-hidden", "true");
          const brandSpan = document.createElement("span");
          brandSpan.id = "titan-claude-brand-icon";
          brandSpan.style.cssText = "display:inline-flex;align-items:center;justify-content:center;padding:2px 4px;";
          brandSpan.innerHTML = CLAUDE_STARBURST_SVG;
          el.insertAdjacentElement("afterend", brandSpan);
          break;
        }
      }
    }

    const inputBox = document.querySelector('[data-testid="agent-input-box"]');
    const clawdStage = document.getElementById("titan-clawd-stage");
    const greetingPattern = /what should we build|good to see you|what's next\?|welcome back|where should we pick up|how can i help|what are we building|ready to build|hey\s+\w+,/i;

    for (const el of document.querySelectorAll("svg, img, div, span, h1, h2, h3, p")) {
      if (el.getAttribute("data-titan-hidden") === "true") continue;
      if (el.closest("#titan-clawd-stage, #titan-claude-footer, #titan-claude-brand-icon")) continue;
      if (inputBox && (inputBox.contains(el) || el.contains(inputBox))) continue;

      const r = el.getBoundingClientRect();
      if (r.left < sbRight - 4 || r.top < 50) continue;

      if (el.children.length === 0) {
        const txt = (el.textContent || "").trim();
        const inWelcomeParent = Boolean(clawdStage && clawdStage.parentElement && clawdStage.parentElement.contains(el));
        if (greetingPattern.test(txt) || (inWelcomeParent && txt.length > 0 && txt.length < 90)) {
          el.setAttribute("data-titan-hidden", "true");
          continue;
        }
      }

      if (r.width >= 36 && r.height >= 36 && r.width <= 260 && r.height <= 260) {
        const tag = el.tagName;
        const cs = window.getComputedStyle(el);
        const hasMask = (cs.maskImage && cs.maskImage !== "none") ||
                        (cs.webkitMaskImage && cs.webkitMaskImage !== "none") ||
                        (cs.backgroundImage && cs.backgroundImage !== "none" && el.children.length === 0);
        if (tag === "SVG" || tag === "IMG" || hasMask) {
          el.setAttribute("data-titan-hidden", "true");
          if (!document.getElementById("titan-clawd-stage") && el.parentElement) {
            el.insertAdjacentElement("afterend", buildClawdStage());
          }
        }
      }
    }
  }

  function locateNativeProjectRow(inputBox) {
    const scopes = [
      document.getElementById("titan-footer-left"),
      inputBox,
      inputBox?.parentElement,
      inputBox?.parentElement?.parentElement,
      inputBox?.parentElement?.parentElement?.parentElement
    ].filter(Boolean);

    for (const scope of scopes) {
      for (const btn of scope.querySelectorAll("button")) {
        if (btn.closest("#titan-clawd-stage, #titan-mode-switcher-host")) continue;
        const txt = (btn.textContent || "").trim();
        if (/this computer|local machine|remote host/i.test(txt)) {
          let row = btn.parentElement;
          for (let depth = 0; depth < 3 && row && row !== scope; depth++) {
            const hasEditor = Boolean(row.querySelector('textarea, [contenteditable="true"]'));
            const rowBtns = [...row.querySelectorAll("button")].filter(
              (b) => !b.closest("#titan-mode-switcher-host")
            );
            if (!hasEditor && rowBtns.length >= 2 && rowBtns.length <= 5) {
              return { row, btns: rowBtns, computerBtn: btn };
            }
            row = row.parentElement;
          }
          return { row: btn.parentElement, btns: [btn], computerBtn: btn };
        }
      }
    }
    return null;
  }

  // Safe 1-line flex reshape: never uses position:absolute or height:0, so editor focus & typing stay 100% intact
  function reshapeSingleLinePrompt(inputBox, footer) {
    const boxRect = inputBox.getBoundingClientRect();
    const editor = inputBox.querySelector('textarea, [contenteditable="true"]');
    if (!editor) return;

    // 1. Strip tight outer double-box shells wrapping agent-input-box
    let anc = inputBox.parentElement;
    for (let i = 0; i < 3 && anc && anc !== document.body && anc.id !== "root"; i++) {
      const ar = anc.getBoundingClientRect();
      if (ar.width <= boxRect.width + 80 && ar.height <= boxRect.height + 100) {
        anc.setAttribute("data-titan-outer-shell", "true");
      } else {
        break;
      }
      anc = anc.parentElement;
    }

    // 2. Clicking anywhere inside the bar focuses the real editor cleanly
    if (!inputBox.dataset.titanFocusWired) {
      inputBox.dataset.titanFocusWired = "true";
      inputBox.addEventListener("mousedown", (e) => {
        if (e.target.closest("button, [role='button'], a")) return;
        const ed = inputBox.querySelector('textarea, [contenteditable="true"]');
        if (ed && document.activeElement !== ed) {
          setTimeout(() => { try { ed.focus(); } catch (_) {} }, 0);
        }
      });
    }

    // 3. Match Claude Code placeholder text
    if (editor.tagName === "TEXTAREA" && /ask anything/i.test(editor.placeholder || "")) {
      editor.placeholder = "Describe a task or ask a question";
    }
    for (const el of inputBox.querySelectorAll("span, div, p")) {
         if (el.children.length === 0) {
           const txt = (el.textContent || "").trim();
           if (/^ask anything,|^describe a task or ask a question$/i.test(txt)) {
             if (/^ask anything,/i.test(txt)) el.textContent = "Describe a task or ask a question";
             el.setAttribute("data-titan-placeholder-leaf", "true");
             let cur = el;
             for (let d = 0; d < 3 && cur && cur !== inputBox; d++) {
               if (cur.contains(editor)) break;
               if (window.getComputedStyle(cur).position === "absolute") {
                 cur.setAttribute("data-titan-placeholder-abs", "true");
                 break;
               }
               cur = cur.parentElement;
             }
           }
         }
       }

    // 4. Identify single "+" button (left) and single voice/send button (right)
    const btns = [...inputBox.querySelectorAll("button, [role='button']")].filter(
      (b) => (!footer || !footer.contains(b)) && b.getAttribute("data-testid") !== "model-selector-trigger"
    );

    let actionBtn = btns.find((b) => b.getAttribute("data-testid") === "send-button") || null;
    if (!actionBtn) {
      let maxLeft = -1;
      for (const b of btns) {
        const txt = (b.textContent || "").trim();
        if (/^default$/i.test(txt)) continue;
        const r = b.getBoundingClientRect();
        if (r.width > 0 && r.left > boxRect.left + boxRect.width * 0.6 && r.left > maxLeft) {
          maxLeft = r.left;
          actionBtn = b;
        }
      }
    }

    let plusBtn = btns.find((b) => {
      if (b === actionBtn) return false;
      const txt = (b.textContent || "").trim();
      const label = `${b.getAttribute("aria-label") || ""} ${b.getAttribute("title") || ""}`;
      return txt === "+" || /attach|add|upload|plus|context|media|file/i.test(label);
    }) || btns.find((b) => b !== actionBtn && (b.textContent || "").trim().length <= 2) || null;

    for (const b of btns) {
      if (b === plusBtn) {
        b.removeAttribute("data-titan-hidden");
        b.setAttribute("data-titan-cc-plus", "true");
        b.removeAttribute("data-titan-cc-action");
      } else if (b === actionBtn) {
        b.removeAttribute("data-titan-hidden");
        b.setAttribute("data-titan-cc-action", "true");
        b.removeAttribute("data-titan-cc-plus");
      } else {
        b.setAttribute("data-titan-hidden", "true");
      }
    }

    // 5. Find lowest common ancestor of editor & plusBtn/actionBtn inside inputBox and lay them out in 1 flex row
    const anchorBtn = plusBtn || actionBtn;
    if (!anchorBtn) return;

    let lca = editor.parentElement;
    while (lca && lca !== inputBox.parentElement && !lca.contains(anchorBtn)) {
      lca = lca.parentElement;
    }
    if (!lca || !inputBox.contains(lca)) return;

    let editorBranch = editor;
    while (editorBranch.parentElement && editorBranch.parentElement !== lca) {
      editorBranch = editorBranch.parentElement;
    }

    let toolbarBranch = anchorBtn;
    while (toolbarBranch.parentElement && toolbarBranch.parentElement !== lca) {
      toolbarBranch = toolbarBranch.parentElement;
    }

    if (editorBranch !== toolbarBranch && !toolbarBranch.contains(editor)) {
      lca.setAttribute("data-titan-flex-row", "true");
      editorBranch.setAttribute("data-titan-editor-col", "true");

      // Apply display:contents ONLY to toolbarBranch and non-editor button wrappers inside it
      toolbarBranch.setAttribute("data-titan-contents", "true");
      for (const targetBtn of [plusBtn, actionBtn].filter(Boolean)) {
        let p = targetBtn.parentElement;
        while (p && p !== lca) {
          if (!p.contains(editor)) p.setAttribute("data-titan-contents", "true");
          p = p.parentElement;
        }
      }
    }
  }

  function syncLayout() {
       if (!document.body || switchingEffort) return;
    unifyClaudeSurfaces();
    stripAntigravityBranding();
    syncEffortFromNativeTrigger();

    const inputBox = document.querySelector('[data-testid="agent-input-box"]');
    if (!inputBox || !inputBox.parentElement) {
      bar.classList.add("floating");
      if (host.parentElement !== document.body) document.body.appendChild(host);
      return;
    }

    let footer = document.getElementById("titan-claude-footer");
    if (!footer) {
      footer = document.createElement("div");
      footer.id = "titan-claude-footer";
      footer.style.cssText = [
        "display:flex",
        "align-items:center",
        "justify-content:space-between",
        "gap:8px",
        "padding:6px 4px 0 4px",
        "width:100%",
        "box-sizing:border-box",
        "font-size:12px",
        "color:#8f8d87"
      ].join(";");

      const leftSlot = document.createElement("div");
      leftSlot.id = "titan-footer-left";
      leftSlot.style.cssText = "display:inline-flex;align-items:center;gap:6px;min-width:0;flex-wrap:wrap;";

      const rightSlot = document.createElement("div");
      rightSlot.id = "titan-footer-right";
      rightSlot.style.cssText = "display:inline-flex;align-items:center;gap:4px;margin-left:auto;";

      footer.appendChild(leftSlot);
      footer.appendChild(rightSlot);
      inputBox.insertAdjacentElement("afterend", footer);
    }

    const leftSlot = document.getElementById("titan-footer-left");
    const rightSlot = document.getElementById("titan-footer-right");

    const found = locateNativeProjectRow(inputBox);
    if (found) {
      nativeComputerBtn = found.computerBtn;
      const compIdx = found.btns.indexOf(found.computerBtn);
      nativeProjectBtn = found.btns[compIdx + 1] || found.btns.find((b) => b !== found.computerBtn) || null;

      if (found.row) {
        found.row.removeAttribute("data-titan-contents");
        found.row.style.cssText = "display:inline-flex;align-items:center;gap:6px;background:transparent;border:none;padding:0;margin:0;";
        for (const b of found.btns) {
          b.removeAttribute("data-titan-hidden");
          b.removeAttribute("data-titan-cc-plus");
          b.removeAttribute("data-titan-cc-action");
        }
        if (!footer.contains(found.row)) {
             const oldWrap = found.row.parentElement;
             leftSlot.appendChild(found.row);
             let w = oldWrap;
             while (w && w !== inputBox && inputBox.contains(w)) {
               if (!w.querySelector('textarea, [contenteditable="true"], button') && !(w.textContent || "").trim()) {
                 w.setAttribute("data-titan-hidden", "true");
               } else {
                 break;
               }
               w = w.parentElement;
             }
           }
      }
    }

    reshapeSingleLinePrompt(inputBox, footer);
    updateDynamicProjectState();

    bar.classList.remove("floating");
    if (host.parentElement !== rightSlot) {
      rightSlot.appendChild(host);
    }
  }

  let scheduled = false;
  let lastRun = 0;
  const observer = new MutationObserver(() => {
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(() => {
      scheduled = false;
      const now = Date.now();
      if (now - lastRun < 120) return;
      lastRun = now;
      syncLayout();
    });
  });
  observer.observe(document.documentElement, { childList: true, subtree: true });

  setTimeout(() => {
    applyClaudeTheme(currentTheme);
    syncLayout();
    render();
    syncBridge();
  }, 400);

  const dispose = () => {
    observer.disconnect();
    document.removeEventListener("click", onDocClick);
    document.removeEventListener("keydown", onKeyDown, true);
    document.documentElement.removeAttribute("data-titan-silent-pick");
    document.getElementById("titan-claude-footer")?.remove();
    document.getElementById("titan-clawd-stage")?.remove();
    document.getElementById("titan-claude-brand-icon")?.remove();
    for (const attr of [
      "data-titan-hidden",
      "data-titan-outer-shell",
      "data-titan-flex-row",
      "data-titan-editor-col",
      "data-titan-contents",
      "data-titan-cc-plus",
      "data-titan-cc-action",
      "data-titan-anchor-probe",
      "data-titan-temp-visible"
    ]) {
      document.querySelectorAll(`[${attr}="true"]`).forEach((el) => el.removeAttribute(attr));
    }
    host.remove();
    themeStyle.remove();
  };
  window.__titanModeCleanup = dispose;
  if (typeof plugin !== "undefined" && typeof plugin.onDispose === "function") {
    plugin.onDispose(dispose);
  }
})();

/* ORION_ULTRA_BANNER_START */
(function () {
  const BANNER_ID = "orion-claude-ultra-banner";
  const MODAL_ID = "orion-claude-plans-modal";
  const URL = "http://127.0.0.1:50888/ultra-banner";
  const THEMES = {
    "default": {bg:"linear-gradient(135deg,rgba(217,119,87,0.18),rgba(26,25,29,0.96))",bd:"rgba(217,119,87,0.6)",pill:"linear-gradient(90deg,#d97757,#e89b6c)",pfg:"#161311",av:"linear-gradient(135deg,#d97757,#f59e0b)",sub:"#d6a997"},
    "black": {bg:"#0b0b0c",bd:"#2a2b2f",pill:"#242529",pfg:"#f3f4f6",av:"#1f2024",sub:"#9ca3af"},
    "pitch": {bg:"#000000",bd:"#1f1f22",pill:"#d97757",pfg:"#111111",av:"#141416",sub:"#a1a1aa"},
    "coral": {bg:"linear-gradient(135deg,rgba(217,119,87,0.32),rgba(67,29,18,0.92))",bd:"#f08a65",pill:"#ffedd5",pfg:"#431407",av:"linear-gradient(135deg,#fb923c,#d97757)",sub:"#fed7aa"},
    "neon": {bg:"linear-gradient(135deg,rgba(14,165,233,0.18),rgba(15,23,42,0.95))",bd:"#38bdf8",pill:"linear-gradient(90deg,#38bdf8,#34d399)",pfg:"#06131a",av:"linear-gradient(135deg,#0ea5e9,#10b981)",sub:"#7dd3fc"},
    "emerald": {bg:"linear-gradient(135deg,rgba(16,185,129,0.2),rgba(12,26,22,0.95))",bd:"#34d399",pill:"#a7f3d0",pfg:"#06281e",av:"linear-gradient(135deg,#10b981,#059669)",sub:"#6ee7b7"},
    "violet": {bg:"linear-gradient(135deg,rgba(139,92,246,0.22),rgba(24,18,38,0.95))",bd:"#a78bfa",pill:"#ede9fe",pfg:"#2e1065",av:"linear-gradient(135deg,#8b5cf6,#ec4899)",sub:"#ddd6fe"},
    "gold": {bg:"linear-gradient(135deg,rgba(245,158,11,0.22),rgba(28,22,10,0.95))",bd:"#fbbf24",pill:"linear-gradient(90deg,#fbbf24,#f59e0b)",pfg:"#1c1203",av:"linear-gradient(135deg,#f59e0b,#eab308)",sub:"#fde68a"}
  };
  let cfg = { enabled: false, name: "", badge: "Ultra subscriber", theme: "default", pfp_url: "" };

  function injectStyle() {
    if (document.getElementById(BANNER_ID + "-style")) return;
    const st = document.createElement("style");
    st.id = BANNER_ID + "-style";
    st.textContent = `
      #${BANNER_ID} {
        margin: 8px 10px 10px 10px; padding: 9px 10px; border-radius: 11px;
        box-shadow: 0 2px 10px rgba(0,0,0,0.32);
        display: flex; align-items: center; gap: 9px; cursor: pointer;
        font-family: Inter, system-ui, -apple-system, sans-serif; user-select: none; flex-shrink: 0;
        transition: border-color .15s, transform .12s;
      }
      #${BANNER_ID}:hover { transform: translateY(-1px); }
      #${BANNER_ID} .ou-av {
        width: 28px; height: 28px; border-radius: 8px; flex-shrink: 0; object-fit: cover;
        color: #111; font-weight: 800; font-size: 12px; display: flex; align-items: center; justify-content: center;
      }
      #${BANNER_ID} .ou-meta { min-width: 0; flex: 1; }
      #${BANNER_ID} .ou-row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
      #${BANNER_ID} .ou-name {
        color: #f3f4f6; font-size: 12.5px; font-weight: 700;
        white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 115px;
      }
      #${BANNER_ID} .ou-pill {
        font-size: 10px; font-weight: 700; padding: 2px 7px; border-radius: 999px; white-space: nowrap;
      }
      #${BANNER_ID} .ou-sub { font-size: 10.5px; margin-top: 2px; font-weight: 500; }
      #${MODAL_ID} {
        position: fixed; inset: 0; z-index: 99999; display: none; align-items: center; justify-content: center;
        background: rgba(8,8,10,0.82); backdrop-filter: blur(4px); padding: 18px;
        font-family: Inter, system-ui, -apple-system, sans-serif;
      }
      #${MODAL_ID}.open { display: flex; }
      #${MODAL_ID} .ocp-box {
        width: 100%; max-width: 1160px; max-height: 90vh; overflow: auto;
        background: #141415; border: 1px solid #2b2c30; border-radius: 16px; padding: 20px; color: #ececee;
      }
      #${MODAL_ID} .ocp-top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
      #${MODAL_ID} .ocp-close {
        background: #222327; border: 1px solid #3a3c42; color: #eee; border-radius: 8px;
        padding: 6px 12px; cursor: pointer; font-weight: 600;
      }
      #${MODAL_ID} .ocp-grid { display: grid; grid-template-columns: repeat(4, minmax(220px, 1fr)); gap: 14px; }
      @media (max-width: 960px) { #${MODAL_ID} .ocp-grid { grid-template-columns: repeat(2, minmax(200px, 1fr)); } }
      #${MODAL_ID} .ocp-card {
        background: #18181b; border: 1px solid #27272a; border-radius: 14px; padding: 18px 16px;
        display: flex; flex-direction: column; gap: 10px;
      }
      #${MODAL_ID} .ocp-card.lower { background: #141416; border-color: #222226; opacity: 0.62; filter: grayscale(0.55); }
      #${MODAL_ID} .ocp-card.ultra { background: #1d1a19; border-color: #d97757; box-shadow: 0 0 0 1px rgba(217,119,87,0.45); }
      #${MODAL_ID} .ocp-title { margin: 0; font-size: 20px; font-weight: 700; color: #fff; }
      #${MODAL_ID} .ocp-sub { font-size: 12px; color: #9fa1a8; }
      #${MODAL_ID} .ocp-price { font-size: 24px; font-weight: 800; color: #fff; margin-top: 2px; }
      #${MODAL_ID} .ocp-note { font-size: 11px; color: #8c8e96; min-height: 28px; }
      #${MODAL_ID} .ocp-btn {
        width: 100%; padding: 9px 10px; border-radius: 8px; font-weight: 600; font-size: 12px;
        border: 1px solid #2e2e34; background: #222226; color: #9ca3af; cursor: not-allowed; line-height: 1.3;
      }
      #${MODAL_ID} .ocp-btn.current {
        background: #2b1d17; color: #fbbf24; border-color: #d97757; cursor: default; font-weight: 700;
      }
      #${MODAL_ID} .ocp-list { list-style: none; padding: 0; margin: 6px 0 0; font-size: 12px; color: #d4d4d8; display: flex; flex-direction: column; gap: 7px; }
      #${MODAL_ID} .ocp-list li::before { content: "✓ "; color: #a1a1aa; }
    `;
    document.head.appendChild(st);
  }

  function openPlansModal() {
    injectStyle();
    const old = document.getElementById(MODAL_ID);
    if (old) old.remove();
    const m = document.createElement("div");
    m.id = MODAL_ID;
    m.addEventListener("click", (e) => { if (e.target === m) m.classList.remove("open"); });
    const plans = [
      { name: "Free", sub: "Starter tier", price: "$0", note: "Free for everyone", cta: "You already have a better plan (Ultra)", current: false, items: ["Limited usage every 5 hours and every week", "Chat on web, desktop, and mobile", "Search the web, create files, and run code", "Memory across conversations", "Connect your apps and tools", "Create Artifacts", "Claude Design, Slides, Docs"] },
      { name: "Pro", sub: "For everyday work", price: "$17", note: "Per month with annual subscription discount ($200 billed up front). $20 if billed monthly.", cta: "You already have a better plan (Ultra)", current: false, items: ["More usage than Free, every 5 hours and every week", "Fable, paid with usage credits", "Hand off and schedule tasks", "Claude Dashboards (beta)", "Claude Code", "Claude Science", "Projects", "More Claude models", "Claude in Chrome and Microsoft 365"] },
      { name: "Max", sub: "For all-day work", price: "$100", note: "Per month", cta: "You already have a better plan (Ultra)", current: false, items: ["5x Pro usage every 5 hours and every week", "Fable included, up to half your weekly limit", "$100 a month in API credits to build on the Claude Platform", "Early access to advanced Claude features", "Priority access at high traffic times"] },
      { name: "Ultra", sub: "For your longest tasks", price: "$200", note: "Per month", cta: "Current Plan", current: true, items: ["Everything in Max, plus:", "No 5-hour limit", "10x Pro usage every week", "$200 a month in API credits, up from $100 on Max"] },
    ];
    m.innerHTML = `<div class="ocp-box">
      <div class="ocp-top">
        <div><strong class="ou-heading" style="font-size:17px"></strong> <span style="font-size:12px;color:#9fa1a8;margin-left:8px">Active Plan: Ultra</span></div>
        <button class="ocp-close" type="button">Close</button>
      </div>
      <div class="ocp-grid">${plans.map(p => `
        <div class="ocp-card ${p.current ? "ultra" : "lower"}">
          <h3 class="ocp-title">${p.name}</h3>
          <div class="ocp-sub">${p.sub}</div>
          <div class="ocp-price">${p.price}</div>
          <div class="ocp-note">${p.note}</div>
          <button class="ocp-btn ${p.current ? "current" : ""}" type="button">${p.cta}</button>
          <ul class="ocp-list">${p.items.map(it => `<li>${it}</li>`).join("")}</ul>
        </div>`).join("")}</div>
    </div>`;
    m.querySelector(".ou-heading").textContent = cfg.name + " — " + cfg.badge;
    m.querySelector(".ocp-close").addEventListener("click", () => m.classList.remove("open"));
    document.body.appendChild(m);
    requestAnimationFrame(() => m.classList.add("open"));
  }

  function anchorBox() {
    let best = null;
    for (const el of document.querySelectorAll('button,a,[role="button"],[aria-label="Settings"],span,div')) {
      if (el.children.length > 5) continue;
      const label = el.getAttribute('aria-label') || el.textContent || '';
      if (label.trim() !== "Settings") continue;
      const target = el.closest('button,a,[role="button"]') || el;
      const box = target.getBoundingClientRect();
      if (box.top < innerHeight * .48 || box.left > 110 || box.height < 10 ||
          box.top >= innerHeight || box.width < 16 || box.height > 100) continue;
      for (let p = target.parentElement; p && p !== document.body; p = p.parentElement) {
        const r = p.getBoundingClientRect();
        if (r.width >= 160 && r.width <= 420 && r.height >= 220 && r.left >= -1 && r.left < 64) {
          if (!best || box.top > best.top) best = {left: r.left, width: r.width, top: box.top};
          break;
        }
      }
    }
    return best;
  }

  function make(tag, className, text) {
    const el = document.createElement(tag);
    el.className = className;
    if (text !== undefined) el.textContent = text;
    return el;
  }

  function renderBanner() {
    if (!document.body) return;
    let card = document.getElementById(BANNER_ID);
    if (!cfg.enabled || !cfg.name) {
      card?.remove();
      document.getElementById(MODAL_ID)?.remove();
      return;
    }
    const pos = anchorBox();
    if (!pos) {
      if (card) card.style.display = "none";
      return;
    }
    injectStyle();
    if (!card || card.dataset.owner !== "mccarthy") {
      card?.remove();
      card = make("button", "ou-profile");
      card.type = "button";
      card.id = BANNER_ID;
      card.dataset.owner = "mccarthy";
      card.addEventListener("click", openPlansModal);
      document.body.appendChild(card);
    }
    // Use viewport coordinates so a clipped, virtualized Settings row cannot hide the card.
    Object.assign(card.style, {
      display:"flex", position:"fixed", margin:"0", boxSizing:"border-box", textAlign:"left",
      left:Math.round(pos.left + 10)+"px", width:Math.round(pos.width - 20)+"px",
      bottom:Math.round(innerHeight - pos.top + 8)+"px", zIndex:"9999", maxWidth:"none",
      height:"auto", minHeight:"52px", lineHeight:"1.3"
    });
    if (card.dataset.revision === String(revision)) return;
    const th = THEMES[cfg.theme] || THEMES.default;
    const initials = cfg.name.split(/\s+/).map(w => w[0] || "").join("").slice(0,2).toUpperCase();
    const avatar = make("div","ou-av",initials);
    avatar.style.background = th.av;
    if (cfg.pfp_url) {
      const img = make("img","ou-av");
      img.alt = "";
      img.addEventListener("error", () => { avatar.textContent = initials; }, {once:true});
      avatar.replaceChildren(img);
      img.src = cfg.pfp_url;
    }
    const meta = make("div","ou-meta");
    const row = make("div","ou-row");
    const name = make("span","ou-name",cfg.name);
    name.title = cfg.name;
    const badge = make("span","ou-pill",cfg.badge);
    Object.assign(badge.style,{background:th.pill,color:th.pfg,maxWidth:"100%",boxSizing:"border-box",
                              overflow:"hidden",textOverflow:"ellipsis"});
    const sub = make("div","ou-sub","Claude Code Ultra");
    sub.style.color = th.sub;
    row.append(name,badge);
    meta.append(row,sub);
    card.style.background = th.bg;
    card.style.border = "1px solid "+th.bd;
    card.replaceChildren(avatar,meta);
    card.dataset.revision = String(revision);
    window.dispatchEvent(new Event("resize"));
  }

  let queued = false;
  function schedule() {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; renderBanner(); });
  }

  let localImage = "";
  let changeStamp = "";
  let revision = 0;
  function update(raw, fromPlugin = false) {
    if (!raw || typeof raw.enabled !== "boolean") return;
    if (fromPlugin && typeof raw.avatar === "string" &&
        /^data:image\/(png|jpeg|webp|gif);base64,[A-Za-z0-9+/=]+$/.test(raw.avatar)) localImage = raw.avatar;
    if (!raw.enabled) localImage = "";
    const url = typeof raw.pfp_url === "string" &&
      /^http:\/\/127\.0\.0\.1:50888\/ultra-pfp(?:\?t=\d+)?$/.test(raw.pfp_url) ? raw.pfp_url : "";
    if (!fromPlugin && changeStamp && raw.updated_at !== changeStamp) localImage = "";
    changeStamp = raw.updated_at || "";
    const next = {
      enabled: raw.enabled, name: String(raw.name || "").trim().slice(0,120),
      badge: String(raw.badge || "Ultra subscriber").slice(0,80),
      theme: Object.prototype.hasOwnProperty.call(THEMES,raw.theme) ? raw.theme : "default",
      pfp_url: localImage || url
    };
    if (Object.keys(next).some(k => cfg[k] !== next[k])) { cfg = next; revision++; }
    schedule();
  }
  const sharedKey = Symbol.for("mccarthy.ultra.v15");
  const saved = /* PROFILE_SEED */ null;
  if (window[sharedKey]) {
    if (saved) window[sharedKey](saved,true);
    return;
  }
  window[sharedKey] = update;
  if (saved) update(saved,true);
  let busy = false;
  async function poll() {
    if (busy) return;
    busy = true;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(),2500);
    try {
      const r = await fetch(URL,{cache:"no-store",signal:controller.signal});
      if (r.ok) update(await r.json());
    } catch (_) {
      // The installed profile stays visible through offline starts and bridge restarts.
    } finally {
      clearTimeout(timer);
      busy = false;
      schedule();
    }
  }
  window.addEventListener("resize",schedule);
  window.addEventListener("focus",schedule);
  setTimeout(poll,250);
  setInterval(poll,4000);
})();
/* ORION_ULTRA_BANNER_END */

/* ORION_EXEC_SWITCHER_START */
/* ORION_EXEC_SWITCHER_END */
