"""
AI Vital Signs Analysis Model
XGBoost-based classifier for:
  - Anomaly detection
  - Risk level classification (Normal / Warning / Critical)
  - Feature importance reporting
  - Model training / re-training utilities
"""

import os
import json
import math
import pickle
import logging
import random
import numpy as np
from datetime import datetime
from pathlib import Path

logger = logging.getLogger("AI-HMS.MLModel")

try:
    import xgboost as xgb
    XGBOOST_AVAILABLE = True
except ImportError:
    logger.warning("XGBoost not installed. Using rule-based fallback.")
    XGBOOST_AVAILABLE = False

# xgboost's sklearn interface requires scikit-learn.
try:
    import sklearn  # noqa: F401
    SKLEARN_AVAILABLE = True
except Exception:
    SKLEARN_AVAILABLE = False


MODEL_PATH     = Path("models/vital_signs_xgb.pkl")
METADATA_PATH  = Path("models/model_metadata.json")

# ── Clinical thresholds for rule-based fallback & label generation ─────────────
THRESHOLDS = {
    "heart_rate":     {"low": 50, "high": 100,  "critical_low": 40, "critical_high": 150},
    "spo2":           {"low": 95, "high": 100,   "critical_low": 88, "critical_high": 101},
    "temperature":    {"low": 36.1, "high": 37.5,"critical_low": 35.0, "critical_high": 39.5},
    "systolic_bp":    {"low": 90,  "high": 140,  "critical_low": 70,  "critical_high": 180},
    "diastolic_bp":   {"low": 60,  "high": 90,   "critical_low": 40,  "critical_high": 120},
    "respiration":    {"low": 12,  "high": 20,   "critical_low": 8,   "critical_high": 30},
    "hrv":            {"low": 20,  "high": 80,   "critical_low": 10,  "critical_high": 100},
}

RISK_LABELS  = ["normal", "warning", "critical"]
RISK_COLORS  = {"normal": "#22c55e", "warning": "#f59e0b", "critical": "#ef4444"}


def _extract_features(vitals: dict) -> list:
    """Convert raw vitals dict into ML feature vector."""
    hr    = vitals.get("heart_rate", 72)
    spo2  = vitals.get("spo2", 98)
    temp  = vitals.get("temperature", 36.8)
    hrv   = vitals.get("hrv", 40)
    resp  = vitals.get("respiration_rate", 16)
    bp    = vitals.get("blood_pressure", {})
    sys_p = bp.get("systolic", 120)
    dia_p = bp.get("diastolic", 80)

    # Engineered features
    pulse_pressure = sys_p - dia_p
    mean_arterial  = dia_p + pulse_pressure / 3
    spo2_deficit   = 100 - spo2
    temp_deviation = abs(temp - 37.0)
    hr_zone        = 1 if hr < 60 else (2 if hr < 100 else 3)

    return [
        hr, spo2, temp, hrv, resp, sys_p, dia_p,
        pulse_pressure, mean_arterial, spo2_deficit,
        temp_deviation, hr_zone,
    ]


