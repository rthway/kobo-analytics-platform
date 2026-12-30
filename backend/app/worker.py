from celery import Celery
from celery.signals import setup_logging

from app.common.config import get_settings
from app.common.logging import configure_logging

settings = get_settings()
celery = Celery(
    "kobo",
    broker=settings.redis_url,
    include=["app.imports.tasks", "app.exports.tasks"],
)
celery.conf.update(
    task_always_eager=settings.celery_eager,
    task_ignore_result=True,
    task_serializer="json",
    accept_content=["json"],
    task_time_limit=3600,
    task_soft_time_limit=3300,
    worker_prefetch_multiplier=1,
    worker_max_tasks_per_child=50,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"visibility_timeout": 7200, "socket_timeout": 10, "socket_connect_timeout": 3},
    beat_schedule={
        "expire-exports": {"task": "exports.cleanup", "schedule": 900},
        "fail-stalled-imports": {"task": "imports.fail_stalled", "schedule": 900},
    },
)


@setup_logging.connect
def _logging(**_: object) -> None:
    configure_logging()
