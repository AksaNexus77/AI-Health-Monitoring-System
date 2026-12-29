/* ═══════════════════════════════════════════════════════════════════════
   AI-HMS  ·  Frontend Application
   Handles: WebSocket, Chart.js charts, ECG canvas, alerts, views, export
═══════════════════════════════════════════════════════════════════════ */

"use strict";

// ── Config ─────────────────────────────────────────────────────────────────
const API_BASE  = window.location.origin;
const WS_URL    = API_BASE;
const MAX_HIST  = 60;   // data points kept in memory for mini-charts

// ── State ──────────────────────────────────────────────────────────────────
const state = {
  connected:     false,
  monitoring:    true,
  latestVitals:  null,
  history: {
    hr:   [], spo2: [], temp: [], sys: [], dia: [], resp: [], hrv: [],
    ts:   [],
  },
  alerts:        [],
  alertCount:    0,
  startTime:     Date.now(),
  totalReads:    0,
  ecgRunning:    true,
  ecgBuffer:     [],
  trendRange:    1,
  socket:        null,
};

// ── Chart instances ────────────────────────────────────────────────────────
const charts = {};

// ── Chart.js global defaults ───────────────────────────────────────────────
Chart.defaults.color          = "#7a9ab8";
Chart.defaults.borderColor    = "rgba(255,255,255,0.05)";
Chart.defaults.font.family    = "'JetBrains Mono', monospace";
Chart.defaults.font.size      = 10;
Chart.defaults.animation.duration = 0;    // disable animation for real-time

// ══════════════════════════════════════════════════════════════════════════
//  INIT
// ══════════════════════════════════════════════════════════════════════════

document.addEventListener("DOMContentLoaded", () => {
  initMiniCharts();
  initSpO2Ring();
  initTrendCharts();
  initECGCanvas();
  connectWebSocket();
  startClock();
  startUptimeCounter();
  startRespDots();
  loadPatientInfo();
  loadAlerts();
  loadSensorStatus();

  // Set today's date in patient admitted field
  const admitField = document.getElementById("pat-admitted");
  if (admitField) admitField.valueAsDate = new Date();
});

// ══════════════════════════════════════════════════════════════════════════
//  WEBSOCKET
// ══════════════════════════════════════════════════════════════════════════

function connectWebSocket() {
  state.socket = io(WS_URL, { transports: ["websocket", "polling"] });

  state.socket.on("connect", () => {
    state.connected = true;
    setConnectionStatus("connected");
    toast("Connected to AI-HMS server", "info");
    // Request last hour of history
    state.socket.emit("request_history", { hours: 1, limit: 60 });
  });

  state.socket.on("disconnect", () => {
    state.connected = false;
    setConnectionStatus("error");
    toast("Connection lost. Retrying…", "warning");
  });

  state.socket.on("connect_error", () => {
    setConnectionStatus("error");
    // Fall back to simulation for demo purposes
    startDemoMode();
  });

  state.socket.on("vitals_update", (data) => {
    processVitalsUpdate(data);
  });

  state.socket.on("alert", (alert) => {
    ingestAlert(alert);
  });

  state.socket.on("history_data", (data) => {
    if (data.records && data.records.length) {
      // Load history oldest-first
      const sorted = [...data.records].reverse();
      sorted.forEach(r => pushHistory(r));
      updateTrendCharts();
    }
  });
}

// ── Demo/simulation mode when no backend is running ────────────────────────
let _demoInterval = null;
function startDemoMode() {
  if (_demoInterval) return;
  setConnectionStatus("demo");
  toast("Running in demo mode (no backend)", "info");

  // Synthetic state for demo
  const sim = {
    phase: 0,
    hrBase: 72, spo2Base: 98, tempBase: 36.8,
    sysBase: 118, diaBase: 76,
  };

  _demoInterval = setInterval(() => {
    sim.phase += 0.1;
    const hr   = +(sim.hrBase + 8 * Math.sin(sim.phase) + gauss(0, 1.5)).toFixed(1);
    const spo2 = +(sim.spo2Base + 0.5 * Math.sin(sim.phase * 0.3) + gauss(0, 0.15)).toFixed(1);
    const temp = +(sim.tempBase + 0.02 * Math.sin(sim.phase * 0.05) + gauss(0, 0.02)).toFixed(2);
    const sys  = +(sim.sysBase + 0.5 * (hr - 72) + gauss(0, 2)).toFixed(1);
    const dia  = +(sim.diaBase + 0.3 * (hr - 72) + gauss(0, 1.5)).toFixed(1);
    const resp = +(14 + gauss(0, 0.5)).toFixed(1);
    const hrv  = +(40 + 5 * Math.sin(sim.phase * 0.2) + gauss(0, 2)).toFixed(1);

    // Build ECG array
    const ecgSamples = generateSimECG(50, sim.phase);

    const payload = {
      timestamp:    new Date().toISOString(),
      patient_id:   "P-001",
      vitals: {
        heart_rate:        clamp(hr, 40, 200),
        spo2:              clamp(spo2, 85, 100),
        temperature:       clamp(temp, 34, 42),
        hrv:               clamp(hrv, 5, 120),
        respiration_rate:  clamp(resp, 6, 40),
        blood_pressure: { systolic: clamp(sys, 60, 220), diastolic: clamp(dia, 40, 130) },
        ecg_samples:       ecgSamples,
        read_count:        ++state.totalReads,
      },
      ai_analysis: deriveAIResult(hr, spo2, temp, sys, dia, resp, hrv),
      device_status: {
        max30100: { connected: false }, ad8232: { connected: false },
        ds18b20:  { connected: false }, mode: "simulation",
        read_count: state.totalReads,
      },
    };

    processVitalsUpdate(payload);
  }, 2000);
}

