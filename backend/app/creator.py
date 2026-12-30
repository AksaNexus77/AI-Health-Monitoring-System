"""Flask app factory for AI-HMS v2.

Builds a stateless, horizontally-scalable app with:
- SQLAlchemy (Postgres or SQLite via DATABASE_URL)
- JWT auth / RBAC (app.auth, app.security)
- Versioned API under /api/v1 and backward-compatible /api aliases
- Health/readiness/live probes, /metrics, OpenAPI docs at /api/docs
- Consistent error shape: { error: { code, message, details } }
"""

from __future__ import annotations

import importlib
import logging
import os

from flask import Flask, jsonify

from . import db, security
from .config import get_config

# Resource name -> module path. Each module exposes a Blueprint ``bp`` scoped
# to /api/v1/<resource>.
_BLUEPRINTS: dict[str, str] = {
    "auth": "routes.auth",
    "patients": "routes.patients",
    "sessions": "routes.sessions",
    "vitals": "routes.vitals",
    "alerts": "routes.alerts",
    "alert_rules": "routes.alert_rules",
    "export": "routes.export",
    "model": "routes.model",
    "cloud": "routes.cloud",
    "audit": "routes.audit",
}


def _configure_logging(level: str) -> None:
    try:
        import structlog

        structlog.configure(
            processors=[
                structlog.processors.add_log_level,
                structlog.processors.TimeStamper(fmt="iso"),
                structlog.processors.JSONRenderer(),
            ]
        )
        logging.basicConfig(level=level, format="%(message)s")
    except Exception:  # pragma: no cover - structlog optional
        logging.basicConfig(level=level)


def _register_cors(app: Flask) -> None:
    try:
        from flask_cors import CORS

        origins = os.environ.get("CORS_ORIGINS", "*")
        CORS(app, resources={r"/api/*": {"origins": origins}}, supports_credentials=True)
    except Exception:  # pragma: no cover
        pass


def _register_rate_limiting(app: Flask) -> None:
    try:
        from flask_limiter import Limiter
        from flask_limiter.util import get_remote_address

        default = os.environ.get("RATELIMIT_DEFAULT", "300/hour")
        limiter = Limiter(
            get_remote_address,
            app=app,
            default_limits=[default],
        )
        app.extensions["limiter"] = limiter
    except Exception as exc:  # pragma: no cover
        logging.getLogger("AI-HMS").warning("Rate limiting disabled: %s", exc)
        app.extensions["limiter"] = None


def _register_blueprints(app: Flask) -> None:
    """Register each blueprint once under /api/v1 and again under /api (alias)."""
    for name, modname in _BLUEPRINTS.items():
        full_modname = f"backend.{modname}"
        mod = importlib.import_module(full_modname)
        bp = mod.bp
        prefix = bp.url_prefix or ""
        if prefix.startswith("/api/v1"):
            v1_prefix = prefix
            legacy_prefix = prefix.replace("/api/v1", "/api", 1)
        else:
            v1_prefix = f"/api/v1{prefix}"
            legacy_prefix = f"/api{prefix}"
        bp.name = f"v1_{name}"
        app.register_blueprint(bp, url_prefix=v1_prefix)

        # Legacy aliases: mirror each v1 rule under /api<resource> to the same view.
        for rule in list(app.url_map.iter_rules()):
            if rule.endpoint.startswith(f"v1_{name}.") and v1_prefix in (rule.rule or ""):
                legacy_rule = rule.rule.replace(v1_prefix, legacy_prefix, 1)
                app.add_url_rule(
                    legacy_rule,
                    endpoint=f"api_{name}.{rule.endpoint.split('.', 1)[-1]}",
                    view_func=app.view_functions[rule.endpoint],
                    methods=sorted(m for m in (rule.methods or {"GET"}) if m != "HEAD"),
                    defaults=rule.defaults,
                    strict_slashes=rule.strict_slashes,
                )


def _register_frontend(app: Flask) -> None:
    """Serve the vanilla-JS SPA from the repo's frontend/ directory."""
    import os
    from pathlib import Path

    from flask import send_from_directory

    candidates = [
        Path(os.environ["FRONTEND_DIR"]) if os.environ.get("FRONTEND_DIR") else None,
        Path(__file__).resolve().parents[3] / "frontend",
        Path(__file__).resolve().parents[2] / "frontend",
    ]
    root = next((p for p in candidates if p and (p / "index.html").exists()), None)
    if root is None:  # pragma: no cover
        return

    @app.get("/")
    def _spa_index():
        return send_from_directory(root, "index.html")

    @app.get("/styles.css")
    def _spa_css():
        return send_from_directory(root, "styles.css")

    @app.get("/src/<path:path>")
    def _spa_assets(path: str):
        return send_from_directory(root / "src", path)


