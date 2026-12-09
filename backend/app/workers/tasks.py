import asyncio
import logging

import redis

from app.core.config import get_settings
from app.core.database import get_async_session_factory
from app.services.contingency_processor import process_pending_contingencies_async
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

CONTINGENCY_LOCK_KEY = "felsv:lock:process_pending_contingencies"

__all__ = ["process_pending_contingencies", "process_pending_contingencies_async"]


@celery_app.task(name="app.workers.tasks.process_pending_contingencies")
def process_pending_contingencies() -> dict[str, int]:
    """Tarea Celery con bloqueo distribuido Redis (evita carreras con múltiples workers)."""
    settings = get_settings()
    r = redis.Redis.from_url(settings.redis_url, decode_responses=True)
    lock = r.lock(CONTINGENCY_LOCK_KEY, timeout=300, blocking=False)

    if not lock.acquire(blocking=False):
        logger.info("Otro worker ya está procesando la cola de contingencias. Omitiendo ciclo.")
        return {"events_processed": 0, "dtes_transmitted": 0, "dtes_rejected": 0}

    try:
        async def _run() -> dict[str, int]:
            session_factory = get_async_session_factory()
            async with session_factory() as db:
                return await process_pending_contingencies_async(db)

        return asyncio.run(_run())
    finally:
        try:
            lock.release()
        except Exception:
            pass