function gauss(mean, std) {
  // Box-Muller
  let u = 0, v = 0;
  while (!u) u = Math.random();
  while (!v) v = Math.random();
  return mean + std * Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v);
}
function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

function generateSimECG(n, phase) {
  const samples = [];
  for (let i = 0; i < n; i++) {
    const t = ((phase + i) / n) % 1;
    const p  =  0.15 * Math.exp(-Math.pow(t - 0.2, 2) / 0.002);
    const q  = -0.10 * Math.exp(-Math.pow(t - 0.45, 2) / 0.0002);
    const r  =  1.00 * Math.exp(-Math.pow(t - 0.5,  2) / 0.0001);
    const s  = -0.25 * Math.exp(-Math.pow(t - 0.55, 2) / 0.0002);
    const tw =  0.30 * Math.exp(-Math.pow(t - 0.7,  2) / 0.005);
    samples.push(+((p + q + r + s + tw) * 800 + gauss(0, 10)).toFixed(2));
  }
  return samples;
}

function deriveAIResult(hr, spo2, temp, sys, dia, resp, hrv) {
  let critical = hr < 40 || hr > 150 || spo2 < 88 || temp > 39.5 || temp < 35 || sys > 180 || sys < 70;
  let warning  = hr < 60 || hr > 100 || spo2 < 95 || temp > 37.5 || sys > 140 || resp > 20 || resp < 12;
  const risk   = critical ? "critical" : warning ? "warning" : "normal";
  const score  = critical ? +(Math.random() * 0.25 + 0.75).toFixed(3) :
                 warning  ? +(Math.random() * 0.35 + 0.40).toFixed(3) :
                            +(Math.random() * 0.35 + 0.02).toFixed(3);
  const anomalies = [];
  if (hr < 60)   anomalies.push({ name: "Bradycardia",   severity: "warning",  detail: `HR ${hr.toFixed(0)} bpm < 60` });
  if (hr > 100)  anomalies.push({ name: "Tachycardia",   severity: "warning",  detail: `HR ${hr.toFixed(0)} bpm > 100` });
  if (spo2 < 95) anomalies.push({ name: "Hypoxemia",     severity: "warning",  detail: `SpO₂ ${spo2.toFixed(1)}%` });
  if (spo2 < 88) anomalies.push({ name: "Severe Hypoxemia", severity: "critical", detail: `SpO₂ ${spo2.toFixed(1)}%` });
  if (temp > 37.5) anomalies.push({ name: "Fever",       severity: "warning",  detail: `${temp.toFixed(1)}°C` });
  if (sys > 140) anomalies.push({ name: "Hypertension",  severity: "warning",  detail: `${sys.toFixed(0)} mmHg` });
  const recs = [];
  if (risk === "normal") recs.push("✓ All vitals within normal range. Continue monitoring.");
  if (anomalies.some(a => a.name === "Hypoxemia")) recs.push("Assess oxygen supplementation. Monitor SpO₂ trend.");
  if (anomalies.some(a => a.name === "Fever")) recs.push("Consider antipyretic therapy. Check fluid intake.");
  return { risk_level: risk, risk_score: score, risk_color: { normal:"#22c55e", warning:"#f59e0b", critical:"#ef4444" }[risk],
           confidence: +(Math.random() * 0.1 + 0.88).toFixed(3), anomalies, recommendations: recs, model_type: "demo" };
}

// ══════════════════════════════════════════════════════════════════════════
//  DATA PROCESSING
// ══════════════════════════════════════════════════════════════════════════

