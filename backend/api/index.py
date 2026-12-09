"""Entrypoint ASGI para despliegue serverless de FastAPI en Vercel."""

from app.main import app

__all__ = ["app"]
