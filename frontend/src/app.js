/**
 * Application entry point: auth gate, patient selector, live dashboard wiring.
 *
 * Vanilla JS SPA (no build step). Communicates with the REST API and the
 * WebSocket/Socket.IO realtime channel.
 */

import { api, ApiError, clearTokens, getAccessToken } from "./api.js";
import { RealtimeClient } from "./websocket.js";
import { ECGChart, detectLeadOff } from "./ecg.js";
import { makeTrendChart, makeRiskScoreChart, destroyCharts } from "./charts.js";
import { initAlertsPanel, addAlertToPanel } from "./alerts.js";
import {
  $,
  el,
  toast,
  setConnectionState,
  updateQualityIndicator,
  formatNumber,
  formatTime,
  riskBadge,
} from "./ui.js";

const state = {
  user: null,
  patientId: null,
  vitals: null,
  history: [],
  charts: {},
  ecg: null,
  rt: null,
};

const VITAL_METRICS = [
  { key: "heart_rate", label: "Heart Rate", unit: "bpm", digits: 0 },
  { key: "spo2", label: "SpO₂", unit: "%", digits: 1 },
  { key: "temperature", label: "Temperature", unit: "°C", digits: 2 },
  { key: "systolic_bp", label: "Systolic BP", unit: "mmHg", digits: 0 },
  { key: "diastolic_bp", label: "Diastolic BP", unit: "mmHg", digits: 0 },
  { key: "respiration_rate", label: "Respiration", unit: "/min", digits: 1 },
];

function guard(fn) {
  return async (...args) => {
    try {
      await fn(...args);
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        showLogin();
        toast("Session expired. Please log in.", "warning");
      } else {
        toast(e.message, "critical");
      }
    }
  };
}

async function login(email, password) {
  const user = await api.login(email, password);
  state.user = user;
  showDashboard();
  toast(`Welcome, ${user.full_name || user.email}`, "success");
}

function showLogin() {
  state.user = null;
  clearTokens();
  const app = $("#app");
  app.replaceChildren(loginScreen());
}

function loginScreen() {
  const form = el("form", {
    class: "login-card",
    onSubmit: async (e) => {
      e.preventDefault();
      const email = $("#login-email").value;
      const password = $("#login-password").value;
      await guard(async () => {
        await login(email, password);
      })(e);
    },
  });
  form.append(
    el("h1", { class: "login-title", text: "🩺 AI-HMS" }),
    el("p", { class: "login-sub", text: "Sign in to monitor patients" }),
    el("label", { for: "login-email", text: "Email" }),
    el("input", { id: "login-email", type: "email", required: true, placeholder: "doctor@example.com" }),
    el("label", { for: "login-password", text: "Password" }),
    el("input", { id: "login-password", type: "password", required: true }),
    el("button", { class: "btn primary", type: "submit", text: "Sign in" }),
  );
  return el("div", { class: "login-center" }, [form]);
}

function showDashboard() {
  const app = $("#app");
  app.replaceChildren(dashboard());
  initECG();
  loadPatientSelector();
  loadPatientData();
  startRealtime();
}