function processVitalsUpdate(data) {
  state.latestVitals = data;
  const v  = data.vitals || {};
  const ai = data.ai_analysis || {};
  const ts = data.timestamp;

  // Update display
  updateVitalCards(v, ai);
  updateAIPanel(ai);
  updateTimestamp(ts);
  updateRiskBanner(ai.risk_level, ai.risk_score);

  // Push to history
  pushHistory(data);

  // Update ECG
  if (v.ecg_samples && v.ecg_samples.length) {
    state.ecgBuffer.push(...v.ecg_samples);
    if (state.ecgBuffer.length > 800) state.ecgBuffer.splice(0, state.ecgBuffer.length - 800);
  }

  // Update sensor status counters
  document.getElementById("si-reads").textContent = v.read_count || state.totalReads;

  // Update mini charts
  updateMiniChart(charts.miniHR,  state.history.hr);
  updateMiniChart(charts.miniHRV, state.history.hrv);
  updateMiniChart(charts.miniBP,  state.history.sys);

  // Heartbeat animation
  const cardHR = document.getElementById("card-hr");
  cardHR.classList.add("beating");
  setTimeout(() => cardHR.classList.remove("beating"), 600);
}

function pushHistory(data) {
  const v  = data.vitals || {};
  const bp = v.blood_pressure || {};
  const ts = data.timestamp;

  const fields = [
    ["hr",   v.heart_rate],
    ["spo2", v.spo2],
    ["temp", v.temperature],
    ["sys",  bp.systolic],
    ["dia",  bp.diastolic],
    ["resp", v.respiration_rate],
    ["hrv",  v.hrv],
    ["ts",   ts],
  ];

  fields.forEach(([key, val]) => {
    if (val !== undefined && val !== null) {
      state.history[key].push(val);
      if (state.history[key].length > MAX_HIST) state.history[key].shift();
    }
  });
}

// ══════════════════════════════════════════════════════════════════════════
//  VITAL CARDS UI
// ══════════════════════════════════════════════════════════════════════════

function updateVitalCards(v, ai) {
  // Heart rate
  setVital("hr-value", v.heart_rate, 1, "bpm", 60, 100, "card-hr", "hr-status");
  // SpO2
  setVital("spo2-value", v.spo2, 1, "%", 95, 100, "card-spo2", "spo2-status");
  updateSpO2Ring(v.spo2);
  // Temperature
  setVital("temp-value", v.temperature, 1, "°C", 36.1, 37.5, "card-temp", "temp-status");
  updateTempBar(v.temperature);
  // Blood Pressure
  const bp = v.blood_pressure || {};
  if (bp.systolic !== undefined)  document.getElementById("bp-sys").textContent = bp.systolic.toFixed(0);
  if (bp.diastolic !== undefined) document.getElementById("bp-dia").textContent = bp.diastolic.toFixed(0);
  updateBPStatus(bp.systolic);
  // Respiration
  setVital("resp-value", v.respiration_rate, 1, "/min", 12, 20, "card-resp", "resp-status");
  // HRV
  setVital("hrv-value", v.hrv, 1, "ms", 20, 80, "card-hrv", "hrv-status");
  // ECG stats
  document.getElementById("ecg-hr").textContent  = v.heart_rate ? v.heart_rate.toFixed(0) : "--";
  document.getElementById("ecg-hrv").textContent = v.hrv ? v.hrv.toFixed(1) : "--";
}

function setVital(valueId, value, decimals, unit, low, high, cardId, statusId) {
  if (value === undefined || value === null) return;
  const el     = document.getElementById(valueId);
  const card   = document.getElementById(cardId);
  const status = document.getElementById(statusId);
  if (!el) return;

  el.textContent = value.toFixed(decimals);

  let level = "normal", label = "NORMAL";
  if (value < low * 0.85 || value > high * 1.2) {
    level = "critical"; label = "CRITICAL";
  } else if (value < low || value > high) {
    level = "warning"; label = "WARNING";
  }

  el.style.color = level === "normal" ? "var(--text-primary)" :
                   level === "warning" ? "var(--warning)" : "var(--critical)";

  if (card) {
    card.className = `vital-card ${cardId === "card-hr" ? "pulse-card" : ""} status-${level}`;
  }
  if (status) {
    status.textContent  = label;
    status.className    = `vital-status ${level === "normal" ? "" : level}`;
  }
}

function updateBPStatus(sys) {
  if (!sys) return;
  const card = document.getElementById("card-bp");
  const st   = document.getElementById("bp-status");
  let level = "normal", label = "NORMAL";
  if (sys > 180 || sys < 70) { level = "critical"; label = "CRITICAL"; }
  else if (sys > 140 || sys < 90) { level = "warning"; label = "WARNING"; }
  if (card) card.className = `vital-card status-${level}`;
  if (st)   { st.textContent = label; st.className = `vital-status ${level === "normal" ? "" : level}`; }
}

// Temperature bar: maps 35–40°C to 0–100%
function updateTempBar(temp) {
  if (temp === undefined) return;
  const pct = Math.min(100, Math.max(0, ((temp - 35) / 5) * 100));
  const bar = document.getElementById("temp-bar");
  if (bar) bar.style.width = pct + "%";
}

// ══════════════════════════════════════════════════════════════════════════
//  AI PANEL
// ══════════════════════════════════════════════════════════════════════════

