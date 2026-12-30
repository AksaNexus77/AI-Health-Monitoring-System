/**
 * Chart.js wrappers for trend charts and risk-score bars.
 *
 * Charts are created lazily and updated in place to avoid flicker. The module
 * expects Chart.js to be available globally (loaded via CDN in index.html).
 */

function getChart() {
  return window.Chart;
}

export function ensureChartJs() {
  return typeof getChart() !== "undefined";
}

function baseOptions(yLabel) {
  return {
    responsive: true,
    maintainAspectRatio: false,
    animation: false,
    plugins: { legend: { labels: { color: "#cbd5e1" } } },
    scales: {
      x: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(148,163,184,0.1)" } },
      y: {
        title: { display: true, text: yLabel, color: "#94a3b8" },
        ticks: { color: "#94a3b8" },
        grid: { color: "rgba(148,163,184,0.1)" },
      },
    },
  };
}

export function makeLineChart(canvas, labels, datasets) {
  if (!ensureChartJs()) return null;
  const existing = canvas._chart;
  if (existing) {
    existing.data.labels = labels;
    existing.data.datasets = datasets;
    existing.update();
    return existing;
  }
  const chart = new getChart()(canvas, {
    type: "line",
    data: { labels, datasets },
    options: baseOptions(datasets[0]?.label ?? ""),
  });
  canvas._chart = chart;
  return chart;
}

export function makeTrendChart(canvas, rows, keys, labelsMap) {
  // rows: array of records with timestamp and metric keys.
  const labels = rows.map((r) => {
    const t = r.timestamp ? new Date(r.timestamp) : new Date();
    return t.toLocaleTimeString();
  });
  const datasets = keys.map((k, i) => ({
    label: labelsMap?.[k] ?? k,
    data: rows.map((r) => r[k] ?? null),
    borderColor: ["#38bdf8", "#a78bfa", "#f472b6", "#fbbf24"][i % 4],
    backgroundColor: "rgba(56,189,248,0.1)",
    fill: false,
    tension: 0.3,
    pointRadius: 0,
  }));
  return makeLineChart(canvas, labels, datasets);
}

export function makeRiskScoreChart(canvas, rows) {
  const labels = rows.map((r) => (r.timestamp ? new Date(r.timestamp).toLocaleTimeString() : ""));
  const data = rows.map((r) => r.risk_score ?? 0);
  return makeLineChart(
    canvas,
    labels,
    [{ label: "risk_score", data, borderColor: "#f59e0b", backgroundColor: "rgba(245,158,11,0.1)", fill: true, tension: 0.3 }],
  );
}

export function destroyCharts(...canvases) {
  for (const c of canvases) {
    if (c?._chart) {
      c._chart.destroy();
      c._chart = null;
    }
  }
}