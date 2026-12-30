import logging
from functools import lru_cache

import redis

from app.common.config import get_settings

log = logging.getLogger(__name__)


@lru_cache
def get_redis() -> redis.Redis:
    return redis.Redis.from_url(
        get_settings().redis_url, decode_responses=True, socket_timeout=2, socket_connect_timeout=2
    )


def hit_rate_limit(key: str, limit: int, window: int = 60) -> bool:
    """Count one hit; True when over the limit. If Redis is down the request is allowed:
    Nginx and account lockout still limit abuse, and an outage must not lock everyone out."""
    try:
        r = get_redis()
        name = f"rl:{key}"
        count = r.incr(name)
        if count == 1:
            r.expire(name, window)
        return count > limit
    except redis.RedisError:
        log.warning("rate limiter unavailable")
        return False


def data_version() -> str:
    return str(get_redis().get("data-version") or "0")


def bump_data_version() -> None:
    try:
        get_redis().incr("data-version")
    except redis.RedisError:
        log.warning("could not invalidate dashboard cache; entries expire on their own")