function updateAIPanel(ai) {
  if (!ai) return;

  // Risk score
  const scoreEl = document.getElementById("ai-score");
  if (scoreEl) {
    scoreEl.textContent = (ai.risk_score || 0).toFixed(3);
    scoreEl.style.color = ai.risk_color || "var(--normal)";
  }

  // Model badge
  const badge = document.getElementById("model-badge");
  if (badge) badge.textContent = ai.model_type === "xgboost" ? "XGBoost" :
                                  ai.model_type === "demo"    ? "Demo"    : "Rules";

  // Anomalies
  const anomList = document.getElementById("anomalies-list");
  if (anomList) {
    if (!ai.anomalies || ai.anomalies.length === 0) {
      anomList.innerHTML = '<div class="no-anomalies">✓ No anomalies detected</div>';
    } else {
      anomList.innerHTML = ai.anomalies.map(a => `
        <div class="anomaly-item ${a.severity}">
          <span class="anomaly-name">${a.name}</span>
          <span class="anomaly-detail">${a.detail || ""}</span>
        </div>`).join("");
    }
  }

  // Recommendations
  const recList = document.getElementById("recommendations-list");
  if (recList) {
    recList.innerHTML = (ai.recommendations || []).map(r =>
      `<div class="rec-item">${r}</div>`
    ).join("") || '<div class="no-anomalies">No recommendations</div>';
  }
}

// ══════════════════════════════════════════════════════════════════════════
//  RISK BANNER & TIMESTAMP
// ══════════════════════════════════════════════════════════════════════════

function updateRiskBanner(level, score) {
  const dot  = document.getElementById("risk-dot");
  const text = document.getElementById("risk-text");
  if (!dot || !text) return;
  const label = level ? level.toUpperCase() : "ASSESSING";
  dot.className  = `risk-indicator ${level || ""}`;
  text.textContent = `${label}`;
  text.style.color = level === "critical" ? "var(--critical)" :
                     level === "warning"  ? "var(--warning)"  :
                     level === "normal"   ? "var(--normal)"   : "var(--text-secondary)";
}

function updateTimestamp(ts) {
  const el = document.getElementById("last-update");
  if (!el || !ts) return;
  const d = new Date(ts);
  el.textContent = d.toLocaleTimeString("en-GB", { hour12: false });
}

// ══════════════════════════════════════════════════════════════════════════
//  MINI CHARTS  (sparklines)
// ══════════════════════════════════════════════════════════════════════════

function initMiniCharts() {
  charts.miniHR  = createMiniChart("mini-hr",  "#00d4aa");
  charts.miniHRV = createMiniChart("mini-hrv", "#60a5fa");
  charts.miniBP  = createMiniChart("mini-bp",  "#f59e0b");
}

function createMiniChart(canvasId, color) {
  const ctx = document.getElementById(canvasId);
  if (!ctx) return null;
  return new Chart(ctx, {
    type: "line",
    data: {
      labels:   Array(MAX_HIST).fill(""),
      datasets: [{
        data:            Array(MAX_HIST).fill(null),
        borderColor:     color,
        borderWidth:     1.5,
        pointRadius:     0,
        tension:         0.4,
        fill:            true,
        backgroundColor: hexToRgba(color, 0.08),
      }]
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins:  { legend: { display: false }, tooltip: { enabled: false } },
      scales:   { x: { display: false }, y: { display: false } },
      elements: { line: { capBezierPoints: false } },
    }
  });
}

function updateMiniChart(chart, dataArr) {
  if (!chart) return;
  const padded = Array(MAX_HIST).fill(null);
  const start  = Math.max(0, MAX_HIST - dataArr.length);
  dataArr.slice(-MAX_HIST).forEach((v, i) => { padded[start + i] = v; });
  chart.data.datasets[0].data = padded;
  chart.update("none");
}

// ══════════════════════════════════════════════════════════════════════════
//  SPO2 RING
// ══════════════════════════════════════════════════════════════════════════

function initSpO2Ring() {
  const ctx = document.getElementById("spo2-ring");
  if (!ctx) return;
  charts.spo2Ring = new Chart(ctx, {
    type: "doughnut",
    data: {
      datasets: [{
        data:            [98, 2],
        backgroundColor: ["#00d4aa", "rgba(255,255,255,0.04)"],
        borderWidth:     0,
        borderRadius:    4,
      }]
    },
    options: {
      responsive: false,
      cutout: "75%",
      plugins: { legend: { display: false }, tooltip: { enabled: false } },
      animation: { duration: 400, easing: "easeInOutQuart" },
    }
  });
}

