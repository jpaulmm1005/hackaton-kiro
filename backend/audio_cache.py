"""
Audio Phrase Cache - Redis-based caching for TTS audio
Implements phrase caching with usage tracking to reduce API costs
Requirements: 15.3, 15.4
"""

import hashlib
import logging
from typing import Optional, AsyncGenerator

# Imported as a module, not by name, so the TTS processor is resolved at call
# time. Binding it once in __init__ pinned the cache to whatever instance
# existed when the singleton was first built.
import audio_output_processor as tts
from audio_output_processor import TTSError
from redis_client import redis_client
from config import settings

logger = logging.getLogger(__name__)


def get_audio_output_processor():
    """
    The TTS processor the cache should use right now.

    Deliberately a thin delegate rather than a direct import: resolving through
    the module means neither this name nor the one in `audio_output_processor`
    is frozen at import time.
    """
    return tts.get_audio_output_processor()


class AudioPhraseCache:
    """
    Manages audio phrase caching with usage tracking
    
    Features:
    - SHA256 phrase hashing for cache keys
    - Usage threshold of 3+ before caching
    - 1-hour TTL for cached audio
    - Maximum 100 phrases or 50MB cache size
    - Automatic eviction when limits reached
    
    Requirements: 15.3, 15.4
    """
    
    # Cache key prefixes
    CACHE_KEY_PREFIX = "audio_cache:"
    USAGE_KEY_PREFIX = "audio_cache:usage:"
    METADATA_KEY = "audio_cache:metadata"
    
    # Cache limits from settings
    USAGE_THRESHOLD = settings.phrase_cache_threshold  # 3
    MAX_PHRASES = settings.max_cached_phrases  # 100
    MAX_CACHE_SIZE_BYTES = settings.max_cache_size_mb * 1024 * 1024  # 50MB
    TTL_SECONDS = 3600  # 1 hour
    
    def __init__(self):
        """Initialize the audio phrase cache"""
        logger.info(
            f"AudioPhraseCache initialized: threshold={self.USAGE_THRESHOLD}, "
            f"max_phrases={self.MAX_PHRASES}, max_size={self.MAX_CACHE_SIZE_BYTES} bytes"
        )

    @property
    def audio_processor(self):
        """The current TTS processor, resolved on every use"""
        return get_audio_output_processor()
    
    def _hash_phrase(self, text: str) -> str:
        """
        Generate SHA256 hash of phrase text
        
        Args:
            text: Text to hash
            
        Returns:
            Hex string of SHA256 hash
        """
        return hashlib.sha256(text.encode('utf-8')).hexdigest()
    
    async def _get_cache_metadata(self) -> dict:
        """
        Get cache metadata (total phrases, total size)
        
        Returns:
            Dictionary with 'phrase_count' and 'total_size_bytes'
        """
        try:
            metadata = await redis_client.get(self.METADATA_KEY)
            if metadata:
                import json
                return json.loads(metadata.decode('utf-8'))
        except Exception as e:
            logger.warning(f"Failed to get cache metadata: {e}")
        
        # Default metadata
        return {'phrase_count': 0, 'total_size_bytes': 0}
    
    async def _update_cache_metadata(self, phrase_count_delta: int, size_delta: int):
        """
        Update cache metadata atomically
        
        Args:
            phrase_count_delta: Change in phrase count (can be negative)
            size_delta: Change in total size in bytes (can be negative)
        """
        try:
            metadata = await self._get_cache_metadata()
            metadata['phrase_count'] = max(0, metadata['phrase_count'] + phrase_count_delta)
            metadata['total_size_bytes'] = max(0, metadata['total_size_bytes'] + size_delta)
            
            import json
            await redis_client.set(
                self.METADATA_KEY,
                json.dumps(metadata).encode('utf-8'),
                ex=self.TTL_SECONDS
            )
        except Exception as e:
            logger.error(f"Failed to update cache metadata: {e}")
    
    async def _evict_oldest_cached_phrase(self):
        """
        Evict the oldest cached phrase to make room for new entries
        
        Uses LRU-like strategy by checking TTL on cached entries
        """
        try:
            # Get all cache keys
            cache_keys = await redis_client.keys(f"{self.CACHE_KEY_PREFIX}*")
            
            # Filter out metadata and usage keys
            cache_keys = [
                k for k in cache_keys 
                if not k.decode('utf-8').startswith(self.USAGE_KEY_PREFIX) 
                and k.decode('utf-8') != self.METADATA_KEY
            ]
            
            if not cache_keys:
                return
            
            # Find key with shortest TTL (oldest)
            oldest_key = None
            shortest_ttl = float('inf')
            
            for key in cache_keys:
                ttl = await redis_client.client.ttl(key)
                if ttl > 0 and ttl < shortest_ttl:
                    shortest_ttl = ttl
                    oldest_key = key
            
            if oldest_key:
                # Get size before deleting
                cached_audio = await redis_client.get(oldest_key)
                size = len(cached_audio) if cached_audio else 0
                
                # Delete the cache entry
                await redis_client.delete(oldest_key)
                
                # Update metadata
                await self._update_cache_metadata(-1, -size)
                
                logger.info(f"Evicted cached phrase: {oldest_key.decode('utf-8')} ({size} bytes)")
        
        except Exception as e:
            logger.error(f"Failed to evict cached phrase: {e}")
    
    async def _ensure_cache_limits(self, new_audio_size: int):
        """
        Ensure cache doesn't exceed size or count limits
        
        Args:
            new_audio_size: Size of new audio to be cached
        """
        metadata = await self._get_cache_metadata()
        
        # Check phrase count limit
        while metadata['phrase_count'] >= self.MAX_PHRASES:
            await self._evict_oldest_cached_phrase()
            metadata = await self._get_cache_metadata()
        
        # Check size limit
        while metadata['total_size_bytes'] + new_audio_size > self.MAX_CACHE_SIZE_BYTES:
            await self._evict_oldest_cached_phrase()
            metadata = await self._get_cache_metadata()
    
    async def get_usage_count(self, text: str) -> int:
        """
        Get usage count for a phrase
        
        Args:
            text: Text phrase to check
            
        Returns:
            Usage count
        """
        phrase_hash = self._hash_phrase(text)
        usage_key = f"{self.USAGE_KEY_PREFIX}{phrase_hash}"
        
        try:
            count_bytes = await redis_client.get(usage_key)
            if count_bytes:
                return int(count_bytes.decode('utf-8'))
        except Exception as e:
            logger.warning(f"Failed to get usage count: {e}")
        
        return 0
    
    async def increment_usage(self, text: str) -> int:
        """
        Increment usage count for a phrase
        
        Args:
            text: Text phrase to increment
            
        Returns:
            New usage count
        """
        phrase_hash = self._hash_phrase(text)
        usage_key = f"{self.USAGE_KEY_PREFIX}{phrase_hash}"
        
        try:
            count = await redis_client.incr(usage_key)
            # Set expiration on first use
            if count == 1:
                await redis_client.expire(usage_key, self.TTL_SECONDS)
            return count
        except Exception as e:
            logger.error(f"Failed to increment usage count: {e}")
            return 1
    
    async def get_cached_audio(self, text: str) -> Optional[bytes]:
        """
        Get cached audio for a phrase
        
        Args:
            text: Text phrase to retrieve
            
        Returns:
            Cached audio bytes or None if not cached
        """
        phrase_hash = self._hash_phrase(text)
        cache_key = f"{self.CACHE_KEY_PREFIX}{phrase_hash}"
        
        try:
            cached_audio = await redis_client.get(cache_key)
            if cached_audio:
                logger.info(f"Cache HIT for phrase (hash: {phrase_hash[:8]}..., size: {len(cached_audio)} bytes)")
                return cached_audio
            else:
                logger.debug(f"Cache MISS for phrase (hash: {phrase_hash[:8]}...)")
                return None
        except Exception as e:
            logger.error(f"Failed to get cached audio: {e}")
            return None
    
    async def cache_audio(self, text: str, audio_bytes: bytes):
        """
        Cache audio bytes for a phrase
        
        Args:
            text: Text phrase to cache
            audio_bytes: Audio data to cache
        """
        phrase_hash = self._hash_phrase(text)
        cache_key = f"{self.CACHE_KEY_PREFIX}{phrase_hash}"
        
        try:
            # Ensure cache limits before adding
            await self._ensure_cache_limits(len(audio_bytes))
            
            # Store audio with TTL
            await redis_client.set(cache_key, audio_bytes, ex=self.TTL_SECONDS)
            
            # Update metadata
            await self._update_cache_metadata(1, len(audio_bytes))
            
            logger.info(
                f"Cached phrase (hash: {phrase_hash[:8]}..., size: {len(audio_bytes)} bytes, "
                f"TTL: {self.TTL_SECONDS}s)"
            )
        except Exception as e:
            logger.error(f"Failed to cache audio: {e}")
    
    async def get_or_generate(
        self,
        text: str,
        voice_id: Optional[str] = None,
        language: str = "en"
    ) -> AsyncGenerator[bytes, None]:
        """
        Get cached audio or generate via TTS with caching logic
        
        Strategy:
        1. Increment usage count
        2. If usage >= threshold, check cache
        3. If cache hit, return cached audio
        4. If cache miss or below threshold, generate via TTS
        5. If usage >= threshold after generation, cache the audio
        
        Args:
            text: Text to convert to speech
            voice_id: Optional custom voice ID
            language: Language code
            
        Yields:
            Audio chunks as bytes
            
        Raises:
            TTSError: If TTS generation fails
            
        Requirements: 15.3, 15.4
        """
        # Increment usage count
        usage_count = await self.increment_usage(text)
        
        logger.debug(f"Phrase usage count: {usage_count} (threshold: {self.USAGE_THRESHOLD})")
        
        # Check if we should use cache
        if usage_count >= self.USAGE_THRESHOLD:
            # Try to get from cache
            cached_audio = await self.get_cached_audio(text)
            
            if cached_audio:
                # Return cached audio as single chunk
                yield cached_audio
                return
        
        # Generate via TTS
        logger.info(f"Generating TTS audio (usage: {usage_count}/{self.USAGE_THRESHOLD})")
        
        # Collect all chunks for potential caching
        audio_chunks = []
        
        try:
            async for chunk in self.audio_processor.generate_speech_with_retry(text, voice_id, language):
                audio_chunks.append(chunk)
                yield chunk
            
            # If usage meets threshold, cache the complete audio
            if usage_count >= self.USAGE_THRESHOLD:
                complete_audio = b''.join(audio_chunks)
                await self.cache_audio(text, complete_audio)
        
        except TTSError as e:
            logger.error(f"TTS generation failed: {e}")
            raise
    
    async def get_cache_stats(self) -> dict:
        """
        Get cache statistics for monitoring
        
        Returns:
            Dictionary with cache statistics
        """
        metadata = await self._get_cache_metadata()
        
        return {
            'phrase_count': metadata['phrase_count'],
            'total_size_bytes': metadata['total_size_bytes'],
            'total_size_mb': round(metadata['total_size_bytes'] / (1024 * 1024), 2),
            'max_phrases': self.MAX_PHRASES,
            'max_size_mb': settings.max_cache_size_mb,
            'usage_threshold': self.USAGE_THRESHOLD,
            'ttl_seconds': self.TTL_SECONDS,
            'utilization_phrases': round(
                (metadata['phrase_count'] / self.MAX_PHRASES) * 100, 1
            ) if self.MAX_PHRASES > 0 else 0,
            'utilization_size': round(
                (metadata['total_size_bytes'] / self.MAX_CACHE_SIZE_BYTES) * 100, 1
            ) if self.MAX_CACHE_SIZE_BYTES > 0 else 0
        }
    
    async def clear_cache(self):
        """
        Clear all cached audio phrases (for testing/maintenance)
        """
        try:
            # Get all cache-related keys
            cache_keys = await redis_client.keys(f"{self.CACHE_KEY_PREFIX}*")
            usage_keys = await redis_client.keys(f"{self.USAGE_KEY_PREFIX}*")
            
            # Delete all keys
            all_keys = cache_keys + usage_keys + [self.METADATA_KEY.encode('utf-8')]
            
            for key in all_keys:
                await redis_client.delete(key)
            
            logger.info(f"Cleared cache: {len(cache_keys)} cached phrases, {len(usage_keys)} usage counters")
        
        except Exception as e:
            logger.error(f"Failed to clear cache: {e}")


# Singleton instance for reuse across requests
_audio_phrase_cache: Optional[AudioPhraseCache] = None


def get_audio_phrase_cache() -> AudioPhraseCache:
    """
    Get or create the singleton AudioPhraseCache instance
    
    Returns:
        AudioPhraseCache instance
    """
    global _audio_phrase_cache
    
    if _audio_phrase_cache is None:
        _audio_phrase_cache = AudioPhraseCache()
    
    return _audio_phrase_cache
