"""Redis-backed conversation cache, session cache and rate limiter."""

from __future__ import annotations

from redis.asyncio import Redis

from llm_obs_shared.logging import get_logger

logger = get_logger(__name__)


class RateLimiter:
    """Fixed-window rate limiter keyed by user id (or client IP fallback)."""

    def __init__(self, redis: Redis, *, limit: int, window_s: int, enabled: bool = True) -> None:
        self._redis = redis
        self._limit = limit
        self._window = window_s
        self._enabled = enabled

    async def check(self, identity: str) -> tuple[bool, int]:
        """Return (allowed, remaining). Fails open if Redis is unavailable."""

        if not self._enabled:
            return True, self._limit
        key = f"ratelimit:{identity}"
        try:
            current = await self._redis.incr(key)
            if current == 1:
                await self._redis.expire(key, self._window)
            remaining = max(0, self._limit - current)
            return current <= self._limit, remaining
        except Exception:  # noqa: BLE001 - never block requests on limiter failure
            logger.warning("Rate limiter unavailable; failing open")
            return True, self._limit
