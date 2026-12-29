"""Shared blueprint construction helpers.

Each route module exposes ``make_blueprint()`` returning a configured
Blueprint. The app factory calls it twice (once per prefix) so the same views
serve ``/api/v1/...`` and ``/api/...`` without endpoint collisions.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable

BlueprintBuilder = Callable[[], object]


def build_blueprints(modnames: dict[str, str]) -> dict[str, BlueprintBuilder]:
    """Import modules by dotted path and return their ``make_blueprint`` callable.

    ``modnames`` maps a logical name to a module path like
    ``backend.routes.patients``.
    """
    builders: dict[str, Callable] = {}
    for name, modname in modnames.items():
        mod = importlib.import_module(modname)
        builders[name] = mod.make_blueprint
    return builders