function dashboard() {
  const header = el("header", { class: "topbar" }, [
    el("div", { class: "brand", text: "🩺 AI-HMS" }),
    el("div", { class: "topbar-right" }, [
      el("span", { id: "connection-state", class: "conn-state", text: "Connecting…" }),
      el("span", { id: "patient-label", class: "patient-label", text: "No patient selected" }),
      el("button", { class: "btn small ghost", text: "Logout", onClick: () => showLogin() }),
    ]),
  ]);

  const controls = el("div", { class: "controls" }, [
    el("label", { for: "patient-select", text: "Patient" }),
    el("select", { id: "patient-select" }),
    el("button", { class: "btn small", id: "refresh-btn", text: "Refresh" }),
    el("button", { class: "btn small ghost", id: "export-btn", text: "Export CSV" }),
    el("label", { class: "range-picker", text: "Range" }),
    el("select", { id: "range-select" },
      el("option", { value: "60", text: "Last 60 readings" }),
      el("option", { value: "200", text: "Last 200 readings" }),
      el("option", { value: "1000", text: "Last 1000 readings" }),
    ),
  ]);

  const vitalsGrid = el("div", { class: "vitals-grid", id: "vitals-grid" });
  for (const m of VITAL_METRICS) {
    vitalsGrid.append(
      el("div", { class: "vital-card", role: "group", "aria-label": m.label },
        el("div", { class: "vital-label", text: m.label }),
        el("div", { class: "vital-value" },
          el("span", { id: `vital-${m.key}`, text: "—" }),
          el("span", { class: "vital-unit", text: m.unit }),
        ),
        el("div", { class: "vital-meta", id: `vital-meta-${m.key}`, text: "" }),
      ),
    );
  }

  const quality = el("div", { class: "quality-bar" }, [
    el("span", { text: "Sensor quality" }),
    el("span", { id: "sensor-quality", text: "—" }),
  ]);

  const ecgPanel = el("div", { class: "panel" }, [
    el("div", { class: "panel-header" }, [el("h2", { text: "ECG (lead II)" })]),
    el("canvas", { id: "ecg-canvas", class: "ecg-canvas", "aria-label": "ECG waveform" }),
  ]);

  const trendPanel = el("div", { class: "panel" }, [
    el("div", { class: "panel-header" }, [el("h2", { text: "Trends" })]),
    el("div", { class: "chart-wrap" }, [el("canvas", { id: "trend-chart", role: "img", "aria-label": "Vitals trend chart" })]),
  ]);

  const riskPanel = el("div", { class: "panel" }, [
    el("div", { class: "panel-header" }, [el("h2", { text: "Risk score" })]),
    el("div", { class: "chart-wrap" }, [el("canvas", { id: "risk-chart", role: "img", "aria-label": "Risk score chart" })]),
  ]);

  const shapPanel = el("div", { class: "panel" }, [
    el("div", { class: "panel-header" }, [el("h2", { text: "Explanation (top features)" })]),
    el("ul", { id: "shap-list", class: "shap-list", "aria-label": "Top feature contributions" }),
  ]);

  const alertsContainer = el("div", { id: "alerts-container" });

  const main = el("main", { class: "dashboard" },
    controls,
    quality,
    vitalsGrid,
    el("div", { class: "charts-grid" }, [ecgPanel, trendPanel, riskPanel]),
    shapPanel,
    alertsContainer,
  );

  // Wire controls
  $("#refresh-btn")?.addEventListener("click", () => loadPatientData());
  $("#export-btn")?.addEventListener("click", () => {
    if (!state.patientId) return toast("Select a patient first", "warning");
    // downloadCsv is imported indirectly; call via a small helper below.
    import("./api.js").then(({ downloadCsv }) => downloadCsv(state.patientId, 24));
  });
  $("#range-select")?.addEventListener("change", () => loadPatientData());

  const alertsPanelHost = el("div", { class: "panel" }, []);
  alertsPanelHost.id = "alerts-panel-host";
  main.append(alertsPanelHost);
  initAlertsPanel(alertsPanelHost);

  return el("div", { class: "dashboard-wrap" }, [header, main]);
}

async function loadPatientSelector() {
  const sel = $("#patient-select");
  if (!sel) return;
  sel.replaceChildren(el("option", { value: "", text: "Loading…" }));
  try {
    const data = await api.listPatients({ limit: 100 });
    const patients = data.patients ?? [];
    sel.replaceChildren(el("option", { value: "", text: "Select patient…" }));
    patients.forEach((p) =>
      sel.append(el("option", { value: p.id, text: `${p.patient_code} — ${p.name}` })),
    );
    sel.addEventListener("change", () => {
      state.patientId = sel.value || null;
      $("#patient-label").textContent = sel.selectedOptions[0]?.text ?? "No patient selected";
      window.__AIHMS_selected_patient = sel.value || null;
      loadPatientData();
    });
    if (patients.length === 1) {
      sel.value = patients[0].id;
      sel.dispatchEvent(new Event("change"));
    }
  } catch (e) {
    sel.replaceChildren(el("option", { value: "", text: "Failed to load patients" }));
  }
}

