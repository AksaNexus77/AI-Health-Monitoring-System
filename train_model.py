#!/usr/bin/env python3
"""
AI-HMS Model Training Script
Trains and evaluates the XGBoost classifier on synthetic + real labelled data.
Usage:
  python3 train_model.py                  # train on synthetic data only
  python3 train_model.py --data data.csv  # train on real CSV data
  python3 train_model.py --eval           # train + evaluate with cross-validation
"""

import os
import json
import pickle
import argparse
import logging
import numpy as np
from datetime import datetime
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("AI-HMS Train")

try:
    import xgboost as xgb
    from sklearn.model_selection import cross_val_score, StratifiedKFold
    from sklearn.metrics import classification_report, confusion_matrix
    from sklearn.preprocessing import LabelEncoder
    ML_AVAILABLE = True
except ImportError:
    logger.error("Install dependencies: pip install xgboost scikit-learn")
    ML_AVAILABLE = False

MODEL_DIR  = Path("models")
RISK_LABELS = ["normal", "warning", "critical"]

FEATURE_NAMES = [
    "heart_rate", "spo2", "temperature", "hrv",
    "respiration_rate", "systolic_bp", "diastolic_bp",
    "pulse_pressure", "mean_arterial_pressure",
    "spo2_deficit", "temp_deviation", "hr_zone",
]


def extract_features(v: dict) -> list:
    hr   = v.get("heart_rate", 72)
    spo2 = v.get("spo2", 98)
    temp = v.get("temperature", 36.8)
    hrv  = v.get("hrv", 40)
    resp = v.get("respiration_rate", 16)
    sys  = v.get("systolic_bp", 120)
    dia  = v.get("diastolic_bp", 80)
    pp   = sys - dia
    map_ = dia + pp / 3
    return [hr, spo2, temp, hrv, resp, sys, dia, pp, map_, 100 - spo2, abs(temp - 37.0),
            1 if hr < 60 else (2 if hr < 100 else 3)]


def generate_synthetic_data(n: int = 10_000):
    import random
    import math

    def gauss(m, s): return random.gauss(m, s)
    def clamp(v, lo, hi): return max(lo, min(hi, v))

    X, y = [], []
    for _ in range(n):
        label = random.choices([0, 1, 2], weights=[0.65, 0.25, 0.10])[0]
        hr = spo2 = temp = sys = dia = resp = hrv = None

        if label == 0:   # Normal
            hr   = clamp(gauss(72, 8), 55, 95)
            spo2 = clamp(gauss(98, 0.5), 96, 100)
            temp = clamp(gauss(36.8, 0.2), 36.2, 37.4)
            sys  = clamp(gauss(118, 8), 95, 135)
            dia  = clamp(gauss(76, 5), 60, 88)
            resp = clamp(gauss(16, 1.5), 12, 20)
            hrv  = clamp(gauss(45, 10), 22, 80)
        elif label == 1: # Warning
            choice = random.randint(0, 5)
            hr   = clamp(gauss(72, 8), 55, 95)
            spo2 = clamp(gauss(98, 0.5), 96, 100)
            temp = clamp(gauss(36.8, 0.2), 36.2, 37.4)
            sys  = clamp(gauss(118, 8), 95, 135)
            dia  = clamp(gauss(76, 5), 60, 88)
            resp = clamp(gauss(16, 1.5), 12, 20)
            hrv  = clamp(gauss(45, 10), 22, 80)
            if choice == 0: hr   = clamp(gauss(52, 4), 42, 58)
            if choice == 1: hr   = clamp(gauss(110, 8), 102, 145)
            if choice == 2: spo2 = clamp(gauss(92, 1.5), 88, 95)
            if choice == 3: temp = clamp(gauss(38.2, 0.3), 37.6, 39.4)
            if choice == 4: sys  = clamp(gauss(150, 8), 141, 178)
            if choice == 5: resp = clamp(gauss(23, 2), 21, 29)
        else:            # Critical
            choice = random.randint(0, 4)
            hr   = clamp(gauss(72, 8), 55, 95)
            spo2 = clamp(gauss(98, 0.5), 96, 100)
            temp = clamp(gauss(36.8, 0.2), 36.2, 37.4)
            sys  = clamp(gauss(118, 8), 95, 135)
            dia  = clamp(gauss(76, 5), 60, 88)
            resp = clamp(gauss(16, 1.5), 12, 20)
            hrv  = clamp(gauss(45, 10), 22, 80)
            if choice == 0: hr   = clamp(gauss(35, 4), 25, 42)
            if choice == 1: hr   = clamp(gauss(165, 12), 152, 200)
            if choice == 2: spo2 = clamp(gauss(83, 2), 75, 88)
            if choice == 3: temp = clamp(gauss(40.8, 0.5), 39.6, 42.0)
            if choice == 4: sys  = clamp(gauss(192, 10), 181, 230)

        v = {
            "heart_rate": hr, "spo2": spo2, "temperature": temp,
            "systolic_bp": sys, "diastolic_bp": dia,
            "respiration_rate": resp, "hrv": hrv,
        }
        X.append(extract_features(v))
        y.append(label)

    return np.array(X, dtype=np.float32), np.array(y)


