"""
Per-service rate limiting with a bounded request queue

Implements task 15.1 and the queueing half of task 14.3:
- At most 60 requests per minute per API service (Requirement 15.5)
- Requests are delayed once a service passes 50 requests per minute (Req 15.6)
- Waiting requests are queued, capped at 50, and callers are told how long
  they will have to wait (Requirement 10.5)
"""

import asyncio
import logging
import time
from collections import defaultdict, deque
from typing import Deque, Dict

from config import settings

logger = logging.getLogger(__name__)

WINDOW_SECONDS = 60.0

# Once this many requests happened inside the window, new requests are slowed
# down instead of being fired immediately (Requirement 15.6)
SOFT_LIMIT_DEFAULT = 50
SOFT_LIMIT_DELAY_SECONDS = 0.5

# Maximum number of callers allowed to wait for a single service
MAX_QUEUE_DEPTH = 50


class RateLimitQueueFull(Exception):
    """Raised when too many requests are already waiting for a service"""

    def __init__(self, service: str, queue_depth: int, estimated_wait: float):
        self.service = service
        self.queue_depth = queue_depth
        self.estimated_wait = estimated_wait
        super().__init__(
            f"{service} queue is full ({queue_depth} waiting). "
            f"Estimated wait: {estimated_wait:.0f}s"
        )


class RateLimiter:
    """
    Sliding-window rate limiter shared by every third-party API call.

    One instance tracks several services independently ("openai", "elevenlabs",
    "anthropic"), so a slow vision service cannot starve speech synthesis.
    """

    def __init__(
        self,
        max_per_minute: int = None,
        soft_limit: int = SOFT_LIMIT_DEFAULT,
        max_queue_depth: int = MAX_QUEUE_DEPTH,
    ):
        self.max_per_minute = max_per_minute or settings.max_requests_per_minute
        self.soft_limit = min(soft_limit, self.max_per_minute)
        self.max_queue_depth = max_queue_depth

        self._calls: Dict[str, Deque[float]] = defaultdict(deque)
        self._queued: Dict[str, int] = defaultdict(int)
        self._locks: Dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    def _prune(self, service: str, now: float) -> None:
        """Drop timestamps that fell out of the sliding window"""
        calls = self._calls[service]
        cutoff = now - WINDOW_SECONDS
        while calls and calls[0] <= cutoff:
            calls.popleft()

    def current_usage(self, service: str) -> int:
        """Requests made for this service inside the last minute"""
        self._prune(service, time.monotonic())
        return len(self._calls[service])

    def queue_depth(self, service: str) -> int:
        """How many callers are currently waiting for this service"""
        return self._queued[service]

    def estimated_wait(self, service: str) -> float:
        """
        Seconds until a slot frees up for this service.

        Returns 0.0 when the service is below its limit.
        """
        now = time.monotonic()
        self._prune(service, now)
        calls = self._calls[service]

        if len(calls) < self.max_per_minute:
            return 0.0
        return max(calls[0] + WINDOW_SECONDS - now, 0.0)

    async def acquire(self, service: str) -> float:
        """
        Reserve a slot for `service`, waiting if necessary.

        Returns:
            The number of seconds spent waiting.

        Raises:
            RateLimitQueueFull: when more than `max_queue_depth` callers are
                already waiting for this service.
        """
        if self._queued[service] >= self.max_queue_depth:
            raise RateLimitQueueFull(
                service, self._queued[service], self.estimated_wait(service)
            )

        self._queued[service] += 1
        started = time.monotonic()

        try:
            async with self._locks[service]:
                while True:
                    now = time.monotonic()
                    self._prune(service, now)
                    calls = self._calls[service]

                    # Hard limit reached: wait for the oldest call to age out
                    if len(calls) >= self.max_per_minute:
                        wait_for = max(calls[0] + WINDOW_SECONDS - now, 0.0)
                        logger.warning(
                            f"{service} hit {self.max_per_minute} req/min, "
                            f"waiting {wait_for:.1f}s"
                        )
                        await asyncio.sleep(wait_for)
                        continue

                    # Soft limit: throttle instead of blocking (Requirement 15.6)
                    if len(calls) >= self.soft_limit:
                        logger.info(
                            f"{service} at {len(calls)} req/min, "
                            f"delaying {SOFT_LIMIT_DELAY_SECONDS}s"
                        )
                        await asyncio.sleep(SOFT_LIMIT_DELAY_SECONDS)

                    calls.append(time.monotonic())
                    return time.monotonic() - started
        finally:
            self._queued[service] -= 1

    def reset(self, service: str = None) -> None:
        """Clear recorded calls, for a single service or all of them"""
        if service:
            self._calls[service].clear()
        else:
            self._calls.clear()


# Global rate limiter shared by every processor
rate_limiter = RateLimiter()