function updateSpO2Ring(spo2) {
  if (!charts.spo2Ring || spo2 === undefined) return;
  const clamped = clamp(spo2, 0, 100);
  const color   = clamped >= 95 ? "#00d4aa" : clamped >= 88 ? "#f59e0b" : "#ef4444";
  charts.spo2Ring.data.datasets[0].data            = [clamped, 100 - clamped];
  charts.spo2Ring.data.datasets[0].backgroundColor = [color, "rgba(255,255,255,0.04)"];
  charts.spo2Ring.update();
  const label = document.getElementById("spo2-ring-label");
  if (label) { label.textContent = clamped.toFixed(1); label.style.color = color; }
}

// ══════════════════════════════════════════════════════════════════════════
//  TREND CHARTS
// ══════════════════════════════════════════════════════════════════════════

const TREND_COLORS = {
  hr:   "#00d4aa", spo2: "#60a5fa", temp: "#f59e0b",
  sys:  "#ef4444", dia:  "#fb923c", resp: "#a78bfa", hrv: "#34d399",
};

function initTrendCharts() {
  const defs = [
    { id: "trend-hr",   key: "hr",   label: "Heart Rate",   color: TREND_COLORS.hr,   yMin: 40,  yMax: 180 },
    { id: "trend-spo2", key: "spo2", label: "SpO₂",         color: TREND_COLORS.spo2, yMin: 80,  yMax: 102 },
    { id: "trend-temp", key: "temp", label: "Temperature",  color: TREND_COLORS.temp, yMin: 35,  yMax: 41  },
    { id: "trend-bp",   key: null,   label: "BP",           color: TREND_COLORS.sys,  yMin: 40,  yMax: 220,
      extra: { key: "dia", color: TREND_COLORS.dia, label: "Diastolic" } },
    { id: "trend-resp", key: "resp", label: "Respiration",  color: TREND_COLORS.resp, yMin: 5,   yMax: 40  },
    { id: "trend-hrv",  key: "hrv",  label: "HRV",          color: TREND_COLORS.hrv,  yMin: 0,   yMax: 120 },
  ];

  defs.forEach(def => {
    const ctx = document.getElementById(def.id);
    if (!ctx) return;

    const datasets = [{
      label:           def.label,
      data:            [],
      borderColor:     def.color,
      borderWidth:     1.5,
      pointRadius:     0,
      tension:         0.3,
      fill:            true,
      backgroundColor: hexToRgba(def.color, 0.06),
    }];

    if (def.extra) {
      datasets.push({
        label:           def.extra.label,
        data:            [],
        borderColor:     def.extra.color,
        borderWidth:     1.5,
        pointRadius:     0,
        tension:         0.3,
        fill:            false,
      });
    }

    charts[def.id] = new Chart(ctx, {
      type: "line",
      data: { labels: [], datasets },
      options: {
        responsive: true, maintainAspectRatio: false,
        plugins: {
          legend:  { display: !!def.extra, labels: { boxWidth: 10, padding: 10, font: { size: 9 } } },
          tooltip: { mode: "index", intersect: false },
        },
        scales: {
          x: {
            ticks: { maxTicksLimit: 6, font: { size: 9 } },
            grid:  { color: "rgba(255,255,255,0.04)" },
          },
          y: {
            min: def.yMin, max: def.yMax,
            ticks: { font: { size: 9 } },
            grid:  { color: "rgba(255,255,255,0.04)" },
          },
        },
      },
      _def: def,
    });
  });
}

function updateTrendCharts() {
  const labels = state.history.ts.map(ts => {
    const d = new Date(ts);
    return d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
  });

  const keyMap = {
    "trend-hr":   ["hr"],
    "trend-spo2": ["spo2"],
    "trend-temp": ["temp"],
    "trend-bp":   ["sys", "dia"],
    "trend-resp": ["resp"],
    "trend-hrv":  ["hrv"],
  };

  Object.entries(keyMap).forEach(([chartId, keys]) => {
    const chart = charts[chartId];
    if (!chart) return;
    chart.data.labels = labels;
    keys.forEach((k, i) => {
      chart.data.datasets[i].data = state.history[k];
    });
    chart.update("none");
  });
}

function setTrendRange(hours, btn) {
  state.trendRange = hours;
  document.querySelectorAll(".trend-btn").forEach(b => b.classList.remove("active"));
  btn.classList.add("active");
  // Request new data from server
  if (state.socket && state.socket.connected) {
    state.socket.emit("request_history", { hours, limit: hours * 30 });
  } else {
    updateTrendCharts();
  }
}

// ══════════════════════════════════════════════════════════════════════════
//  ECG CANVAS
// ══════════════════════════════════════════════════════════════════════════

let ecgAnimId = null;
let ecgXPos   = 0;

function initECGCanvas() {
  const canvas = document.getElementById("ecg-canvas");
  if (!canvas) return;

  function resize() {
    canvas.width  = canvas.offsetWidth;
    canvas.height = canvas.offsetHeight;
  }
  resize();
  window.addEventListener("resize", resize);

  drawECG();
}