def _rule_based_predict(vitals: dict) -> dict:
    """Fallback when XGBoost is not available."""
    hr   = vitals.get("heart_rate", 72)
    spo2 = vitals.get("spo2", 98)
    temp = vitals.get("temperature", 36.8)
    bp   = vitals.get("blood_pressure", {})
    sys  = bp.get("systolic", 120)
    resp = vitals.get("respiration_rate", 16)

    critical = (
        hr   < THRESHOLDS["heart_rate"]["critical_low"]  or
        hr   > THRESHOLDS["heart_rate"]["critical_high"] or
        spo2 < THRESHOLDS["spo2"]["critical_low"]        or
        temp > THRESHOLDS["temperature"]["critical_high"]or
        temp < THRESHOLDS["temperature"]["critical_low"] or
        sys  > THRESHOLDS["systolic_bp"]["critical_high"]or
        sys  < THRESHOLDS["systolic_bp"]["critical_low"] or
        resp > THRESHOLDS["respiration"]["critical_high"]or
        resp < THRESHOLDS["respiration"]["critical_low"]
    )
    warning = (
        hr   < THRESHOLDS["heart_rate"]["low"]      or
        hr   > THRESHOLDS["heart_rate"]["high"]     or
        spo2 < THRESHOLDS["spo2"]["low"]            or
        temp > THRESHOLDS["temperature"]["high"]    or
        sys  > THRESHOLDS["systolic_bp"]["high"]    or
        sys  < THRESHOLDS["systolic_bp"]["low"]     or
        resp > THRESHOLDS["respiration"]["high"]    or
        resp < THRESHOLDS["respiration"]["low"]
    )

    if critical:
        risk, score = "critical", round(random.uniform(0.75, 0.99), 3)
    elif warning:
        risk, score = "warning",  round(random.uniform(0.40, 0.74), 3)
    else:
        risk, score = "normal",   round(random.uniform(0.02, 0.35), 3)

    anomalies = _detect_anomalies(vitals)

    return {
        "risk_level":     risk,
        "risk_score":     score,
        "risk_color":     RISK_COLORS[risk],
        "confidence":     round(random.uniform(0.80, 0.99), 3),
        "anomalies":      anomalies,
        "recommendations": _generate_recommendations(risk, anomalies),
        "model_type":     "rule_based",
    }


def _detect_anomalies(vitals: dict) -> list:
    anomalies = []
    hr   = vitals.get("heart_rate", 72)
    spo2 = vitals.get("spo2", 98)
    temp = vitals.get("temperature", 36.8)
    bp   = vitals.get("blood_pressure", {})
    sys  = bp.get("systolic", 120)
    resp = vitals.get("respiration_rate", 16)
    hrv  = vitals.get("hrv", 40)

    checks = [
        (hr < 60,           "Bradycardia",          "warning",  f"HR {hr:.0f} bpm < 60 bpm"),
        (hr > 100,          "Tachycardia",           "warning",  f"HR {hr:.0f} bpm > 100 bpm"),
        (hr > 150,          "Severe Tachycardia",    "critical", f"HR {hr:.0f} bpm > 150 bpm"),
        (spo2 < 95,         "Hypoxemia",             "warning",  f"SpO2 {spo2:.1f}% < 95%"),
        (spo2 < 88,         "Severe Hypoxemia",      "critical", f"SpO2 {spo2:.1f}% < 88%"),
        (temp > 37.5,       "Fever",                 "warning",  f"Temp {temp:.1f}°C > 37.5°C"),
        (temp > 39.5,       "High Fever",            "critical", f"Temp {temp:.1f}°C > 39.5°C"),
        (temp < 36.1,       "Hypothermia Risk",      "warning",  f"Temp {temp:.1f}°C < 36.1°C"),
        (sys > 140,         "Hypertension",          "warning",  f"SBP {sys:.0f} mmHg > 140"),
        (sys > 180,         "Hypertensive Crisis",   "critical", f"SBP {sys:.0f} mmHg > 180"),
        (sys < 90,          "Hypotension",           "warning",  f"SBP {sys:.0f} mmHg < 90"),
        (resp > 20,         "Tachypnea",             "warning",  f"RR {resp:.0f} > 20 /min"),
        (resp < 12,         "Bradypnea",             "warning",  f"RR {resp:.0f} < 12 /min"),
        (hrv < 20,          "Low HRV",               "warning",  f"HRV {hrv:.1f} ms < 20 ms"),
    ]

    for condition, name, severity, detail in checks:
        if condition:
            anomalies.append({"name": name, "severity": severity, "detail": detail})

    return anomalies


