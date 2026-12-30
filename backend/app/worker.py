import logging
import socket
import time

import redis
from celery import Celery
from celery.signals import heartbeat_sent, setup_logging, worker_shutting_down

from app.common.config import get_settings
from app.common.logging import configure_logging
from app.common.redis import get_redis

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


_HEARTBEAT = "worker-alive:"
_last_beat = 0.0


@heartbeat_sent.connect
def _record_heartbeat(**_: object) -> None:
    """Sent by the loop that consumes jobs, so it stops if that loop stops."""
    global _last_beat
    if time.monotonic() - _last_beat < 15:
        return
    _last_beat = time.monotonic()
    try:
        get_redis().set(_HEARTBEAT + socket.gethostname(), "1", ex=90)
    except redis.RedisError:
        logging.getLogger(__name__).warning("could not record worker heartbeat")


@worker_shutting_down.connect
def _forget_heartbeat(**_: object) -> None:
    try:
        get_redis().delete(_HEARTBEAT + socket.gethostname())
    except redis.RedisError:
        logging.getLogger(__name__).warning("could not clear worker heartbeat")


def alive_workers() -> list[str]:
    return [str(key).removeprefix(_HEARTBEAT) for key in get_redis().scan_iter(match=_HEARTBEAT + "*")]
