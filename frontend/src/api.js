/**
 * API client for AI-HMS v1 (with legacy fallbacks).
 *
 * Trade-off note: vanilla fetch wrapper (no axios) to keep the frontend
 * dependency-light and Pi-friendly; handles JWT storage, error normalization,
 * and the consistent { error: { code, message, details } } shape.
 */

const API_BASE = ""; // same origin in production behind nginx; override via window.API_BASE if needed

const TOKEN_KEY = "ai_hms_access_token";
const REFRESH_KEY = "ai_hms_refresh_token";

export class ApiError extends Error {
  constructor(code, message, details, status) {
    super(message);
    this.code = code;
    this.details = details;
    this.status = status;
  }
}

export function getAccessToken() {
  return localStorage.getItem(TOKEN_KEY);
}

function setTokens({ access_token, refresh_token }) {
  if (access_token) localStorage.setItem(TOKEN_KEY, access_token);
  if (refresh_token) localStorage.setItem(REFRESH_KEY, refresh_token);
}

export function clearTokens() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(REFRESH_KEY);
}

export function getRefreshToken() {
  return localStorage.getItem(REFRESH_KEY);
}

async function request(path, { method = "GET", body, auth = true } = {}) {
  const headers = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (auth) {
    const token = getAccessToken();
    if (token) headers["Authorization"] = `Bearer ${token}`;
  }
  const res = await fetch(`${API_BASE}${path}`, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  if (res.status === 401 && auth && path !== "/api/v1/auth/login" && path !== "/api/v1/auth/refresh") {
    // Try refresh once.
    const refreshed = await refresh();
    if (refreshed) {
      return request(path, { method, body, auth: true });
    }
    clearTokens();
    throw new ApiError("auth_required", "Authentication required.", {}, 401);
  }

  if (!res.ok) {
    let payload = {};
    try {
      payload = await res.json();
    } catch {
      /* not json */
    }
    const err = payload?.error ?? {};
    throw new ApiError(err.code ?? "http_error", err.message ?? res.statusText, err.details ?? {}, res.status);
  }

  // CSV or other binary
  const contentType = res.headers.get("Content-Type") || "";
  if (contentType.includes("text/csv")) return res.text();
  const text = await res.text();
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

async function refresh() {
  const refresh_token = getRefreshToken();
  if (!refresh_token) return false;
  try {
    const data = await request("/api/v1/auth/refresh", {
      method: "POST",
      body: { refresh_token },
      auth: false,
    });
    if (data?.access_token) {
      setTokens({ access_token: data.access_token });
      return true;
    }
    return false;
  } catch {
    clearTokens();
    return false;
  }
}

export const api = {
  async login(email, password) {
    const data = await request("/api/v1/auth/login", { method: "POST", body: { email, password }, auth: false });
    setTokens(data);
    return data.user;
  },

  async me() {
    return request("/api/v1/auth/me");
  },

  async refresh() {
    return refresh();
  },

  async logout() {
    try {
      await request("/api/v1/auth/logout", { method: "POST" });
    } catch {
      /* ignore */
    }
    clearTokens();
  },

  // Patients
  listPatients(params = {}) {
    const qs = new URLSearchParams(params).toString();
    return request(`/api/v1/patients${qs ? `?${qs}` : ""}`);
  },
  createPatient(payload) {
    return request("/api/v1/patients", { method: "POST", body: payload });
  },
  updatePatient(id, payload) {
    return request(`/api/v1/patients/${id}`, { method: "PUT", body: payload });
  },
  deletePatient(id) {
    return request(`/api/v1/patients/${id}`, { method: "DELETE" });
  },

  // Vitals
  latestVitals(patientId) {
    return request(`/api/v1/vitals/latest?patient_id=${encodeURIComponent(patientId)}`);
  },
  historyVitals(patientId, { hours = 24, limit = 200, since } = {}) {
    const qs = new URLSearchParams({ patient_id: patientId, hours, limit });
    if (since) qs.set("since", since);
    return request(`/api/v1/vitals/history?${qs.toString()}`);
  },
  recordVitals(payload) {
    return request("/api/v1/vitals", { method: "POST", body: payload });
  },

  // Alerts
  listAlerts(params = {}) {
    const qs = new URLSearchParams(params).toString();
    return request(`/api/v1/alerts${qs ? `?${qs}` : ""}`);
  },
  acknowledgeAlert(id) {
    return request(`/api/v1/alerts/${id}/acknowledge`, { method: "POST" });
  },
  dismissAlert(id) {
    return request(`/api/v1/alerts/${id}`, { method: "DELETE" });
  },
  evaluateAlertRules(payload) {
    return request("/api/v1/alerts/evaluate", { method: "POST", body: payload });
  },

  // Rules / silence
  listRules(params = {}) {
    const qs = new URLSearchParams(params).toString();
    return request(`/api/v1/alerts/rules${qs ? `?${qs}` : ""}`);
  },
  createRule(payload) {
    return request("/api/v1/alerts/rules", { method: "POST", body: payload });
  },
  createSilence(payload) {
    return request("/api/v1/alerts/silence", { method: "POST", body: payload });
  },
  listSilences(patientId) {
    const qs = patientId ? `?patient_id=${encodeURIComponent(patientId)}` : "";
    return request(`/api/v1/alerts/silence${qs}`);
  },

  // Model / cloud / audit
  modelInfo() {
    return request("/api/v1/model/info");
  },
  cloudStatus() {
    return request("/api/v1/cloud/status");
  },
  listAudit(params = {}) {
    const qs = new URLSearchParams(params).toString();
    return request(`/api/v1/audit${qs ? `?${qs}` : ""}`);
  },

  // Export
  exportCsv(patientId, hours = 24) {
    return request(`/api/v1/export/csv?patient_id=${encodeURIComponent(patientId)}&hours=${hours}`);
  },
};

export function downloadCsv(patientId, hours = 24) {
  const csv = api.exportCsv(patientId, hours);
  const blob = new Blob([csv], { type: "text/csv" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `vitals_${patientId}_${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}