"""
Redis client configuration and connection management
"""

import fnmatch
import time
import redis.asyncio as redis
from typing import Dict, Optional, Tuple
import logging
from config import settings

logger = logging.getLogger(__name__)


class InMemoryBackend:
    """
    Single-process stand-in for Redis, used when the real server is unreachable.

    Sessions then live only in this process and vanish on restart, which is a
    poor production story but far better than the alternative: without it every
    WebSocket connection died at session creation, so a Redis outage took the
    whole tutor down mid-demonstration (Requirement 14.5).
    """

    def __init__(self):
        # key -> (value, expires_at or None)
        self._data: Dict[str, Tuple[bytes, Optional[float]]] = {}

    def _live(self, key: str) -> Optional[bytes]:
        entry = self._data.get(key)
        if entry is None:
            return None
        value, expires_at = entry
        if expires_at is not None and expires_at <= time.time():
            del self._data[key]
            return None
        return value

    async def ping(self) -> bool:
        return True

    async def get(self, key: str) -> Optional[bytes]:
        return self._live(key)

    async def set(self, key: str, value: bytes, ex: Optional[int] = None) -> bool:
        if isinstance(value, str):
            value = value.encode("utf-8")
        self._data[key] = (value, time.time() + ex if ex else None)
        return True

    async def delete(self, *keys: str) -> int:
        return sum(1 for key in keys if self._data.pop(key, None) is not None)

    async def exists(self, key: str) -> int:
        return 1 if self._live(key) is not None else 0

    async def incrby(self, key: str, amount: int = 1) -> int:
        current = self._live(key)
        total = (int(current) if current else 0) + amount
        _, expires_at = self._data.get(key, (None, None))
        self._data[key] = (str(total).encode("utf-8"), expires_at)
        return total

    async def expire(self, key: str, seconds: int) -> bool:
        value = self._live(key)
        if value is None:
            return False
        self._data[key] = (value, time.time() + seconds)
        return True

    async def ttl(self, key: str) -> int:
        entry = self._data.get(key)
        if entry is None:
            return -2
        _, expires_at = entry
        if expires_at is None:
            return -1
        return max(int(expires_at - time.time()), 0)

    async def keys(self, pattern: str) -> list:
        return [
            key.encode("utf-8")
            for key in list(self._data)
            if fnmatch.fnmatch(key, pattern) and self._live(key) is not None
        ]

    async def close(self) -> None:
        self._data.clear()

    async def aclose(self) -> None:
        await self.close()


class RedisClient:
    """Redis client wrapper for async operations"""
    
    def __init__(self):
        self._client: Optional[redis.Redis] = None
    
    async def connect(self):
        """
        Establish Redis connection.

        The new client only replaces the current one once it answers a ping, so
        a failed reconnect leaves the working client (or a test double) in place.

        If no connection can be made, an in-process store takes over so the
        tutor keeps working with session state that does not survive a restart.
        """
        client = None
        try:
            client = await redis.from_url(
                settings.redis_url,
                password=settings.redis_password,
                encoding="utf-8",
                decode_responses=False  # Handle binary data
            )
            # Test connection before adopting it
            await client.ping()
            self._client = client
            logger.info("Redis connection established")
        except Exception as e:
            if client is not None:
                await client.aclose()
            logger.error(f"Failed to connect to Redis: {e}")

            if self._client is None:
                self._client = InMemoryBackend()
                logger.warning(
                    "Falling back to in-memory session storage. Sessions will "
                    "not survive a restart and cannot be shared across instances."
                )
            raise

    @property
    def is_fallback(self) -> bool:
        """True when sessions are held in this process instead of in Redis"""
        return isinstance(self._client, InMemoryBackend)
    
    async def disconnect(self):
        """Close Redis connection"""
        if self._client:
            await self._client.close()
            logger.info("Redis connection closed")
    
    @property
    def client(self) -> redis.Redis:
        """Get Redis client instance"""
        if not self._client:
            raise RuntimeError("Redis client not connected. Call connect() first.")
        return self._client
    
    async def get(self, key: str) -> Optional[bytes]:
        """Get value from Redis"""
        return await self.client.get(key)
    
    async def set(self, key: str, value: bytes, ex: Optional[int] = None):
        """Set value in Redis with optional expiration (seconds)"""
        await self.client.set(key, value, ex=ex)
    
    async def delete(self, key: str):
        """Delete key from Redis"""
        await self.client.delete(key)
    
    async def exists(self, key: str) -> bool:
        """Check if key exists in Redis"""
        return await self.client.exists(key) > 0
    
    async def incr(self, key: str, amount: int = 1) -> int:
        """Increment value in Redis"""
        return await self.client.incrby(key, amount)
    
    async def expire(self, key: str, seconds: int):
        """Set expiration on key"""
        await self.client.expire(key, seconds)
    
    async def keys(self, pattern: str) -> list:
        """Get keys matching pattern"""
        return await self.client.keys(pattern)


# Global Redis client instance
redis_client = RedisClient()
