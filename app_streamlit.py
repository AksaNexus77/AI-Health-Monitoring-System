"""
AI-HMS Streamlit dashboard

Read-only view of the Flask backend's SQLite store. Points at the v2 schema
(`data/ai_hms.db` -> `vitals_readings`) with an automatic fallback to the legacy
`data/vitals.db` (`vitals` table) so it works with either deployment.

Run:  streamlit run app_streamlit.py
"""

import contextlib
import os
import sqlite3
from datetime import UTC, datetime, timedelta

import pandas as pd
import streamlit as st

BASE = os.path.dirname(os.path.abspath(__file__))

# Candidates: (path, table, is_v2_schema)
DB_CANDIDATES = [
    (os.path.join(BASE, "data", "ai_hms.db"), "vitals_readings", True),
    (os.path.join(BASE, "data", "vitals.db"), "vitals", False),
]

st.set_page_config(page_title="AI-HMS · Streamlit Dashboard", page_icon="🩺", layout="wide")


def _detect_source():
    for path, table, is_v2 in DB_CANDIDATES:
        if not os.path.exists(path):
            continue
        try:
            conn = sqlite3.connect(path)
            has = conn.execute(
                "SELECT count(*) FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone()[0]
            conn.close()
            if has:
                return path, table, is_v2
        except Exception:
            continue
    return None, None, False


def _connect(path):
    return sqlite3.connect(path)


@st.cache_data(ttl=5)
def load_recent(hours: int = 24, limit: int = 500) -> tuple[pd.DataFrame, dict]:
    path, table, is_v2 = _detect_source()
    if path is None:
        return pd.DataFrame(), {}
    since = (datetime.now(UTC) - timedelta(hours=hours)).replace(tzinfo=None)
    since_str = since.strftime("%Y-%m-%d %H:%M:%S")
    try:
        conn = _connect(path)
        if is_v2:
            # v2 schema
            rows = conn.execute(
                f"""
                SELECT timestamp, patient_id, heart_rate, spo2, temperature,
                       systolic_bp, diastolic_bp, respiration_rate, risk_level, risk_score, hrv,
                       confidence, model_version
                FROM {table}
                WHERE timestamp >= ?
                ORDER BY timestamp DESC
                LIMIT ?
                """,
                (since_str, limit),
            ).fetchall()
            cols = ["timestamp", "patient_id", "heart_rate", "spo2", "temperature",
                    "sys_bp", "dia_bp", "respiration", "risk_level", "risk_score", "hrv",
                    "confidence", "model_version"]
        else:
            # legacy schema
            rows = conn.execute(
                f"""
                SELECT timestamp, patient_id, heart_rate, spo2, temperature,
                       sys_bp, dia_bp, respiration, risk_level, risk_score, hrv
                FROM {table}
                WHERE timestamp >= ?
                ORDER BY timestamp DESC
                LIMIT ?
                """,
                (since_str, limit),
            ).fetchall()
            cols = ["timestamp", "patient_id", "heart_rate", "spo2", "temperature",
                    "sys_bp", "dia_bp", "respiration", "risk_level", "risk_score", "hrv"]
        conn.close()
    except Exception as exc:
        return pd.DataFrame(), {"error": str(exc)}

    df = pd.DataFrame(rows, columns=cols)
    if not df.empty:
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        df = df.sort_values("timestamp").reset_index(drop=True)
    meta = {"source": path, "table": table, "rows": len(df)}
    return df, meta


def _risk_color(level: str) -> str:
    return {"critical": "#ef4444", "warning": "#f59e0b"}.get(level, "#22c55e")


def main():
    st.title("🩺 AI-HMS · Streamlit Dashboard")
    st.caption("Live vitals, ML risk classification and trends from the local sensor pipeline.")

    path, table, is_v2 = _detect_source()
    if path is None:
        st.error("No database found. Expected `data/ai_hms.db` (v2) or `data/vitals.db` (legacy).")
        return

    with st.sidebar:
        st.header("Settings")
        hours = st.slider("Lookback (hours)", 1, 72, 24)
        limit = st.slider("Max rows", 50, 2000, 300, step=50)
        # Auto-refresh is handled by the 5s cache TTL in load_recent().

    df, meta = load_recent(hours=hours, limit=limit)

    st.caption(f"Source: `{os.path.basename(meta.get('source', ''))}` · table `{meta.get('table', '?')}` · rows: {meta.get('rows', 0)}")

    if "error" in meta:
        st.error(f"Failed to read database: {meta['error']}")
        return

    if df.empty:
        st.warning("No readings in the selected window. Start monitoring in the Flask backend.")
        return

    latest = df.iloc[-1]
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Heart rate", f"{latest.heart_rate:.0f} bpm")
    c2.metric("SpO₂", f"{latest.spo2:.1f} %")
    c3.metric("Temperature", f"{latest.temperature:.2f} °C")
    c4.metric("Systolic BP", f"{latest.sys_bp:.0f} mmHg")
    c5.metric("Respiration", f"{latest.respiration:.1f} /min")

    risk = str(latest.risk_level)
    st.markdown(
        f"**Risk:** `{risk.upper()}`  ·  score `{float(latest.risk_score):.3f}`  ·  "
        f"patient `{latest.patient_id}`  ·  {latest.timestamp:%H:%M:%S}"
    )

    # Single-patient history for trends
    left, right = st.columns(2)
    with left:
        st.subheader("Trend · Heart rate / SpO₂")
        try:
            st.line_chart(df.set_index("timestamp")[["heart_rate", "spo2"]])
        except Exception:
            st.dataframe(df.tail(50))
    with right:
        st.subheader("Trend · Temperature / Systolic BP")
        try:
            st.line_chart(df.set_index("timestamp")[["temperature", "sys_bp"]])
        except Exception:
            st.dataframe(df.tail(50))

    st.subheader("Risk score over time")
    with contextlib.suppress(Exception):
        st.line_chart(df.set_index("timestamp")["risk_score"])

    with st.expander("Recent readings", expanded=False):
        st.dataframe(df, width="stretch")

    st.caption(f"Patient: {latest.patient_id}")


if __name__ == "__main__":
    main()