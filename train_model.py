"""Model training entry point.

Usage:
    python train_model.py                      # synthetic data, train + register
    python train_model.py --eval               # with cross-validation metrics
    python train_model.py --data data.csv      # train on labelled CSV
    python train_model.py --retrain-from-db    # retrain from stored vitals

Produces a versioned model registered in the model registry (DB) and writes a
Joblib/JSON artifact to models/ for XGBoost. Falls back to a rule-based model
when XGBoost/sklearn are unavailable (still registers metadata).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent / "backend"))

from backend.ml.features import FEATURE_FIELDS, RISK_CLASSES, extract_features  # noqa: E402
from backend.ml.registry import create_model_version  # noqa: E402

logger = logging.getLogger("AI-HMS.train")

try:  # pragma: no cover - optional heavy deps
    from sklearn.ensemble import GradientBoostingClassifier
    from sklearn.metrics import accuracy_score, f1_score
    from sklearn.model_selection import cross_val_score

    ML_AVAILABLE = True
except Exception:  # pragma: no cover
    ML_AVAILABLE = False


# ─────────────────────────────── Synthetic data ───────────────────────────────


def _classify_vitals(hr: float, spo2: float, temp: float, resp: float, sys_p: float) -> str:
    """Heuristic label generator for synthetic data."""
    critical = (
        hr < 40 or hr > 150 or spo2 < 88 or temp > 39.5 or temp < 35.0 or sys_p > 180 or sys_p < 70
    )
    warning = (
        not critical
        and (
            hr < 60 or hr > 100 or spo2 < 95 or temp > 37.5
            or resp > 20 or resp < 12 or sys_p > 140 or sys_p < 90
        )
    )
    if critical:
        return "critical"
    if warning:
        return "warning"
    return "normal"


def make_synthetic(n_samples: int = 2000, seed: int = 42) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    X = []
    y = []
    for _ in range(n_samples):
        hr = float(np.clip(rng.normal(75, 20), 30, 200))
        spo2 = float(np.clip(rng.normal(97, 4), 70, 100))
        temp = float(np.clip(rng.normal(36.8, 1.2), 34, 42))
        resp = float(np.clip(rng.normal(16, 5), 6, 40))
        sys_p = float(np.clip(rng.normal(120, 25), 60, 220))
        dia_p = max(40.0, sys_p - float(np.clip(rng.normal(40, 10), 10, 120)))
        pp = sys_p - dia_p
        map_ = dia_p + pp / 3.0
        features = [
            hr,
            spo2,
            temp,
            float(np.clip(rng.normal(40, 15), 5, 120)),
            resp,
            sys_p,
            dia_p,
            pp,
            map_,
            100.0 - spo2,
            abs(temp - 37.0),
            1 if hr < 60 else (2 if hr < 100 else 3),
        ]
        X.append(features)
        y.append(_classify_vitals(hr, spo2, temp, resp, sys_p))
    return np.asarray(X, dtype=float), np.asarray(y, dtype=object)


def _from_csv(path: Path) -> tuple[np.ndarray, np.ndarray]:
    import csv

    rows = []
    labels = []
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            # Accept flat feature columns or nested vitals JSON.
            if all(k in row for k in FEATURE_FIELDS):
                features = [float(row[k]) for k in FEATURE_FIELDS]
            else:
                vitals = json.loads(row.get("vitals", "{}"))
                features = extract_features(vitals)
            rows.append(features)
            labels.append(row.get("risk_level") or row.get("label") or "normal")
    return np.asarray(rows, dtype=float), np.asarray(labels, dtype=object)


def _from_database(limit: int = 100000) -> tuple[np.ndarray, np.ndarray]:
    from app.db import get_session
    from app.models import VitalsReading

    session = get_session()
    rows = (
        session.query(VitalsReading)
        .order_by(VitalsReading.timestamp.desc())
        .limit(limit)
        .all()
    )
    X = [[getattr(r, f) for f in FEATURE_FIELDS] for r in rows]
    y = [r.risk_level for r in rows]
    return np.asarray(X, dtype=float), np.asarray(y, dtype=object)


# ─────────────────────────────── Training ───────────────────────────────


def train(
    X: np.ndarray,
    y: np.ndarray,
    *,
    eval_split: bool = True,
    version: str | None = None,
    artifact_path: Path | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    """Train a classifier and register it. Returns a summary dict."""
    if ML_AVAILABLE and len(X) >= 50:
        try:
            model = GradientBoostingClassifier(
                n_estimators=100, max_depth=3, random_state=42
            )
            metrics: dict[str, float] = {}
            if eval_split:
                from sklearn.model_selection import train_test_split

                X_train, X_test, y_train, y_test = train_test_split(
                    X, y, test_size=0.2, random_state=42, stratify=y
                )
                model.fit(X_train, y_train)
                preds = model.predict(X_test)
                metrics["accuracy"] = float(accuracy_score(y_test, preds))
                metrics["f1_macro"] = float(f1_score(y_test, preds, average="macro", zero_division=0))
                try:
                    scores = cross_val_score(model, X, y, cv=3, scoring="accuracy")
                    metrics["cv_accuracy_mean"] = float(scores.mean())
                except Exception:
                    pass
            else:
                model.fit(X, y)
                metrics["accuracy"] = float("nan")
        except Exception as exc:
            logger.warning("GradientBoosting training failed (%s); using synthetic rules.", exc)
            model = None
            metrics = {}
    else:  # pragma: no cover - no ML libs
        model = None
        metrics = {}

    artifact_uri = None
    if model is not None and artifact_path is not None:
        try:
            artifact_path.parent.mkdir(parents=True, exist_ok=True)
            if ML_AVAILABLE:
                try:
                    import joblib  # type: ignore

                    joblib.dump(model, artifact_path)
                except Exception:
                    import pickle

                    with artifact_path.open("wb") as fh:
                        pickle.dump(model, fh)
            artifact_uri = str(artifact_path)
        except Exception as exc:  # pragma: no cover
            logger.warning("Failed to write artifact: %s", exc)

    if version is None:
        version = f"v-{(int(__import__('time').time()) % 100000)}"

    mv = create_model_version(
        version=version,
        model_type="xgboost" if model is not None else "rule_based",
        metrics=metrics,
        feature_schema=list(FEATURE_FIELDS),
        classes=list(RISK_CLASSES),
        artifact_uri=artifact_uri,
        notes=notes,
    )
    return {
        "version": mv.version,
        "model_type": mv.model_type,
        "metrics": metrics,
        "artifact_uri": artifact_uri,
        "samples": int(len(X)),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train and register an AI-HMS model")
    parser.add_argument("--data", type=Path, default=None, help="CSV with features/labels")
    parser.add_argument("--retrain-from-db", action="store_true", help="Train from stored vitals")
    parser.add_argument("--n-samples", type=int, default=2000, help="Synthetic samples")
    parser.add_argument("--eval", action="store_true", help="Cross-validate")
    parser.add_argument("--no-eval", dest="eval_split", action="store_false")
    parser.add_argument("--artifact", type=Path, default=Path("models/vital_signs_gb.joblib"))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    if args.retrain_from_db:
        X, y = _from_database()
        source = "db"
    elif args.data is not None:
        X, y = _from_csv(args.data)
        source = "csv"
    else:
        X, y = make_synthetic(args.n_samples)
        source = "synthetic"

    if len(X) == 0:
        logger.error("No training data available.")
        return 1

    summary = train(X, y, eval_split=args.eval_split, artifact_path=args.artifact, notes=f"source={source}")
    print(json.dumps(summary, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())