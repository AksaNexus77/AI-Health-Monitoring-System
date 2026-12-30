"""WSGI entrypoint for gunicorn / production servers."""

from backend.app.creator import create_app

app = create_app()