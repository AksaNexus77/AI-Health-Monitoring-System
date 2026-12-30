# ML Pipeline

## Model contract
- **12 features**, fixed order (`backend/ml/features.py::FEATURE_FIELDS`):
  `heart_rate, spo2, temperature, hrv, respiration_rate, systolic_bp, diastolic_bp,
  pulse_pressure, mean_arterial_pressure, spo2_deficit, temp_deviation, hr_zone`
- **3 risk classes**: `normal`, `warning`, `critical`.
- Thresholds are configurable via env/DB (alert rules) and documented in
  `DEFAULT_THRESHOLDS` and `docs/HARDWARE.md`; rule-based bounds live in
  `backend/ml/model.py::RULE_BOUNDS`.

## Training
`train_model.py` supports:
- `--data file.csv` (flat feature columns or nested `vitals` JSON + `risk_level`)
- `--retrain-from-db` (from stored `vitals_readings`)
- default: synthetic data (`--n-samples`)
- `--eval` for cross-validation metrics.

Example:
```bash
alembic -c alembic.ini upgrade head
python train_model.py --eval --retrain-from-db
```

Training produces a model artifact (`models/*.joblib`) and registers a new
`model_versions` row (metrics, feature schema, classes, artifact URI, drift
baseline), becoming active. Serve inference with the loaded artifact or the
rule-based fallback when no artifact is available.

## Inference
`backend/ml/model.py::VitalSignsModel.predict(vitals)` returns:
`{risk_level, risk_score, confidence, explanations[{feature,value,contribution,reason}], model_type, model_version}`.

When XGBoost is unavailable/uncorrupted, a transparent rule-based scorer produces
the same 3 classes and a top-3 explanation list, so the API contract is stable.

## SHAP explanations
`backend/ml/explain.py::explain` uses a real `TreeExplainer` when a model and
`shap` are available; otherwise a deterministic deviation-from-baseline fallback.
Results are capped to the top 3 features and attached to readings / realtime
`vitals_update` payloads.

## Drift
`backend/ml/drift.py` computes per-feature z-scores vs the training baseline and a
population stability index (PSI) for windows. `PSI > 0.2` is moderate, `> 0.5`
severe (documented conventions). Store baselines per model version
(`model_versions.drift_baseline`) and monitor via dashboards.

## Monitoring
- Log model version + confidence per reading (audit/metrics).
- Track accuracy/F1/cv when labels are available; track drift PSI/z-scores.
- Retrain trigger: drift above threshold or scheduled cadence; keep versions
  (never overwrite) and switch active atomically.

## Tests
`tests/test_ml.py` covers feature shape/order, rule-based normal/critical,
model info, SHAP top-3, drift detection, registry, and the training script.