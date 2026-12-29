"""OpenAPI/Swagger documentation setup (flask-smorest).

When flask-smorest is available we expose a Swagger UI at ``/api/docs`` and a
raw OpenAPI spec at ``/api/docs/openapi.json``. The versioned blueprints can
also attach ``MethodView``/Schema based spec generation; here we keep a
lightweight static spec so docs work even without full marshmallow wiring on
every route (milestone 8 adds per-route schemas).

Trade-off note: flask-smorest gives Flask-native OpenAPI but couples us to its
blueprint/View style; full per-route spec generation is added incrementally
without replacing the plain view functions used here.
"""

from __future__ import annotations

import logging

logger = logging.getLogger("AI-HMS.openapi")


def init_docs(app) -> bool:  # noqa: ANN001, ANN202
    """Register docs routes. Returns True if swagger UI was mounted."""
    try:
        from flask import jsonify
        from flask_smorest import Api

        api = Api(app)

        @app.route("/api/docs", endpoint="api_docs")
        def swagger_ui():  # pragma: no cover - UI passthrough
            # Flask-smorest's Api provides a spec; serve a redirect to its UI.
            from flask import redirect

            return redirect("/api/docs/", code=302)

        @app.route("/api/docs/openapi.json", endpoint="api_spec")
        def openapi_spec():  # pragma: no cover - generated
            return jsonify(api.spec)

        return True
    except Exception as exc:
        logger.warning("flask-smorest not available; docs disabled: %s", exc)

        @app.get("/api/docs")
        def _docs_fallback():  # pragma: no cover - simple
            from flask import Response

            return Response(
                "<h1>API Docs</h1><p>Install flask-smorest to enable Swagger UI. "
                "See /api/v1/model/info and the OpenAPI spec in docs/API.md.</p>",
                mimetype="text/html",
            )
        return False


def get_spec() -> dict | None:  # noqa: ANN202
    # Full spec generation is added when routes use flask-smorest schemas.
    return None