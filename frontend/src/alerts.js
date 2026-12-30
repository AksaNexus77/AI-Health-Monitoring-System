/**
 * Alerts panel: render active alerts, acknowledge, dismiss, and open silence
 * dialogs. Wired to the REST API and WebSocket alerts.
 */

import { api } from "./api.js";
import { el, riskBadge, formatTime, toast } from "./ui.js";

function alertCard(alert) {
  const card = el("div", {
    class: "alert-card",
    "data-severity": alert.severity,
    role: "listitem",
  });
  const header = el("div", { class: "alert-header" }, [riskBadge(alert.severity), el("strong", { text: alert.title })]);
  const meta = el("div", { class: "alert-meta" }, [
    el("span", { text: `Patient ${alert.patient_id}` }),
    el("span", { text: `· ${formatTime(alert.fired_at)}` }),
  ]);
  const msg = el("p", { class: "alert-message", text: alert.message });

  const actions = el("div", { class: "alert-actions" });
  if (!alert.acknowledged_at) {
    actions.append(
      el("button", {
        class: "btn small",
        text: "Acknowledge",
        onClick: async () => {
          try {
            await api.acknowledgeAlert(alert.id);
            toast("Alert acknowledged", "success");
            load();
          } catch (e) {
            toast(`Failed: ${e.message}`, "critical");
          }
        },
      }),
    );
  }
  actions.append(
    el("button", {
      class: "btn small ghost",
      text: "Dismiss",
      onClick: async () => {
        try {
          await api.dismissAlert(alert.id);
          load();
        } catch (e) {
          toast(`Failed: ${e.message}`, "critical");
        }
      },
    }),
  );

  card.append(header, meta, msg, actions);
  return card;
}

let listEl = null;

export function initAlertsPanel(container) {
  listEl = el("div", { class: "alert-list", role: "list", id: "alert-list" });
  const header = el("div", { class: "panel-header" }, [
    el("h2", { text: "Alerts" }),
    el("div", { class: "panel-actions" }, [
      el("button", {
        class: "btn small",
        text: "Silence…",
        onClick: () => openSilenceDialog(),
      }),
      el("button", {
        class: "btn small ghost",
        text: "Refresh",
        onClick: () => load(),
      }),
    ]),
  ]);
  container.append(header, listEl);
  load();
  return { refresh: load };
}

async function load() {
  if (!listEl) return;
  try {
    const data = await api.listAlerts({ status: "open", limit: 50 });
    const alerts = data.alerts ?? [];
    listEl.replaceChildren();
    if (!alerts.length) {
      listEl.append(el("div", { class: "empty", text: "No open alerts." }));
      return;
    }
    alerts.forEach((a) => listEl.append(alertCard(a)));
  } catch (e) {
    listEl.replaceChildren(el("div", { class: "empty", text: `Failed to load alerts: ${e.message}` }));
  }
}

export function addAlertToPanel(alert) {
  if (!listEl) return;
  const empty = listEl.querySelector(".empty");
  if (empty) listEl.replaceChildren();
  // Prepend most recent.
  listEl.prepend(alertCard(alert));
  // Cap the panel to 50 items.
  while (listEl.children.length > 50) listEl.lastElementChild.remove();
  toast(`${alert.severity.toUpperCase()}: ${alert.title}`, alert.severity === "critical" ? "critical" : "warning");
}

function openSilenceDialog() {
  // Simple prompt-based dialog for brevity; a real app would use a modal form.
  const patientId = window.__AIHMS_selected_patient ?? "";
  const starts = prompt("Silence starts (ISO 8601, e.g. 2026-01-01T00:00:00Z):", new Date().toISOString());
  if (!starts) return;
  const ends = prompt("Silence ends (ISO 8601):", new Date(Date.now() + 3600_000).toISOString());
  if (!ends) return;
  api
    .createSilence({ patient_id: patientId || null, starts_at: starts, ends_at: ends, reason: "maintenance" })
    .then(() => {
      toast("Silence window created", "success");
      load();
    })
    .catch((e) => toast(`Failed to create silence: ${e.message}`, "critical"));
}

export { load as reloadAlerts };