def _generate_recommendations(risk: str, anomalies: list) -> list:
    recs = []
    names = [a["name"] for a in anomalies]

    if "Severe Hypoxemia" in names or "Hypertensive Crisis" in names or "Severe Tachycardia" in names:
        recs.append("🚨 IMMEDIATE medical attention required. Call emergency services.")
    if "Hypoxemia" in names:
        recs.append("Administer supplemental oxygen. Reassess in 5 minutes.")
    if "Tachycardia" in names:
        recs.append("Ensure patient is resting. Monitor for sustained elevation.")
    if "Bradycardia" in names:
        recs.append("Check medication dosages. Monitor for symptoms.")
    if "Fever" in names or "High Fever" in names:
        recs.append("Antipyretic therapy. Increase fluid intake. Monitor trend.")
    if "Hypertension" in names:
        recs.append("Review antihypertensive regimen. Reduce activity level.")
    if "Hypotension" in names:
        recs.append("Increase IV fluid rate. Assess for haemorrhage or sepsis.")
    if "Low HRV" in names:
        recs.append("Elevated cardiac stress detected. Consider ECG evaluation.")
    if risk == "normal" and not recs:
        recs.append("All vitals within normal range. Continue routine monitoring.")

    return recs[:4]  # cap at 4 recommendations


# ══════════════════════════════════════════════════════════════════════════════
#  MAIN MODEL CLASS
# ══════════════════════════════════════════════════════════════════════════════

