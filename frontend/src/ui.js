/**
 * Small UI helpers: DOM querying, formatting, toasts, connection indicator.
 */

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

export function el(tag, attrs = {}, children = []) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2).toLowerCase(), v);
    else if (v !== false && v != null) node.setAttribute(k, v);
  }
  for (const c of Array.isArray(children) ? children : [children]) {
    if (c == null) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

export function formatNumber(value, digits = 1) {
  if (value == null || Number.isNaN(Number(value))) return "—";
  return Number(value).toFixed(digits);
}

export function formatTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "—" : d.toLocaleTimeString();
}

const RISK_COLORS = {
  normal: "#22c55e",
  warning: "#f59e0b",
  critical: "#ef4444",
};

export function riskBadge(level) {
  const color = RISK_COLORS[level] ?? "#94a3b8";
  return el("span", {
    class: "badge",
    style: `background:${color}22;color:${color};border:1px solid ${color}55`,
    text: (level ?? "unknown").toUpperCase(),
  });
}

let toastContainer = null;
export function toast(message, type = "info") {
  if (!toastContainer) {
    toastContainer = el("div", { class: "toast-container", id: "toasts" });
    document.body.append(toastContainer);
  }
  const icon = type === "critical" ? "!" : type === "warning" ? "⚠" : type === "success" ? "✓" : "i";
  const node = el(
    "div",
    { class: `toast ${type}`, role: "status" },
    [el("span", { class: "toast-icon", text: icon }), el("span", { text: message })],
  );
  toastContainer.append(node);
  setTimeout(() => node.classList.add("show"), 10);
  setTimeout(() => {
    node.classList.remove("show");
    setTimeout(() => node.remove(), 300);
  }, 4000);
}

export function setConnectionState(state, detail) {
  // state: "online" | "offline" | "reconnecting" | "demo"
  const indicator = $("#connection-state");
  if (!indicator) return;
  const styles = {
    online: { color: "#22c55e", text: "Connected" },
    offline: { color: "#ef4444", text: "Offline" },
    reconnecting: { color: "#f59e0b", text: "Reconnecting…" },
    demo: { color: "#38bdf8", text: "Demo mode" },
  };
  const s = styles[state] ?? styles.offline;
  indicator.textContent = `${s.text}${detail ? ` — ${detail}` : ""}`;
  indicator.style.color = s.color;
  document.body.dataset.connectionState = state;
}

export function updateQualityIndicator(quality) {
  const elq = $("#sensor-quality");
  if (!elq) return;
  const q = typeof quality === "number" ? quality : 0;
  const color = q >= 0.8 ? "#22c55e" : q >= 0.5 ? "#f59e0b" : "#ef4444";
  elq.textContent = `${Math.round(q * 100)}%`;
  elq.style.color = color;
  elq.setAttribute("aria-label", `Sensor signal quality ${Math.round(q * 100)} percent`);
}

export function debounce(fn, wait = 200) {
  let t = null;
  return (...args) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...args), wait);
  };
}

export { RISK_COLORS };