function applyLiveVitals(payload) {
  if (!payload) return;
  renderVitals(payload);
  if (payload.ecg_samples && state.ecg) {
    const leadOff = detectLeadOff(payload.ecg_samples) || payload.lead_off === 1;
    state.ecg.setLeadOff(leadOff);
    if (!leadOff) state.ecg.push(payload.ecg_samples);
  }
  if (payload.explanations?.length) renderShap(payload.explanations);
}

async function loadPatientData() {
  if (!state.patientId) {
    renderEmptyVitals();
    return;
  }
  await loadLatest();
  await loadHistory();
}

async function loadLatest() {
  try {
    const data = await api.latestVitals(state.patientId);
    renderVitals(data);
    renderShap(data.explanations);
    updateQualityIndicator(data.quality?.overall ?? sensorQualityFrom(data));
  } catch (e) {
    // silent; realtime will update
  }
}

function sensorQualityFrom(vitals) {
  return vitals?.quality?.overall_quality ?? 0;
}

async function loadHistory() {
  if (!state.patientId) return;
  try {
    const limit = Number($("#range-select")?.value ?? 200);
    const data = await api.historyVitals(state.patientId, { hours: 24, limit });
    state.history = data.records ?? [];
    renderCharts();
  } catch (e) {
    /* ignore transient */
  }
}

function renderVitals(payload) {
  state.vitals = payload;
  const v = payload.vitals ?? {};
  const set = (key, text) => {
    const node = $(`#vital-${key}`);
    if (node) node.textContent = formatNumber(text, key === "temperature" ? 2 : 0);
  };
  set("heart_rate", v.heart_rate);
  set("spo2", v.spo2);
  set("temperature", v.temperature);
  set("systolic_bp", v.systolic_bp);
  set("diastolic_bp", v.diastolic_bp);
  set("respiration_rate", v.respiration_rate);

  const risk = payload.risk_level ?? "normal";
  const meta = $("#vital-meta-heart_rate");
  if (meta) meta.textContent = `${risk} · ${formatTime(payload.timestamp)}`;

  if (state.ecg && payload.ecg_samples) {
    const leadOff = detectLeadOff(payload.ecg_samples) || payload.lead_off === 1;
    state.ecg.setLeadOff(leadOff);
    if (!leadOff) state.ecg.push(payload.ecg_samples);
  }

  if (payload.explanations?.length) renderShap(payload.explanations);
}

function renderShap(explanations) {
  const list = $("#shap-list");
  if (!list) return;
  list.replaceChildren(
    ...explanations.slice(0, 3).map((e) =>
      el("li", {}, [
        el("span", { class: "shap-feature", text: e.feature }),
        el("span", { class: "shap-value", text: formatNumber(e.value, 2) }),
        el("span", { class: "shap-contrib", text: `Δ ${formatNumber(e.contribution, 4)}` }),
      ]),
    ),
  );
}