function drawECG() {
  const canvas = document.getElementById("ecg-canvas");
  if (!canvas) return;
  const ctx    = canvas.getContext("2d");
  const W      = canvas.width;
  const H      = canvas.height;
  const MID    = H / 2;
  const SPEED  = 3;   // pixels per frame

  function frame() {
    if (!state.ecgRunning) {
      ecgAnimId = requestAnimationFrame(frame);
      return;
    }

    // Erase leading edge (black bar)
    ctx.fillStyle = "#040a06";
    ctx.fillRect(ecgXPos, 0, SPEED + 4, H);
    ctx.fillRect((ecgXPos + SPEED + 4) % W, 0, 2, H);

    // Draw new ECG segment
    if (state.ecgBuffer.length > SPEED) {
      ctx.strokeStyle = "#00ff88";
      ctx.lineWidth   = 1.5;
      ctx.shadowColor = "#00ff88";
      ctx.shadowBlur  = 4;
      ctx.beginPath();

      for (let i = 0; i < SPEED; i++) {
        const sample = state.ecgBuffer.shift() || 0;
        const y = MID - (sample / 800) * (H * 0.4);
        const x = (ecgXPos + i) % W;
        if (i === 0) ctx.moveTo(x, clamp(y, 2, H - 2));
        else         ctx.lineTo(x, clamp(y, 2, H - 2));
      }
      ctx.stroke();
      ctx.shadowBlur = 0;
    }

    ecgXPos = (ecgXPos + SPEED) % W;
    ecgAnimId = requestAnimationFrame(frame);
  }

  ecgAnimId = requestAnimationFrame(frame);
}

function toggleECG() {
  state.ecgRunning = document.getElementById("ecg-run").checked;
}

// ══════════════════════════════════════════════════════════════════════════
//  ALERTS
// ══════════════════════════════════════════════════════════════════════════

function ingestAlert(alert) {
  state.alerts.unshift(alert);
  state.alertCount++;
  updateAlertBadge();
  renderAlerts();
  toast(`${alert.title}: ${alert.message}`, alert.severity);
}

function updateAlertBadge() {
  const badge = document.getElementById("alert-badge");
  const unack  = state.alerts.filter(a => !a.acknowledged).length;
  badge.textContent = unack;
  badge.classList.toggle("visible", unack > 0);
  document.getElementById("si-alerts").textContent = state.alertCount;
}

function renderAlerts() {
  const container = document.getElementById("alerts-container");
  if (!container) return;

  if (state.alerts.length === 0) {
    container.innerHTML = '<div class="empty-state">No alerts recorded</div>';
    return;
  }

  container.innerHTML = state.alerts.map(a => `
    <div class="alert-item ${a.severity} ${a.acknowledged ? "acknowledged" : ""}" id="alert-${a.id}">
      <span class="alert-icon">${a.severity === "critical" ? "🚨" : "⚠️"}</span>
      <div class="alert-body">
        <div class="alert-title">${escHtml(a.title)}</div>
        <div class="alert-msg">${escHtml(a.message)}</div>
        <div class="alert-time">${new Date(a.timestamp).toLocaleString()}</div>
      </div>
      ${!a.acknowledged ? `<button class="alert-ack" onclick="acknowledgeAlert('${a.id}')">ACK</button>` : '<span style="font-size:0.6rem;color:var(--text-dim);">ACK\'D</span>'}
    </div>
  `).join("");
}

async function acknowledgeAlert(id) {
  try {
    await fetch(`${API_BASE}/api/alerts/${id}/acknowledge`, { method: "POST" });
  } catch (_) {}
  const alert = state.alerts.find(a => a.id === id);
  if (alert) alert.acknowledged = true;
  renderAlerts();
  updateAlertBadge();
}

function clearAlerts() {
  state.alerts = [];
  state.alertCount = 0;
  updateAlertBadge();
  renderAlerts();
}

async function loadAlerts() {
  try {
    const res  = await fetch(`${API_BASE}/api/alerts?limit=50`);
    const data = await res.json();
    if (data.alerts) {
      state.alerts     = data.alerts;
      state.alertCount = data.count;
      updateAlertBadge();
      renderAlerts();
    }
  } catch (_) {}
}

// ══════════════════════════════════════════════════════════════════════════
//  PATIENT INFO
// ══════════════════════════════════════════════════════════════════════════

async function loadPatientInfo() {
  try {
    const res  = await fetch(`${API_BASE}/api/patient`);
    const data = await res.json();
    applyPatientInfo(data);
  } catch (_) {}
}

