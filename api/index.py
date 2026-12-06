"""Vercel FastAPI entrypoint: exposes the existing app for the Python runtime.

Vercel looks for an ASGI `app` in this module. All real code lives in
app.main; nothing is duplicated here.
"""

from app.main import app  # noqa: F401 — ASGI application