def train(X, y, args):
    logger.info("Training XGBoost classifier on %d samples…", len(X))

    model = xgb.XGBClassifier(
        n_estimators      = args.n_estimators,
        max_depth         = args.max_depth,
        learning_rate     = args.lr,
        subsample         = 0.8,
        colsample_bytree  = 0.8,
        min_child_weight  = 3,
        gamma             = 0.1,
        reg_alpha         = 0.05,
        reg_lambda        = 1.0,
        scale_pos_weight  = 1,
        eval_metric       = "mlogloss",
        use_label_encoder = False,
        random_state      = 42,
        n_jobs            = -1,
    )

    if args.eval:
        logger.info("Running 5-fold cross-validation…")
        cv  = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
        scores = cross_val_score(model, X, y, cv=cv, scoring="f1_macro")
        logger.info("Cross-val F1 (macro): %.4f ± %.4f", scores.mean(), scores.std())

        # Final train on full data
        model.fit(X, y)
        y_pred = model.predict(X)
        logger.info("\nClassification Report:\n%s", classification_report(y, y_pred, target_names=RISK_LABELS))
        cm = confusion_matrix(y, y_pred)
        logger.info("Confusion Matrix:\n%s", cm)
    else:
        model.fit(X, y)

    return model


def save_model(model, n_samples):
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    model_path = MODEL_DIR / "vital_signs_xgb.pkl"
    meta_path  = MODEL_DIR / "model_metadata.json"

    with open(model_path, "wb") as f:
        pickle.dump(model, f)

    # Feature importance
    importance = dict(zip(FEATURE_NAMES, model.feature_importances_.tolist()))

    metadata = {
        "trained_at":      datetime.utcnow().isoformat(),
        "n_samples":       n_samples,
        "n_features":      len(FEATURE_NAMES),
        "feature_names":   FEATURE_NAMES,
        "feature_importance": importance,
        "classes":         RISK_LABELS,
        "n_estimators":    int(model.n_estimators),
        "max_depth":       int(model.max_depth),
        "version":         "1.0.0",
    }

    with open(meta_path, "w") as f:
        json.dump(metadata, f, indent=2)

    logger.info("Model saved to %s", model_path)
    logger.info("Metadata saved to %s", meta_path)

    # Print top features
    top = sorted(importance.items(), key=lambda x: x[1], reverse=True)[:5]
    logger.info("Top 5 features: %s", top)


def load_real_data(csv_path: str):
    import csv
    X, y = [], []
    with open(csv_path) as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                v = {
                    "heart_rate":      float(row.get("heart_rate", 72)),
                    "spo2":            float(row.get("spo2", 98)),
                    "temperature":     float(row.get("temperature", 36.8)),
                    "systolic_bp":     float(row.get("sys_bp", 120)),
                    "diastolic_bp":    float(row.get("dia_bp", 80)),
                    "respiration_rate":float(row.get("respiration", 16)),
                    "hrv":             float(row.get("hrv", 40)),
                }
                label_str = row.get("risk_level", "normal").lower()
                label = RISK_LABELS.index(label_str) if label_str in RISK_LABELS else 0
                X.append(extract_features(v))
                y.append(label)
            except (ValueError, KeyError) as e:
                logger.warning("Skipping row: %s", e)
    logger.info("Loaded %d labelled records from %s", len(X), csv_path)
    return np.array(X, dtype=np.float32), np.array(y)


def main():
    parser = argparse.ArgumentParser(description="AI-HMS Model Trainer")
    parser.add_argument("--data",         type=str,   default=None,  help="Path to labelled CSV data")
    parser.add_argument("--n-samples",    type=int,   default=10000, help="Synthetic samples to generate")
    parser.add_argument("--n-estimators", type=int,   default=300)
    parser.add_argument("--max-depth",    type=int,   default=6)
    parser.add_argument("--lr",           type=float, default=0.05,  help="Learning rate")
    parser.add_argument("--eval",         action="store_true",       help="Run cross-validation")
    args = parser.parse_args()

    if not ML_AVAILABLE:
        return

    if args.data:
        X, y = load_real_data(args.data)
        # Augment with synthetic data
        X_syn, y_syn = generate_synthetic_data(args.n_samples // 2)
        X = np.vstack([X, X_syn])
        y = np.concatenate([y, y_syn])
        logger.info("Combined dataset: %d samples", len(X))
    else:
        X, y = generate_synthetic_data(args.n_samples)

    model = train(X, y, args)
    save_model(model, len(X))
    logger.info("Training complete.")


if __name__ == "__main__":
    main()