function applyPatientInfo(info) {
  const set = (id, val) => { const el = document.getElementById(id); if (el && val) el.value = val; };
  set("pat-name",      info.name);
  set("pat-id",        info.patient_id);
  set("pat-age",       info.age);
  set("pat-gender",    info.gender);
  set("pat-diagnosis", info.diagnosis);
  set("pat-physician", info.physician);
  set("pat-ward",      info.ward);
  set("pat-admitted",  info.admitted);

  // Update header
  const nameEl = document.getElementById("hdr-patient-name");
  const infoEl = document.getElementById("hdr-patient-info");
  if (nameEl && info.name) nameEl.textContent = info.name;
  if (infoEl) infoEl.textContent = `ID: ${info.patient_id || "P-001"} · ${info.ward || ""}`;

  // Update avatar initials
  const name = info.name || "Patient";
  const parts = name.split(" ");
  const initials = (parts[0][0] + (parts[1] ? parts[1][0] : "")).toUpperCase();
  document.querySelectorAll(".patient-avatar, .patient-avatar-big").forEach(el => {
    el.textContent = initials;
  });
  const bigAvatar = document.getElementById("pat-avatar");
  if (bigAvatar) bigAvatar.textContent = initials;
}

async function savePatient() {
  const info = {
    name:      document.getElementById("pat-name")?.value,
    age:       document.getElementById("pat-age")?.value,
    gender:    document.getElementById("pat-gender")?.value,
    diagnosis: document.getElementById("pat-diagnosis")?.value,
    physician: document.getElementById("pat-physician")?.value,
    ward:      document.getElementById("pat-ward")?.value,
    admitted:  document.getElementById("pat-admitted")?.value,
  };
  try {
    await fetch(`${API_BASE}/api/patient`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(info),
    });
    applyPatientInfo({ ...info, patient_id: document.getElementById("pat-id")?.value });
    toast("Patient info saved.", "info");
  } catch (_) {
    applyPatientInfo({ ...info, patient_id: document.getElementById("pat-id")?.value });
    toast("Saved locally (no backend).", "info");
  }
}

// ══════════════════════════════════════════════════════════════════════════
//  SENSOR STATUS
// ══════════════════════════════════════════════════════════════════════════

async function loadSensorStatus() {
  try {
    const res  = await fetch(`${API_BASE}/api/sensors/status`);
    const data = await res.json();
    applySensorStatus(data);
  } catch (_) {
    // Demo: all simulation
    applySensorStatus({ max30100: { connected: false }, ad8232: { connected: false }, ds18b20: { connected: false }, mode: "simulation" });
  }
}

function applySensorStatus(status) {
  const sensors = { max30100: "sc-max30100-dot", ad8232: "sc-ad8232-dot", ds18b20: "sc-ds18b20-dot" };
  Object.entries(sensors).forEach(([key, dotId]) => {
    const dot = document.getElementById(dotId);
    if (!dot) return;
    const s = status[key] || {};
    if (s.connected) { dot.className = "sc-status-dot connected"; }
    else             { dot.className = "sc-status-dot simulation"; }
  });
  const modeEl = document.getElementById("si-mode");
  if (modeEl) modeEl.textContent = (status.mode || "simulation").toUpperCase();
}

// ══════════════════════════════════════════════════════════════════════════
//  MONITORING TOGGLE
// ══════════════════════════════════════════════════════════════════════════

async function toggleMonitoring() {
  const active = state.monitoring;
  const endpoint = active ? "stop" : "start";
  try {
    await fetch(`${API_BASE}/api/monitoring/${endpoint}`, { method: "POST" });
  } catch (_) {}
  state.monitoring = !active;
  const btn    = document.getElementById("monitor-btn");
  const label  = document.getElementById("monitor-label");
  const icon   = btn.querySelector(".btn-monitor-icon");
  if (state.monitoring) {
    label.textContent = "Stop";
    icon.textContent  = "⏸";
    if (_demoInterval === null) startDemoMode();
  } else {
    label.textContent = "Start";
    icon.textContent  = "▶";
  }
}

// ══════════════════════════════════════════════════════════════════════════
//  EXPORT CSV
// ══════════════════════════════════════════════════════════════════════════

