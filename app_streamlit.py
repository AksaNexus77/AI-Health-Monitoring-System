"""
AI-HMS Streamlit dashboard

Read-only view of the Flask backend's SQLite store (data/vitals.db).
No backend required: the Flask app writes every reading, and this app
streams them as they arrive.
"""

import os
import sqlite3
from datetime import datetime, timedelta

import pandas as pd
import streamlit as st

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "vitals.db")

st.set_page_config(page_title="AI-HMS · Streamlit Dashboard", page_icon="🩺", layout="wide")


@st.cache_data(ttl=5)
def load_recent(hours: int = 1, limit: int = 200) -> pd.DataFrame:
    if not os.path.exists(DB_PATH):
        return pd.DataFrame()
    conn = sqlite3.connect(DB_PATH)
    try:
        since = (datetime.utcnow() - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S.%f")
        rows = conn.execute(
            """
            SELECT timestamp, patient_id, heart_rate, spo2, temperature,
                   sys_bp, dia_bp, respiration, risk_level, risk_score, hrv
            FROM vitals
            WHERE timestamp >= ?
            ORDER BY timestamp DESC
            LIMIT ?
            """,
            (since, limit),
        ).fetchall()
        cols = ["timestamp", "patient_id", "heart_rate", "spo2", "temperature",
                "sys_bp", "dia_bp", "respiration", "risk_level", "risk_score", "hrv"]
        df = pd.DataFrame(rows, columns=cols)
    finally:
        conn.close()
    if not df.empty:
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        df = df.sort_values("timestamp").reset_index(drop=True)
    return df


def load_patient() -> dict:
    if not os.path.exists(DB_PATH):
        return {}
    conn = sqlite3.connect(DB_PATH)
    try:
        rows = conn.execute("SELECT key, value FROM patient_info").fetchall()
    finally:
        conn.close()
    return dict(rows)


def risk_color(level: str) -> str:
    return {"critical": "#ef4444", "warning": "#f59e0b"}.get(level, "#22c55e")


def main():
    st.title("🩺 AI-HMS · Streamlit Dashboard")
    st.caption("Live vitals, ML risk classification and trends from the local sensor pipeline.")

    if not os.path.exists(DB_PATH):
        st.error(
            f"No database found at `{DB_PATH}`. Start the Flask backend (`python app.py`) "
            "so it writes vitals, then reload this page."
        )
        return

    patient = load_patient()
    hours = st.sidebar.slider("Lookback (hours)", 1, 24, 1)
    limit = st.sidebar.slider("Max rows", 50, 2000, 300, step=50)
    refresh = st.sidebar.checkbox("Auto-refresh every 5s", value=True)

    df = load_recent(hours=hours, limit=limit)

    if df.empty:
        st.warning("No readings yet in the selected window. Start monitoring in the Flask backend.")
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
        f"**Risk:** `{risk.upper()}`  ·  score `{float(latest.risk_score):.3f}`  "
        f"·  patient `{latest.patient_id}`  ·  {latest.timestamp:%H:%M:%S}"
    )

    left, right = st.columns(2)
    with left:
        st.subheader("Trend · Heart rate / SpO₂")
        st.line_chart(df.set_index("timestamp")[["heart_rate", "spo2"]])
    with right:
        st.subheader("Trend · Temperature / Systolic BP")
        st.line_chart(df.set_index("timestamp")[["temperature", "sys_bp"]])

    st.subheader("Risk levels over time")
    st.bar_chart(df.set_index("timestamp")["risk_score"])

    with st.expander("Recent readings", expanded=False):
        st.dataframe(df, use_container_width=True)

    st.caption(f"Patient: {patient.get('name', '—')} · {patient.get('age', '—')} · "
               f"{patient.get('physician', '—')} · {patient.get('ward', '—')}")


if __name__ == "__main__":
    main()