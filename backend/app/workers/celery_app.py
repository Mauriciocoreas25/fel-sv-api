from celery import Celery

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "felsv_workers",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    timezone="America/El_Salvador",
    enable_utc=True,
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    broker_connection_timeout=1.0,
    broker_connection_retry=False,
    broker_connection_retry_on_startup=False,
    broker_connection_max_retries=0,
    broker_transport_options={
        "socket_connect_timeout": 1.0,
        "socket_timeout": 1.0,
        "retry_on_timeout": False,
    },
    beat_schedule={
        "process-pending-contingencies-every-60s": {
            "task": "app.workers.tasks.process_pending_contingencies",
            "schedule": 60.0,
        }
    },
)
