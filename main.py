"""Root entrypoint for Railway/gunicorn-style deployments.

Exposes the ASGI app at the project root so platforms can detect it,
e.g. uvicorn main:app --host 0.0.0.0 --port $PORT
"""

from app.main import app  # noqa: F401 — ASGI application

if __name__ == "__main__":
    import os
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
