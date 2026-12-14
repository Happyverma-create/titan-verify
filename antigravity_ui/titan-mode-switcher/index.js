(() => {
  "use strict";

  if (typeof window.__titanModeCleanup === "function") {
    try { window.__titanModeCleanup(); } catch (_) {}
  }

  const BRIDGE_URL = "http://127.0.0.1:50888/mode";
  const STORAGE_MODE_KEY = "titan_verify_active_mode_v1";
  const STORAGE_THEME_KEY = "titan_verify_claude_theme_v1";

  const MODES = [
    { id: "base",         name: "Base",         badge: "RAW",  dot: "#8c8982", trigger: "",              desc: "Raw Hydrogen/Claude — no verification gates" },
    { id: "titan",        name: "Titan",        badge: "FAST", dot: "#22c55e", trigger: "/titan",        desc: "Local TDD, polyglot checks, mutation & receipts" },
    { id: "titan-max",    name: "Titan Max",    badge: "MAX",  dot: "#60a5fa", trigger: "/titan-max",    desc: "@titan + cloud critic cascade" },
    { id: "titan-gpu",    name: "Titan GPU",    badge: "GPU",  dot: "#c084fc", trigger: "/titan-gpu",    desc: "@titan + OpenRouter & Kaggle Dual-T4" },
    { id: "intelligence", name: "Intelligence", badge: "FULL", dot: "#d97757", trigger: "/intelligence", desc: "5-provider fusion + Go/Python Red-Team + Arbiter" },
  ];

  let currentMode = localStorage.getItem(STORAGE_MODE_KEY) || "intelligence";
  if (!MODES.some((m) => m.id === currentMode)) currentMode = "intelligence";
  let currentTheme = localStorage.getItem(STORAGE_THEME_KEY) || "dark";
  let bridgeOnline = false;

  // Full 22-token Claude Dark/Light instant theme stylesheet (toggled by ◐ button)
  const themeStyle = document.createElement("style");
  themeStyle.id = "titan-claude-quick-theme";
  document.head.appendChild(themeStyle);

  function applyClaudeTheme(theme) {
    currentTheme = theme === "light" ? "light" : "dark";
    localStorage.setItem(STORAGE_THEME_KEY, currentTheme);
    const isDark = currentTheme === "dark";
    themeStyle.textContent = isDark ? `
      :root {
        --background: #1f1f1e !important;
        --foreground: #f6f6f4 !important;
        --primary: #d97757 !important;
        --primary-foreground: #ffffff !important;
        --secondary: #2b2a28 !important;
        --secondary-foreground: #e8e6df !important;
        --muted: #262626 !important;
        --muted-foreground: #a8a49c !important;
        --border: #3a3733 !important;
        --card: #262626 !important;
        --card-border: #3a3733 !important;
        --sidebar: #191918 !important;
        --sidebar-secondary: #242321 !important;
        --sidebar-muted: #9e9a92 !important;
        --placeholder: #7c7972 !important;
        --link: #e3886a !important;
        --code-foreground: #f3efe6 !important;
        --focus-ring-color: #d97757 !important;
        color-scheme: dark !important;
      }
      [data-testid="agent-input-box"] {
        background-color: #262626 !important;
        border: 1px solid #3a3733 !important;
        border-radius: 16px !important;
      }
    ` : `
      :root {
        --background: #faf9f5 !important;
        --foreground: #141413 !important;
        --primary: #c96442 !important;
        --primary-foreground: #ffffff !important;
        --secondary: #f0eee6 !important;
        --secondary-foreground: #1f1f1e !important;
        --muted: #f0eee6 !important;
        --muted-foreground: #5c5a54 !important;
        --border: #e3dfd3 !important;
        --card: #ffffff !important;
        --card-border: #e3dfd3 !important;
        --sidebar: #f3f1ea !important;
        --sidebar-secondary: #e8e5db !important;
        --sidebar-muted: #6b6860 !important;
        --placeholder: #8a867d !important;
        --link: #b55434 !important;
        --code-foreground: #1f1f1e !important;
        --focus-ring-color: #c96442 !important;
        color-scheme: light !important;
      }
      [data-testid="agent-input-box"] {
        background-color: #ffffff !important;
        border: 1px solid #dedad0 !important;
        border-radius: 16px !important;
      }
    `;
  }

  // Shadow-DOM isolated Claude pill (docks next to model-selector-trigger or floats bottom-right)
  const host = document.createElement("div");
  host.id = "titan-mode-switcher-host";
  const shadow = host.attachShadow({ mode: "open" });

  shadow.innerHTML = `
    <style>
      :host {
        font-family: ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        display: inline-flex;
        align-items: center;
        position: relative;
        z-index: 2147483600;
      }
      .bar {
        display: inline-flex; align-items: center; gap: 3px;
        background: #2b2a28; color: #f6f6f4;
        border: 1px solid #3a3733; border-radius: 999px;
        padding: 2px 5px; height: 26px; box-sizing: border-box;
      }
      .bar.floating {
        box-shadow: 0 8px 24px rgba(0,0,0,0.35);
        padding: 4px 6px; height: 32px;
      }
      .bar.light {
        background: #f0eee6; color: #141413; border-color: #d8d3c5;
      }
      button {
        appearance: none; border: none; background: transparent; color: inherit;
        cursor: pointer; font-size: 11.5px; font-weight: 500; border-radius: 999px;
        padding: 2px 7px; display: inline-flex; align-items: center; gap: 5px;
        line-height: 1.2; white-space: nowrap;
      }
      button:hover { background: rgba(217, 119, 87, 0.18); }
      .dot { width: 7px; height: 7px; border-radius: 50%; display: inline-block; flex-shrink: 0; }
      .menu {
        position: absolute; left: 0; bottom: calc(100% + 8px); width: 300px;
        background: #1f1f1e; color: #f6f6f4; border: 1px solid #3a3733;
        border-radius: 12px; padding: 6px; display: none;
        box-shadow: 0 14px 36px rgba(0,0,0,0.48);
      }
      .menu.align-right { left: auto; right: 0; }
      .menu.light { background: #faf9f5; color: #141413; border-color: #d8d3c5; }
      .menu.open { display: block; }
      .item {
        width: 100%; text-align: left; border-radius: 8px; padding: 7px 9px;
        display: flex; flex-direction: column; align-items: flex-start; gap: 2px;
      }
      .item.active { background: rgba(217, 119, 87, 0.2); }
      .row { width: 100%; display: flex; align-items: center; justify-content: space-between; }
      .title { display: inline-flex; align-items: center; gap: 7px; font-weight: 600; font-size: 12px; }
      .badge {
        font-size: 9.5px; padding: 1px 6px; border-radius: 999px;
        border: 1px solid rgba(217,119,87,0.45); color: #d97757;
      }
      .desc { font-size: 10.5px; opacity: 0.74; padding-left: 14px; white-space: normal; }
      .status { font-size: 10px; opacity: 0.65; padding: 4px 9px 2px; }
    </style>
    <div class="menu" id="menu" role="listbox" aria-label="Titan Verify Modes"></div>
    <div class="bar" id="bar">
      <button id="modeBtn" title="Select Titan Verify mode">
        <span class="dot" id="activeDot"></span>
        <span id="activeLabel">Intelligence</span>
        <span>▾</span>
      </button>
      <button id="insertBtn" title="Insert slash command into prompt">/</button>
      <button id="themeBtn" title="Toggle Claude Dark / Light theme">◐</button>
    </div>
  `;

  const bar = shadow.getElementById("bar");
  const menu = shadow.getElementById("menu");
  const modeBtn = shadow.getElementById("modeBtn");
  const insertBtn = shadow.getElementById("insertBtn");
  const themeBtn = shadow.getElementById("themeBtn");
  const activeDot = shadow.getElementById("activeDot");
  const activeLabel = shadow.getElementById("activeLabel");

  async function syncBridge(modeId) {
    try {
      const res = await fetch(BRIDGE_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode: modeId }),
      });
      bridgeOnline = res.ok;
    } catch (_) {
      bridgeOnline = false;
    }
    render();
  }

  function insertSlashCommand() {
    const m = MODES.find((x) => x.id === currentMode);
    if (!m || !m.trigger) return;
    const text = `${m.trigger} `;
    const box = document.querySelector('[data-testid="agent-input-box"]') || document;
    const el = box.querySelector('textarea, [contenteditable="true"]') ||
               document.querySelector('textarea, [contenteditable="true"]');
    if (el) {
      el.focus();
      if (el.tagName === "TEXTAREA") {
        const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, "value")?.set;
        if (setter) setter.call(el, text + el.value);
        else el.value = text + el.value;
        el.dispatchEvent(new Event("input", { bubbles: true }));
        return;
      }
      document.execCommand("insertText", false, text);
      return;
    }
    navigator.clipboard?.writeText(text).catch(() => {});
  }

  function render() {
    const isLight = currentTheme === "light";
    bar.classList.toggle("light", isLight);
    menu.classList.toggle("light", isLight);

    const active = MODES.find((m) => m.id === currentMode) || MODES[4];
    activeDot.style.background = active.dot;
    activeLabel.textContent = active.name;
    insertBtn.style.display = active.trigger ? "inline-flex" : "none";
    insertBtn.title = active.trigger ? `Insert ${active.trigger} into prompt` : "Base mode (no trigger)";

    menu.innerHTML = "";
    for (const m of MODES) {
      const btn = document.createElement("button");
      btn.className = `item${m.id === currentMode ? " active" : ""}`;
      btn.innerHTML = `
        <div class="row">
          <span class="title"><span class="dot" style="background:${m.dot}"></span>${m.name}</span>
          <span class="badge">${m.badge}</span>
        </div>
        <div class="desc">${m.desc}</div>
      `;
      btn.onclick = (ev) => {
        ev.stopPropagation();
        currentMode = m.id;
        localStorage.setItem(STORAGE_MODE_KEY, currentMode);
        menu.classList.remove("open");
        syncBridge(currentMode);
      };
      menu.appendChild(btn);
    }
    const st = document.createElement("div");
    st.className = "status";
    st.textContent = bridgeOnline
      ? "Synced -> ~/.titan-verify/active_mode.json"
      : "Bridge offline (click / to insert slash trigger)";
    menu.appendChild(st);
  }

  modeBtn.onclick = (e) => {
    e.stopPropagation();
    menu.classList.toggle("open");
  };
  insertBtn.onclick = (e) => {
    e.stopPropagation();
    insertSlashCommand();
  };
  themeBtn.onclick = (e) => {
    e.stopPropagation();
    applyClaudeTheme(currentTheme === "dark" ? "light" : "dark");
    render();
  };

  const onDocClick = (e) => {
    if (!host.contains(e.target)) menu.classList.remove("open");
  };
  document.addEventListener("click", onDocClick);

  // Dock directly beside Antigravity's native model-selector-trigger; float bottom-right if absent
  function mount() {
    if (!document.body) return;
    const modelTrigger = document.querySelector('[data-testid="model-selector-trigger"]');
    if (modelTrigger && modelTrigger.parentElement) {
      host.style.cssText = "margin-left:6px;display:inline-flex;align-items:center;";
      bar.classList.remove("floating");
      menu.classList.remove("align-right");
      if (host.parentElement !== modelTrigger.parentElement) {
        modelTrigger.insertAdjacentElement("afterend", host);
      }
      return;
    }
    host.style.cssText = "position:fixed;right:18px;bottom:16px;z-index:2147483640;";
    bar.classList.add("floating");
    menu.classList.add("align-right");
    if (host.parentElement !== document.body) {
      document.body.appendChild(host);
    }
  }

  mount();
  const observer = new MutationObserver(mount);
  observer.observe(document.documentElement, { childList: true, subtree: true });

  applyClaudeTheme(currentTheme);
  render();
  syncBridge(currentMode);

  window.__titanModeCleanup = () => {
    observer.disconnect();
    document.removeEventListener("click", onDocClick);
    host.remove();
    themeStyle.remove();
  };
})();