def _register_health(app: Flask) -> None:
    @app.get("/health")
    def health():
        return jsonify({"status": "online", "version": "2.0.0"})

    @app.get("/live")
    def live():
        return jsonify({"status": "live"})

    @app.get("/ready")
    def ready():
        try:
            engine = db.get_engine()
            with engine.connect() as conn:
                conn.exec_driver_sql("SELECT 1")
            return jsonify({"status": "ready", "database": "ok"}), 200
        except Exception as exc:  # pragma: no cover - infra dependent
            return jsonify({"status": "not_ready", "database": str(exc)}), 503


def _register_metrics(app: Flask) -> None:
    try:
        from prometheus_flask_exporter import PrometheusMetrics

        PrometheusMetrics(app, app_name="ai-hms")
    except Exception:  # pragma: no cover
        pass


def _register_docs(app: Flask) -> None:
    try:
        from .openapi import init_docs

        init_docs(app)
    except Exception as exc:  # pragma: no cover
        logging.getLogger("AI-HMS").warning("OpenAPI docs disabled: %s", exc)


def _deprecation(resp):
    resp.headers["Deprecation"] = "true"
    resp.headers["Sunset"] = "Wed, 31 Dec 2026 23:59:59 GMT"
    resp.headers["Link"] = '</api/v1>; rel="successor-version"'
    return resp


def _register_aliases(app: Flask) -> None:
    """Legacy top-level endpoints kept for backward compatibility.

    Most resource endpoints are already registered under /api via blueprint
    aliases. These add the few legacy paths that had no v1 equivalent or that
    must return the old payload shape.
    """

    @app.get("/api/health")
    def legacy_health():
        resp = jsonify({"status": "online", "version": "2.0.0", "legacy": True})
        return _deprecation(resp)

    @app.get("/api/patient")
    def legacy_patient():
        """Legacy single-patient info (first accessible patient)."""
        from ..models import Patient

        user = security.get_current_user()
        if user is None:
            return jsonify({"error": {"code": "auth_required", "message": "Authentication required.", "details": {}}}), 401
        session = db.get_session()
        patient = session.query(Patient).order_by(Patient.patient_code).first()
        if patient is None:
            return jsonify({"message": "No data yet."}), 404
        resp = jsonify(
            {
                "patient_id": patient.patient_code,
                "name": patient.name,
                "age": patient.age,
                "gender": patient.gender,
                "diagnosis": patient.diagnosis,
                "physician": patient.physician,
                "ward": patient.ward,
            }
        )
        return _deprecation(resp)


def create_app(config_overrides: dict | None = None) -> Flask:
    cfg = get_config()
    if config_overrides:
        for key, value in config_overrides.items():
            if hasattr(cfg, key):
                setattr(cfg, key, value)

    app = Flask(__name__, static_folder=None)
    app.config["SECRET_KEY"] = cfg.auth.jwt_secret
    app.config["JSON_SORT_KEYS"] = False

    _configure_logging(cfg.log_level)
    _register_cors(app)
    _register_rate_limiting(app)

    # Database
    db.init_engine(cfg.database)

    # Auth request hooks (JWT -> g.current_user)
    security.init_app(app)

    _register_blueprints(app)
    _register_frontend(app)
    _register_health(app)
    _register_metrics(app)
    _register_docs(app)
    _register_aliases(app)

    # Consistent error shape.
    @app.errorhandler(404)
    def _404(e):  # noqa: ANN001
        return jsonify({"error": {"code": "not_found", "message": "Resource not found.", "details": {}}}), 404

    @app.errorhandler(405)
    def _405(e):  # noqa: ANN001
        return jsonify({"error": {"code": "method_not_allowed", "message": "Method not allowed.", "details": {}}}), 405

    @app.errorhandler(500)
    def _500(e):  # noqa: ANN001
        return jsonify({"error": {"code": "internal_error", "message": "Internal server error.", "details": {}}}), 500

    return app