class VitalSignsAIModel:
    def __init__(self):
        self.model       = None
        self.is_trained  = False
        self.model_type  = "rule_based"
        self.feature_names = [
            "heart_rate", "spo2", "temperature", "hrv",
            "respiration_rate", "systolic_bp", "diastolic_bp",
            "pulse_pressure", "mean_arterial_pressure",
            "spo2_deficit", "temp_deviation", "hr_zone",
        ]
        self.metadata    = {}
        self._load_or_train()

    def _load_or_train(self):
        if not XGBOOST_AVAILABLE or not SKLEARN_AVAILABLE:
            logger.info("XGBoost/Sklearn not available. Using rule-based model.")
            return


        os.makedirs("models", exist_ok=True)

        if MODEL_PATH.exists():
            try:
                with open(MODEL_PATH, "rb") as f:
                    self.model = pickle.load(f)
                with open(METADATA_PATH) as f:
                    self.metadata = json.load(f)
                self.is_trained = True
                self.model_type = "xgboost"
                logger.info("XGBoost model loaded from %s", MODEL_PATH)
                return
            except Exception as e:
                logger.warning("Could not load model: %s. Training new one.", e)

        logger.info("Training new XGBoost model on synthetic data…")
        self._train_on_synthetic_data()

    def _train_on_synthetic_data(self):
        """Generate labelled synthetic vitals and train XGBoost."""
        N = 5000
        X, y = [], []

        for _ in range(N):
            label = random.choices([0, 1, 2], weights=[0.65, 0.25, 0.10])[0]

            if label == 0:      # normal
                vitals = self._gen_normal()
            elif label == 1:    # warning
                vitals = self._gen_warning()
            else:               # critical
                vitals = self._gen_critical()

            X.append(_extract_features(vitals))
            y.append(label)

        X_arr = np.array(X, dtype=np.float32)
        y_arr = np.array(y)

        model = xgb.XGBClassifier(
            n_estimators=200,
            max_depth=6,
            learning_rate=0.1,
            subsample=0.8,
            colsample_bytree=0.8,
            eval_metric="mlogloss",
            use_label_encoder=False,
            random_state=42,
        )
        model.fit(X_arr, y_arr)

        self.model      = model
        self.is_trained = True
        self.model_type = "xgboost"

        with open(MODEL_PATH, "wb") as f:
            pickle.dump(model, f)

        self.metadata = {
            "trained_at":     datetime.utcnow().isoformat(),
            "n_samples":      N,
            "n_features":     len(self.feature_names),
            "feature_names":  self.feature_names,
            "classes":        RISK_LABELS,
            "version":        "1.0.0",
        }
        with open(METADATA_PATH, "w") as f:
            json.dump(self.metadata, f, indent=2)

        logger.info("XGBoost model trained and saved.")

    # ── Synthetic data generators ────────────────────────────────────────────
    @staticmethod
    def _gen_normal():
        hr   = random.gauss(72, 8)
        spo2 = random.gauss(98, 0.5)
        temp = random.gauss(36.8, 0.2)
        sys  = random.gauss(118, 8)
        dia  = random.gauss(76, 5)
        resp = random.gauss(16, 1.5)
        hrv  = random.gauss(45, 10)
        return {"heart_rate": hr, "spo2": spo2, "temperature": temp,
                "blood_pressure": {"systolic": sys, "diastolic": dia},
                "respiration_rate": resp, "hrv": hrv}

    @staticmethod
    def _gen_warning():
        choice = random.randint(0, 4)
        v = VitalSignsAIModel._gen_normal()
        if choice == 0:   v["heart_rate"]   = random.choice([random.gauss(52, 4), random.gauss(108, 8)])
        elif choice == 1: v["spo2"]         = random.gauss(92, 1.5)
        elif choice == 2: v["temperature"]  = random.choice([random.gauss(38.0, 0.3), random.gauss(35.8, 0.2)])
        elif choice == 3: v["blood_pressure"]["systolic"] = random.gauss(148, 8)
        else:             v["respiration_rate"] = random.choice([random.gauss(10, 1), random.gauss(23, 2)])
        return v

    @staticmethod
    def _gen_critical():
        choice = random.randint(0, 4)
        v = VitalSignsAIModel._gen_normal()
        if choice == 0:   v["heart_rate"]   = random.choice([random.gauss(36, 4), random.gauss(162, 12)])
        elif choice == 1: v["spo2"]         = random.gauss(84, 2)
        elif choice == 2: v["temperature"]  = random.choice([random.gauss(40.5, 0.5), random.gauss(34.5, 0.5)])
        elif choice == 3: v["blood_pressure"]["systolic"] = random.choice([random.gauss(72, 6), random.gauss(192, 10)])
        else:             v["respiration_rate"] = random.choice([random.gauss(6, 1), random.gauss(34, 2)])
        return v

    # ── Public API ───────────────────────────────────────────────────────────
    def predict(self, vitals: dict) -> dict:
        if not XGBOOST_AVAILABLE or not self.is_trained:
            return _rule_based_predict(vitals)

        try:
            features = np.array([_extract_features(vitals)], dtype=np.float32)
            proba    = self.model.predict_proba(features)[0]
            class_id = int(np.argmax(proba))
            risk     = RISK_LABELS[class_id]
            score    = float(proba[class_id])

            anomalies = _detect_anomalies(vitals)

            return {
                "risk_level":     risk,
                "risk_score":     round(float(proba[2]), 3),   # prob of critical
                "risk_color":     RISK_COLORS[risk],
                "confidence":     round(score, 3),
                "probabilities":  {RISK_LABELS[i]: round(float(p), 3) for i, p in enumerate(proba)},
                "anomalies":      anomalies,
                "recommendations": _generate_recommendations(risk, anomalies),
                "feature_importance": self._get_top_features(),
                "model_type":     "xgboost",
            }
        except Exception as e:
            logger.error("Model predict error: %s", e, exc_info=True)
            return _rule_based_predict(vitals)

    def _get_top_features(self, top_n=5):
        if not self.is_trained or not XGBOOST_AVAILABLE:
            return {}
        scores = self.model.feature_importances_
        pairs  = sorted(zip(self.feature_names, scores), key=lambda x: x[1], reverse=True)
        return {k: round(float(v), 4) for k, v in pairs[:top_n]}

    def get_info(self) -> dict:
        return {
            "model_type":    self.model_type,
            "is_trained":    self.is_trained,
            "xgboost_available": XGBOOST_AVAILABLE,
            "risk_labels":   RISK_LABELS,
            "thresholds":    THRESHOLDS,
            "metadata":      self.metadata,
            "feature_names": self.feature_names,
        }

    def retrain(self, records: list) -> dict:
        """Retrain model on new labelled data (list of {vitals, label} dicts)."""
        if not XGBOOST_AVAILABLE:
            return {"success": False, "message": "XGBoost not available."}
        try:
            X = [_extract_features(r["vitals"]) for r in records]
            y = [RISK_LABELS.index(r["label"]) for r in records]
            self.model.fit(np.array(X, dtype=np.float32), np.array(y))
            with open(MODEL_PATH, "wb") as f:
                pickle.dump(self.model, f)
            logger.info("Model retrained on %d samples.", len(records))
            return {"success": True, "samples": len(records)}
        except Exception as e:
            logger.error("Retrain failed: %s", e)
            return {"success": False, "message": str(e)}
