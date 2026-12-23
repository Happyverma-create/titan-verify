(() => {
  "use strict";
  const PLUGIN_ID = "hyperdive-sidebar";
  const LAUNCHER_URL = "http://127.0.0.1:8769";
  const TELEMETRY_URL = "http://127.0.0.1:8765";
  const TOKEN = "__LOCAL_LAUNCHER_TOKEN__";
  const ROW_ID = "hd-bg-sidebar-card";
  const OLD_ID = "hd-bg-sidebar-item";
  const STYLE_ID = "hd-bg-sidebar-style";
  const MENU_ID = "hd-bg-sidebar-menu";

  let state = { running: false, cursorMode: "default", busy: false, statusText: "", errText: "" };
  let pollTimer = null;
  let layoutTimer = null;
  let observer = null;
  let listenersBound = false;
  let rafPending = false;

  const LOGO_SVG = `
    <svg width="26" height="26" viewBox="0 0 64 64" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true" style="display:block;flex-shrink:0;">
      <defs>
        <radialGradient id="hdBgCoreV3" cx="38%" cy="32%" r="68%">
          <stop offset="0%" stop-color="#67e8f9"/>
          <stop offset="48%" stop-color="#2563eb"/>
          <stop offset="100%" stop-color="#312e81"/>
        </radialGradient>
        <linearGradient id="hdBgCurV3" x1="22" y1="22" x2="42" y2="43" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stop-color="#1f2937"/>
          <stop offset="50%" stop-color="#0b0f19"/>
          <stop offset="100%" stop-color="#03050a"/>
        </linearGradient>
      </defs>
      <path d="M32 7c5.8 0 10.6 3.5 12.1 8.4 5.1.8 9.2 4.8 9.8 10 3.7 2.8 5.2 7.8 3.6 12.3 1 5.1-1.6 10.4-6.4 12.5-2.1 4.6-7 7.3-12.1 6.6-3.7 2.5-8.5 2.5-12.2 0-5.2.8-10.2-2-12.2-6.7-4.8-2.1-7.4-7.4-6.3-12.5-1.6-4.5-.1-9.5 3.6-12.3.6-5.2 4.7-9.2 9.8-10C21.4 10.5 26.2 7 32 7Z"
            fill="url(#hdBgCoreV3)" stroke="rgba(255,255,255,0.78)" stroke-width="2.0"/>
      <path d="M23.5 22.8 L41.5 29.2 Q43.2 29.8 41.7 31.1 L35.2 35.0 L31.2 41.8 Q30.1 43.4 29.4 41.6 L22.2 24.4 Q21.6 22.2 23.5 22.8 Z"
            fill="url(#hdBgCurV3)" stroke="rgba(255,255,255,0.46)" stroke-width="1.2" stroke-linejoin="round"/>
    </svg>
  `;

  function injectStyles() {
    let st = document.getElementById(STYLE_ID);
    if (!st) {
      st = document.createElement("style");
      st.id = STYLE_ID;
      (document.head || document.documentElement).appendChild(st);
    }
    st.textContent = `
      #${ROW_ID} {
        position: fixed;
        z-index: 99990;
        display: flex;
        align-items: center;
        gap: 10px;
        height: 48px;
        padding: 0 12px;
        border-radius: 10px;
        border: 1px solid rgba(103, 232, 249, 0.24);
        background: #1b1d20;
        color: #f4f3ef;
        box-shadow: 0 4px 14px rgba(0, 0, 0, 0.34);
        cursor: pointer;
        user-select: none;
        box-sizing: border-box;
        font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", sans-serif;
        text-align: left;
        pointer-events: auto;
        opacity: 1;
        transition: background 140ms ease, border-color 140ms ease, transform 90ms ease, box-shadow 140ms ease;
      }
      #${ROW_ID}[data-theme="light"] {
        background: #ebe8de;
        color: #18181b;
        border-color: rgba(37, 99, 235, 0.24);
        box-shadow: 0 3px 10px rgba(0, 0, 0, 0.10);
      }
      #${ROW_ID}:hover {
        background: #20262e;
        border-color: rgba(103, 232, 249, 0.52);
        box-shadow: 0 6px 18px rgba(34, 211, 238, 0.14);
      }
      #${ROW_ID}[data-theme="light"]:hover {
        background: #e2f1f8;
        border-color: rgba(14, 165, 233, 0.55);
      }
      #${ROW_ID}:active {
        transform: scale(0.985);
      }
      #${ROW_ID} .hd-meta {
        display: flex;
        flex-direction: column;
        justify-content: center;
        min-width: 0;
        flex: 1;
        gap: 1px;
        line-height: 1.18;
      }
      #${ROW_ID} .hd-title-row {
        display: flex;
        align-items: center;
        gap: 6px;
        min-width: 0;
      }
      #${ROW_ID} .hd-title {
        font-size: 13px;
        font-weight: 600;
        letter-spacing: -0.01em;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      #${ROW_ID} .hd-sub {
        font-size: 11px;
        opacity: 0.72;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      #${ROW_ID} .hd-pill {
        font-size: 10px;
        font-weight: 600;
        padding: 2px 7px;
        border-radius: 999px;
        background: rgba(148, 163, 184, 0.18);
        color: #cbd5e1;
        white-space: nowrap;
        flex-shrink: 0;
      }
      #${ROW_ID}[data-theme="light"] .hd-pill {
        background: rgba(15, 23, 42, 0.08);
        color: #334155;
      }
      #${ROW_ID}[data-state="live"] .hd-pill {
        background: rgba(34, 211, 238, 0.18);
        color: #67e8f9;
      }
      #${ROW_ID}[data-state="busy"] .hd-pill {
        background: rgba(251, 191, 36, 0.20);
        color: #fde68a;
      }
      #${ROW_ID}[data-state="error"] .hd-pill {
        background: rgba(248, 113, 113, 0.20);
        color: #fca5a5;
      }
      #${ROW_ID} .hd-dot {
        width: 7px;
        height: 7px;
        border-radius: 999px;
        background: #64748b;
        flex-shrink: 0;
        transition: background 160ms ease, box-shadow 160ms ease;
      }
      #${ROW_ID}[data-state="live"] .hd-dot {
        background: #22d3ee;
        box-shadow: 0 0 7px rgba(34, 211, 238, 0.75);
      }
      #${ROW_ID}[data-state="busy"] .hd-dot {
        background: #fbbf24;
        box-shadow: 0 0 6px rgba(251, 191, 36, 0.65);
      }
      #${ROW_ID}[data-state="error"] .hd-dot {
        background: #f87171;
      }
      #${MENU_ID} {
        position: fixed;
        z-index: 2147483645;
        min-width: 192px;
        padding: 5px;
        border-radius: 10px;
        border: 1px solid rgba(148, 163, 184, 0.24);
        background: #1c1e22;
        color: #f4f3ef;
        box-shadow: 0 14px 32px rgba(0, 0, 0, 0.50);
        font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", sans-serif;
        font-size: 12.5px;
      }
      #${MENU_ID} button {
        display: flex;
        align-items: center;
        justify-content: space-between;
        width: 100%;
        padding: 7px 10px;
        border: none;
        border-radius: 6px;
        background: transparent;
        color: inherit;
        font-size: 12.5px;
        text-align: left;
        cursor: pointer;
      }
      #${MENU_ID} button:hover {
        background: rgba(103, 232, 249, 0.16);
      }
      #${MENU_ID} button.hd-danger:hover {
        background: rgba(248, 113, 113, 0.20);
        color: #fca5a5;
      }
    `;
  }

  function isLightTheme(sidebarEl) {
    try {
      const bg = window.getComputedStyle(sidebarEl || document.body).backgroundColor || "";
      const re = new RegExp("rgba?\\((\\d+),\\s*(\\d+),\\s*(\\d+)");
      const m = bg.match(re);
      if (m) {
        const lum = 0.299 * Number(m[1]) + 0.587 * Number(m[2]) + 0.114 * Number(m[3]);
        return lum > 150;
      }
    } catch (_e) {}
    return false;
  }

  function measureSidebar() {
    let sidebar = null;
    let settingsTop = null;
    let ultraTop = null;

    const all = document.querySelectorAll("button, a, div, span");
    for (const el of all) {
      if (el.id === ROW_ID || el.id === MENU_ID || el.closest("#" + ROW_ID) || el.closest("#" + MENU_ID)) continue;
      if (el.children.length > 4) continue;
      const t = (el.textContent || "").trim();
      if (!t) continue;

      if (t === "Settings" || t === "Plugins" || t === "Automations" || t === "+ New Conversation" || t === "New Conversation") {
        const er = el.getBoundingClientRect();
        if (er.width > 0 && er.height > 0 && er.left <= 340) {
          if (t === "Settings" && er.top > window.innerHeight * 0.5) {
            settingsTop = settingsTop === null ? er.top : Math.min(settingsTop, er.top);
          }
          if (!sidebar) {
            let p = el.parentElement;
            while (p && p !== document.body) {
              const r = p.getBoundingClientRect();
              if (r.width >= 160 && r.width <= 380 && r.height >= 260 && r.left <= 60) {
                sidebar = p;
                break;
              }
              p = p.parentElement;
            }
          }
        }
      }

      if (t.includes("Claude Code Ultra") || t.includes("Ultra subscriber")) {
        let card = el;
        while (card && card !== document.body) {
          const cr = card.getBoundingClientRect();
          if (cr.width >= 130 && cr.width <= 360 && cr.height >= 34 && cr.height <= 96 && cr.top > window.innerHeight * 0.55 && cr.left <= 80) {
            ultraTop = ultraTop === null ? cr.top : Math.min(ultraTop, cr.top);
            break;
          }
          card = card.parentElement;
        }
      }
    }

    if (!sidebar) return null;
    const sr = sidebar.getBoundingClientRect();
    if (sr.width < 150 || sr.height < 220 || sr.left > 80) return null;

    const ceiling = ultraTop !== null ? ultraTop : (settingsTop !== null ? settingsTop : sr.bottom);
    const padX = 10;
    const gapAbove = 12;
    const cardH = 48;
    const topPx = Math.round(ceiling - cardH - gapAbove);
    if (topPx < sr.top + 120) return null;

    return {
      left: Math.round(sr.left + padX),
      width: Math.round(Math.max(150, sr.width - padX * 2)),
      top: topPx,
      light: isLightTheme(sidebar),
    };
  }

  function positionCard() {
    rafPending = false;
    const el = document.getElementById(ROW_ID);
    if (!el) return;
    const m = measureSidebar();
    if (!m) {
      el.style.display = "none";
      return;
    }
    el.style.display = "flex";
    el.style.left = m.left + "px";
    el.style.top = m.top + "px";
    el.style.width = m.width + "px";
    el.setAttribute("data-theme", m.light ? "light" : "dark");
  }

  function schedulePosition() {
    if (rafPending) return;
    rafPending = true;
    requestAnimationFrame(positionCard);
  }

  function closeMenu() {
    const m = document.getElementById(MENU_ID);
    if (m) m.remove();
  }

  async function api(path, method = "GET", body = null) {
    const opts = {
      method,
      headers: { "X-HyperDive-Token": TOKEN },
      cache: "no-store",
    };
    if (body !== null) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const resp = await fetch(LAUNCHER_URL + path, opts);
    let data = {};
    try { data = await resp.json(); } catch (_e) {}
    if (!resp.ok || data.ok === false) {
      const msg = data.error ? String(data.error) : ("HTTP " + resp.status);
      const err = new Error(msg);
      err.status = resp.status;
      throw err;
    }
    return data;
  }

  function updateRowUI() {
    const el = document.getElementById(ROW_ID);
    if (!el) return;
    const sub = el.querySelector(".hd-sub");
    const pill = el.querySelector(".hd-pill");
    if (state.busy) {
      el.setAttribute("data-state", "busy");
      if (sub) sub.textContent = state.statusText || "Launching…";
      if (pill) pill.textContent = "Wait";
    } else if (state.errText) {
      el.setAttribute("data-state", "error");
      if (sub) sub.textContent = state.errText;
      if (pill) pill.textContent = "Retry";
    } else if (state.running) {
      el.setAttribute("data-state", "live");
      const modeLbl = state.cursorMode === "purecursor" ? "Pure30Hz" : "Default";
      if (sub) sub.textContent = "Voice Copilot · " + modeLbl;
      if (pill) pill.textContent = "Live";
    } else {
      el.setAttribute("data-state", "idle");
      if (sub) sub.textContent = "Voice Copilot · Click to open";
      if (pill) pill.textContent = "Open";
    }
  }

  async function refreshStatus() {
    if (state.busy) return;
    try {
      const data = await api("/status");
      state.running = Boolean(data && data.running);
      state.cursorMode = (data && data.cursor_mode) || "default";
      state.errText = "";
    } catch (err) {
      state.running = false;
      if (err && err.status === 403) {
        state.errText = "Auth 403 (check token)";
      }
    }
    updateRowUI();
  }

  async function launchHyperDive(opts = {}) {
    state.busy = true;
    state.errText = "";
    state.statusText = opts.start ? "Starting Live…" : (opts.restart ? "Restarting…" : "Opening…");
    updateRowUI();
    try {
      const res = await api("/launch", "POST", opts);
      state.running = Boolean(res && res.ok);
      if (res && res.cursor_mode) state.cursorMode = res.cursor_mode;
      state.statusText = "";
    } catch (err) {
      state.errText = (err && err.message && err.message !== "Failed to fetch")
        ? err.message.slice(0, 28)
        : "Launcher offline";
      setTimeout(() => { state.errText = ""; updateRowUI(); }, 4500);
    } finally {
      state.busy = false;
      updateRowUI();
      setTimeout(refreshStatus, 750);
    }
  }

  async function stopHyperDive() {
    state.busy = true;
    state.statusText = "Stopping…";
    updateRowUI();
    try {
      await api("/stop", "POST", {});
      state.running = false;
    } catch (err) {
      state.errText = (err && err.message ? err.message : "Stop failed").slice(0, 24);
      setTimeout(() => { state.errText = ""; updateRowUI(); }, 3000);
    } finally {
      state.busy = false;
      updateRowUI();
    }
  }

  function openMenu(ev) {
    ev.preventDefault();
    ev.stopPropagation();
    closeMenu();
    const menu = document.createElement("div");
    menu.id = MENU_ID;
    const items = [
      { label: state.running ? "Focus HyperDive" : "Open HyperDive", action: () => launchHyperDive({}) },
      { label: "Start Voice Live", action: () => launchHyperDive({ start: true }) },
      { label: "Restart HyperDive", action: () => launchHyperDive({ restart: true }) },
      { label: "Telemetry Dashboard", action: () => window.open(TELEMETRY_URL, "_blank") },
    ];
    if (state.running) {
      items.push({ label: "Stop HyperDive", danger: true, action: () => stopHyperDive() });
    }
    for (const it of items) {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = it.label;
      if (it.danger) b.className = "hd-danger";
      b.addEventListener("click", (e) => {
        e.stopPropagation();
        closeMenu();
        it.action();
      });
      menu.appendChild(b);
    }
    document.body.appendChild(menu);
    const mw = menu.offsetWidth || 192;
    const mh = menu.offsetHeight || 150;
    const left = Math.min(window.innerWidth - mw - 8, Math.max(8, ev.clientX));
    const top = Math.min(window.innerHeight - mh - 8, Math.max(8, ev.clientY - mh));
    menu.style.left = left + "px";
    menu.style.top = top + "px";
  }

  function ensureCard() {
    const oldEl = document.getElementById(OLD_ID);
    if (oldEl) oldEl.remove();
    injectStyles();
    let btn = document.getElementById(ROW_ID);
    if (!btn) {
      btn = document.createElement("button");
      btn.id = ROW_ID;
      btn.type = "button";
      btn.title = "Click to open/focus HyperDive · Right-click for Voice Live / Restart / Stop";
      btn.setAttribute("data-plugin", PLUGIN_ID);
      btn.setAttribute("data-state", "idle");
      btn.innerHTML = `${LOGO_SVG}<span class="hd-meta"><span class="hd-title-row"><span class="hd-title">HyperDive</span></span><span class="hd-sub">Voice Copilot · Click to open</span></span><span class="hd-pill">Open</span><span class="hd-dot"></span>`;
      btn.addEventListener("click", (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        closeMenu();
        launchHyperDive({});
      });
      btn.addEventListener("contextmenu", openMenu);
      document.body.appendChild(btn);
    }
    positionCard();
    updateRowUI();
  }

  function init() {
    ensureCard();
    refreshStatus();
    if (!observer) {
      observer = new MutationObserver(() => {
        if (!document.getElementById(ROW_ID)) ensureCard();
        else schedulePosition();
      });
      observer.observe(document.documentElement, { childList: true, subtree: true });
    }
    if (!layoutTimer) {
      layoutTimer = setInterval(() => {
        if (!document.getElementById(ROW_ID)) ensureCard();
        else positionCard();
      }, 900);
    }
    if (!pollTimer) {
      pollTimer = setInterval(refreshStatus, 3500);
    }
    if (!listenersBound) {
      listenersBound = true;
      window.addEventListener("resize", schedulePosition);
      document.addEventListener("click", closeMenu);
      document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") closeMenu(); });
    }
  }

  function stop() {
    closeMenu();
    if (observer) { observer.disconnect(); observer = null; }
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
    if (layoutTimer) { clearInterval(layoutTimer); layoutTimer = null; }
    const el = document.getElementById(ROW_ID);
    if (el) el.remove();
    const st = document.getElementById(STYLE_ID);
    if (st) st.remove();
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { start: init, stop };
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init, { once: true });
  } else {
    init();
  }
})();