function renderCharts() {
  const rows = state.history.map((r) => ({
    timestamp: r.timestamp,
    heart_rate: r.vitals?.heart_rate,
    spo2: r.vitals?.spo2,
    temperature: r.vitals?.temperature,
    systolic_bp: r.vitals?.systolic_bp ?? r.vitals?.blood_pressure?.systolic,
    risk_score: r.risk_score,
  }));
  // trend: HR/SpO2 and temp/BP on separate charts via one canvas is complex;
  // use a single multi-series chart.
  const trendCanvas = $("#trend-chart");
  if (trendCanvas && window.Chart) {
    const labels = rows.map((r) => (r.timestamp ? new Date(r.timestamp).toLocaleTimeString() : ""));
    const datasets = [
      { label: "HR", data: rows.map((r) => r.heart_rate), borderColor: "#38bdf8", tension: 0.3 },
      { label: "SpO₂", data: rows.map((r) => r.spo2), borderColor: "#a78bfa", tension: 0.3 },
    ];
    const existing = trendCanvas._chart;
    if (existing) {
      existing.data.labels = labels;
      existing.data.datasets = datasets;
      existing.update();
    } else {
      trendCanvas._chart = new window.Chart(trendCanvas, {
        type: "line",
        data: { labels, datasets },
        options: { responsive: true, maintainAspectRatio: false, animation: false },
      });
    }
  }
  const riskCanvas = $("#risk-chart");
  if (riskCanvas && window.Chart) {
    const labels2 = rows.map((r) => (r.timestamp ? new Date(r.timestamp).toLocaleTimeString() : ""));
    const data = rows.map((r) => r.risk_score);
    const existing = riskCanvas._chart;
    if (existing) {
      existing.data.labels = labels2;
      existing.data.datasets[0].data = data;
      existing.update();
    } else {
      riskCanvas._chart = new window.Chart(riskCanvas, {
        type: "line",
        data: {
          labels: labels2,
          datasets: [{ label: "risk_score", data, borderColor: "#f59e0b", fill: true }],
        },
        options: { responsive: true, maintainAspectRatio: false, animation: false },
      });
    }
  }
}

function renderEmptyVitals() {
  for (const m of VITAL_METRICS) {
    const node = $(`#vital-${m.key}`);
    if (node) node.textContent = "—";
  }
}

function startRealtime() {
  if (state.rt) {
    state.rt.disconnect();
  }
  // Prefer a native WebSocket to the backend if it exposes one; otherwise use
  // REST polling. The v2 API serves vitals/alerts over REST and does not mount
  // Socket.IO by default, so we poll as the reliable realtime channel.
  const protocol = location.protocol === "https:" ? "wss" : "ws";
  const wsUrl = `${protocol}://${location.host}/socket.io`;
  const useSocketIO = false; // backend v2 is REST-based; polling keeps it dependency-free

  if (useSocketIO && typeof io !== "undefined") {
    const client = new RealtimeClient(wsUrl, {
      onConnected: () => setConnectionState("online"),
      onDisconnected: () => setConnectionState("offline"),
      onReconnecting: (delay) => setConnectionState("reconnecting", `${Math.round(delay / 1000)}s`),
      onError: () => setConnectionState("offline"),
      onVitals: (payload) => {
        if (payload.patient_id && payload.patient_id !== state.patientId) return;
        applyLiveVitals(payload);
        loadHistory();
      },
      onAlert: (alert) => addAlertToPanel(alert),
      onHistory: (data) => {
        if (data.records) {
          state.history = data.records.slice().reverse();
          renderCharts();
        }
      },
    });
    state.rt = client;
    client.connect();
    return;
  }

  // REST polling fallback (realtime-ish, no extra infra).
  setConnectionState("online", "live (polling)");
  let pollCount = 0;
  let stopped = false;
  let timer = null;

  async function poll() {
    if (stopped || !state.patientId) return;
    try {
      const latest = await api.latestVitals(state.patientId);
      applyLiveVitals(latest);
      if (pollCount % 4 === 0) loadHistory();
      pollCount += 1;
      setConnectionState("online", "live (polling)");
    } catch (e) {
      if (e && e.status === 401) return;
      setConnectionState("offline");
    }
  }

  timer = setInterval(poll, 4000);
  poll();
  state.rt = { stop: () => { stopped = true; if (timer) clearInterval(timer); } };
}

function initECG() {
  const canvas = $("#ecg-canvas");
  if (!canvas) return;
  state.ecg = new ECGChart(canvas, { maxSamples: 300 });
}

export function boot() {
  const app = $("#app");
  app.replaceChildren(el("div", { class: "boot-screen", text: "Loading…" }));
  if (!getAccessToken()) {
    showLogin();
    return;
  }
  // Restore session via /me
  api
    .me()
    .then((me) => {
      state.user = me.user;
      showDashboard();
    })
    .catch(() => showLogin());
}

// Wait for DOM before bootstrapping.
document.addEventListener("DOMContentLoaded", () => {
  boot();
});