async function exportCSV() {
  try {
    const res  = await fetch(`${API_BASE}/api/export/csv?hours=24`);
    const blob = await res.blob();
    const url  = URL.createObjectURL(blob);
    const a    = document.createElement("a");
    a.href     = url;
    a.download = `vitals_${new Date().toISOString().slice(0,10)}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  } catch (_) {
    // Fallback: build CSV from memory
    const rows = [["timestamp","heart_rate","spo2","temperature","hrv","sys_bp","dia_bp","respiration"]];
    const n    = state.history.ts.length;
    for (let i = 0; i < n; i++) {
      rows.push([
        state.history.ts[i], state.history.hr[i], state.history.spo2[i],
        state.history.temp[i], state.history.hrv[i], state.history.sys[i],
        state.history.dia[i], state.history.resp[i],
      ]);
    }
    const csv  = rows.map(r => r.join(",")).join("\n");
    const blob = new Blob([csv], { type: "text/csv" });
    const url  = URL.createObjectURL(blob);
    const a    = document.createElement("a");
    a.href     = url;
    a.download = `vitals_${new Date().toISOString().slice(0,10)}.csv`;
    a.click();
    URL.revokeObjectURL(url);
    toast("CSV exported from memory.", "info");
  }
}

// ══════════════════════════════════════════════════════════════════════════
//  VIEWS
// ══════════════════════════════════════════════════════════════════════════

function showView(name) {
  document.querySelectorAll(".view").forEach(v => v.classList.remove("active"));
  document.querySelectorAll(".nav-item").forEach(n => n.classList.remove("active"));

  const view = document.getElementById(`view-${name}`);
  if (view) view.classList.add("active");
  const navItem = document.querySelector(`[data-view="${name}"]`);
  if (navItem) navItem.classList.add("active");

  if (name === "trends") updateTrendCharts();
  if (name === "sensors") loadSensorStatus();
  if (name === "alerts")  { updateAlertBadge(); renderAlerts(); }
}

// ══════════════════════════════════════════════════════════════════════════
//  UI HELPERS
// ══════════════════════════════════════════════════════════════════════════

function setConnectionStatus(status) {
  const dot  = document.querySelector(".conn-dot");
  const text = document.querySelector(".conn-text");
  const map  = {
    connected: { dot: "connected", text: "Live" },
    error:     { dot: "error",     text: "Offline" },
    demo:      { dot: "connected", text: "Demo Mode" },
  };
  const s = map[status] || map.error;
  if (dot)  dot.className  = `conn-dot ${s.dot}`;
  if (text) text.textContent = s.text;
}

function startClock() {
  function tick() {
    // timestamp is already updated via WebSocket; update just the wall clock for display
    // This keeps the header clock ticking when no data is coming
  }
  setInterval(tick, 1000);
}

function startUptimeCounter() {
  setInterval(() => {
    const elapsed = Math.floor((Date.now() - state.startTime) / 1000);
    const h = String(Math.floor(elapsed / 3600)).padStart(2, "0");
    const m = String(Math.floor((elapsed % 3600) / 60)).padStart(2, "0");
    const s = String(elapsed % 60).padStart(2, "0");
    const el = document.getElementById("si-uptime");
    if (el) el.textContent = `${h}:${m}:${s}`;
  }, 1000);
}

// Respiration dots animation (synced to resp rate)
let _respDotIndex = 0;
function startRespDots() {
  const container = document.getElementById("resp-dots");
  if (!container) return;

  // Build 12 dots
  for (let i = 0; i < 12; i++) {
    const d = document.createElement("div");
    d.className = "resp-dot";
    container.appendChild(d);
  }

  setInterval(() => {
    const dots = container.querySelectorAll(".resp-dot");
    dots.forEach(d => d.classList.remove("active"));
    dots[_respDotIndex % dots.length].classList.add("active");
    _respDotIndex++;
  }, 1000);
}

// Stats row for trends view
async function loadStats() {
  try {
    const res  = await fetch(`${API_BASE}/api/vitals/stats?hours=${state.trendRange}`);
    const data = await res.json();
    renderStats(data);
  } catch (_) {}
}

function renderStats(s) {
  const row = document.getElementById("stats-row");
  if (!row) return;
  const items = [
    { label: "AVG HR",   value: s.hr_avg   ? `${s.hr_avg.toFixed(0)} bpm`  : "--" },
    { label: "AVG SpO₂", value: s.spo2_avg ? `${s.spo2_avg.toFixed(1)}%`   : "--" },
    { label: "AVG TEMP", value: s.temp_avg ? `${s.temp_avg.toFixed(1)}°C`  : "--" },
    { label: "AVG SBP",  value: s.sys_avg  ? `${s.sys_avg.toFixed(0)} mmHg`: "--" },
    { label: "AVG RESP", value: s.resp_avg ? `${s.resp_avg.toFixed(0)}/min` : "--" },
    { label: "READINGS", value: s.count || "--" },
  ];
  row.innerHTML = items.map(i => `
    <div class="stat-chip">
      <span class="stat-chip-label">${i.label}</span>
      <span class="stat-chip-value">${i.value}</span>
    </div>`).join("");
}

// Toast notifications
function toast(message, type = "info") {
  const container = document.getElementById("toast-container");
  if (!container) return;
  const t = document.createElement("div");
  t.className = `toast ${type}`;
  t.textContent = message;
  container.appendChild(t);
  setTimeout(() => { t.style.opacity = "0"; t.style.transition = "opacity 0.4s"; }, 3500);
  setTimeout(() => t.remove(), 4000);
}

// HTML escape
function escHtml(str) {
  return String(str).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");
}

// Hex → rgba
function hexToRgba(hex, alpha) {
  const r = parseInt(hex.slice(1,3),16);
  const g = parseInt(hex.slice(3,5),16);
  const b = parseInt(hex.slice(5,7),16);
  return `rgba(${r},${g},${b},${alpha})`;
}
