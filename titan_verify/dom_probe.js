async (options = {}) => {
  const overlapTolPx = typeof options.overlapTolPx === "number" ? options.overlapTolPx : 1.5;
  const maxElements = typeof options.maxElements === "number" ? options.maxElements : 400;
  const maxP95Ms = typeof options.maxP95Ms === "number" ? options.maxP95Ms : 16.0;
  const sampleFrames = typeof options.sampleFrames === "number" ? options.sampleFrames : 30;
  const runXssProbe = options.testXss !== false;
  const selector =
    typeof options.selector === "string"
      ? options.selector
      : 'button, a, input, select, textarea, label, [role="button"], h1, h2, h3, h4, p, span, td, th, canvas, [data-probe-item]';

  const errors = [];
  const docEl = document.documentElement;
  const horizontalOverflow = docEl.scrollWidth > docEl.clientWidth + 1;

  const isVisible = (el, style) => {
    if (!style || style.display === "none" || style.visibility === "hidden" || style.opacity === "0") {
      return false;
    }
    if (el.getAttribute && el.getAttribute("aria-hidden") === "true") {
      return false;
    }
    const r = el.getBoundingClientRect();
    return r && r.width > 0 && r.height > 0;
  };

  const labelTag = (el) => {
    const tag = (el.tagName || "el").toLowerCase();
    const idPart = el.id ? `#${el.id}` : "";
    return `${tag}${idPart}`;
  };

  const rawNodes = Array.from(document.querySelectorAll(selector)).slice(0, maxElements);
  const visible = [];
  const clippedLabels = [];

  for (const el of rawNodes) {
    const style = window.getComputedStyle(el);
    if (!isVisible(el, style)) continue;
    const rect = el.getBoundingClientRect();
    visible.push({ el, rect, label: labelTag(el) });

    const overflowX = style.overflowX || "visible";
    const isScrollContainer = overflowX === "auto" || overflowX === "scroll";
    if (!isScrollContainer && el.clientWidth > 0 && el.scrollWidth > el.clientWidth + 1) {
      clippedLabels.push({
        element: labelTag(el),
        text: String(el.textContent || "").trim().slice(0, 60),
        clientWidth: el.clientWidth,
        scrollWidth: el.scrollWidth,
      });
    }
  }

  // Sort by rect.left so overlap checking runs as an O(N log N) sweep-line instead of O(N^2).
  visible.sort((a, b) => a.rect.left - b.rect.left);
  const overlaps = [];
  for (let i = 0; i < visible.length; i++) {
    const a = visible[i];
    for (let j = i + 1; j < visible.length; j++) {
      const b = visible[j];
      if (b.rect.left >= a.rect.right - overlapTolPx) break;
      const yOverlap =
        Math.min(a.rect.bottom, b.rect.bottom) - Math.max(a.rect.top, b.rect.top);
      const xOverlap =
        Math.min(a.rect.right, b.rect.right) - Math.max(a.rect.left, b.rect.left);
      if (xOverlap <= overlapTolPx || yOverlap <= overlapTolPx) continue;
      if (
        (a.el.contains && a.el.contains(b.el)) ||
        (b.el.contains && b.el.contains(a.el))
      ) {
        continue;
      }
      if (
        (a.el.htmlFor && b.el.id && a.el.htmlFor === b.el.id) ||
        (b.el.htmlFor && a.el.id && b.el.htmlFor === a.el.id)
      ) {
        continue;
      }
      overlaps.push({
        a: a.label,
        b: b.label,
        xOverlap: Number(xOverlap.toFixed(2)),
        yOverlap: Number(yOverlap.toFixed(2)),
      });
    }
  }

  let xssSafe = window.__xss === undefined;
  if (runXssProbe && xssSafe) {
    const payloads = [
      "<img src=x onerror=window.__xss=1>",
      "\"><script>window.__xss=1</script>",
    ];
    const inputs = Array.from(
      document.querySelectorAll('input[type="text"], input[type="search"], input:not([type]), textarea')
    ).slice(0, 5);
    const baselineImgs = document.querySelectorAll('img[onerror], script[data-injected]').length;

    for (const input of inputs) {
      if (input.disabled) continue;
      const prevVal = input.value;
      for (const payload of payloads) {
        input.value = payload;
        input.dispatchEvent(new Event("input", { bubbles: true }));
        input.dispatchEvent(new Event("change", { bubbles: true }));
        await Promise.resolve();
        const postImgs = document.querySelectorAll('img[onerror], script[data-injected]').length;
        if (window.__xss !== undefined || postImgs > baselineImgs) {
          xssSafe = false;
          errors.push(`XSS payload executed via ${labelTag(input)}`);
        }
      }
      input.value = prevVal;
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.dispatchEvent(new Event("change", { bubbles: true }));
    }
  }
  if (!xssSafe && errors.length === 0) {
    errors.push("window.__xss became defined");
  }

  let frameTimes = [];
  const sim = window.__SIM_STATE__;
  if (sim && Array.isArray(sim.frameTimesMs) && sim.frameTimesMs.length > 0) {
    frameTimes = sim.frameTimesMs.slice();
  } else if (sim && Array.isArray(sim.stepTimesMs) && sim.stepTimesMs.length > 0) {
    frameTimes = sim.stepTimesMs.slice();
  } else if (sampleFrames > 0 && typeof window.requestAnimationFrame === "function") {
    frameTimes = await new Promise((resolve) => {
      const samples = [];
      let prev = null;
      const tick = (now) => {
        if (prev !== null) samples.push(now - prev);
        prev = now;
        if (samples.length >= sampleFrames) {
          resolve(samples);
          return;
        }
        window.requestAnimationFrame(tick);
      };
      window.requestAnimationFrame(tick);
    });
  }

  let p50Ms = 0;
  let p95Ms = 0;
  let maxMs = 0;
  let frameOk = true;
  if (frameTimes.length > 0) {
    const validFrames = frameTimes.filter((v) => typeof v === "number" && Number.isFinite(v) && v >= 0);
    if (validFrames.length !== frameTimes.length) {
      frameOk = false;
      errors.push("Non-finite frame timing detected");
    } else {
      const sorted = validFrames.slice().sort((a, b) => a - b);
      p50Ms = sorted[Math.floor((sorted.length - 1) * 0.5)];
      p95Ms = sorted[Math.min(sorted.length - 1, Math.ceil(sorted.length * 0.95) - 1)];
      maxMs = sorted[sorted.length - 1];
      if (p95Ms > maxP95Ms) {
        frameOk = false;
        errors.push(`p95 frame time ${p95Ms.toFixed(2)}ms exceeds ${maxP95Ms.toFixed(2)}ms`);
      }
    }
  }

  const simErrors = [];
  const simPresent = sim !== undefined && sim !== null;
  if (simPresent) {
    const visited = new Set();
    const scanFinite = (val, path) => {
      if (typeof val === "number") {
        if (!Number.isFinite(val)) {
          simErrors.push(`Non-finite numeric field at __SIM_STATE__.${path}`);
        }
        return;
      }
      if (!val || typeof val !== "object" || visited.has(val)) return;
      visited.add(val);
      if (Array.isArray(val)) {
        for (let i = 0; i < val.length; i++) {
          scanFinite(val[i], `${path}[${i}]`);
        }
      } else {
        for (const [k, v] of Object.entries(val)) {
          scanFinite(v, path ? `${path}.${k}` : k);
        }
      }
    };
    scanFinite(sim, "");

    if (typeof sim.violations === "number" && sim.violations !== 0) {
      simErrors.push(`__SIM_STATE__.violations=${sim.violations}`);
    } else if (Array.isArray(sim.violations) && sim.violations.length > 0) {
      simErrors.push(`__SIM_STATE__.violations length=${sim.violations.length}`);
    }
    const reportedP95 = typeof sim.p95StepMs === "number" ? sim.p95StepMs : sim.p95_step_ms;
    if (typeof reportedP95 === "number" && reportedP95 > maxP95Ms) {
      simErrors.push(`__SIM_STATE__ p95=${reportedP95}ms exceeds ${maxP95Ms}ms`);
    }
  }
  const simValid = simErrors.length === 0;
  errors.push(...simErrors);

  const ok =
    overlaps.length === 0 &&
    clippedLabels.length === 0 &&
    !horizontalOverflow &&
    xssSafe &&
    frameOk &&
    simValid;

  return {
    ok,
    overlaps,
    clippedLabels,
    horizontalOverflow,
    xssSafe,
    frameStats: {
      count: frameTimes.length,
      p50Ms: Number(p50Ms.toFixed(3)),
      p95Ms: Number(p95Ms.toFixed(3)),
      maxMs: Number(maxMs.toFixed(3)),
      withinBudget: frameOk,
    },
    simState: {
      present: simPresent,
      valid: simValid,
      errors: simErrors,
    },
    errors,
  };
}
