"""
Redis client configuration and connection management
"""

import redis.asyncio as redis
from typing import Optional
import logging
from config import settings

logger = logging.getLogger(__name__)


class RedisClient:
    """Redis client wrapper for async operations"""
    
    def __init__(self):
        self._client: Optional[redis.Redis] = None
    
    async def connect(self):
        """
        Establish Redis connection.

        The new client only replaces the current one once it answers a ping, so
        a failed reconnect leaves the working client (or a test double) in place.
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
            raise
    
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
