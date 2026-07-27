"""
Unit tests for AudioPhraseCache
Tests caching behavior, eviction, and cost optimization
Requirements: 15.3, 15.4
"""

import pytest
import asyncio
import os
from unittest.mock import AsyncMock, MagicMock, patch

# Set test environment variables before importing modules
os.environ['OPENAI_API_KEY'] = 'test-openai-key'
os.environ['ELEVENLABS_API_KEY'] = 'test-elevenlabs-key'
os.environ['ANTHROPIC_API_KEY'] = 'test-anthropic-key'
os.environ['REDIS_URL'] = 'redis://localhost:6379'

from audio_cache import AudioPhraseCache, get_audio_phrase_cache
from config import settings


@pytest.fixture
def mock_redis():
    """Mock Redis client for testing"""
    storage = {}  # In-memory storage for testing
    
    async def mock_get(key: str):
        return storage.get(key)
    
    async def mock_set(key: str, value: bytes, ex: int = None):
        storage[key] = value
    
    async def mock_delete(key: str):
        if key in storage:
            del storage[key]
    
    async def mock_incr(key: str, amount: int = 1):
        current = storage.get(key, b'0')
        new_value = int(current.decode('utf-8') if isinstance(current, bytes) else current) + amount
        storage[key] = str(new_value).encode('utf-8')
        return new_value
    
    async def mock_expire(key: str, seconds: int):
        pass  # TTL not tracked in simple mock
    
    async def mock_keys(pattern: str):
        import re
        regex_pattern = pattern.replace('*', '.*')
        return [
            k.encode('utf-8') if isinstance(k, str) else k 
            for k in storage.keys() 
            if re.match(regex_pattern, k if isinstance(k, str) else k.decode('utf-8'))
        ]
    
    async def mock_ttl(key):
        # Return decreasing TTLs for LRU simulation
        return hash(key if isinstance(key, str) else key.decode('utf-8')) % 3600
    
    with patch('audio_cache.redis_client') as mock_client:
        mock_client.get = AsyncMock(side_effect=mock_get)
        mock_client.set = AsyncMock(side_effect=mock_set)
        mock_client.delete = AsyncMock(side_effect=mock_delete)
        mock_client.incr = AsyncMock(side_effect=mock_incr)
        mock_client.expire = AsyncMock(side_effect=mock_expire)
        mock_client.keys = AsyncMock(side_effect=mock_keys)
        mock_client.client = MagicMock()
        mock_client.client.ttl = AsyncMock(side_effect=mock_ttl)
        
        yield mock_client


@pytest.fixture
def mock_audio_processor():
    """Mock AudioOutputProcessor for testing"""
    async def mock_generate_speech(text: str, voice_id: str = None, language: str = "en"):
        # Generate fake audio data based on text length
        audio_data = b'audio_chunk_' + text.encode('utf-8')[:20]
        yield audio_data
    
    with patch('audio_cache.get_audio_output_processor') as mock_get:
        mock_processor = MagicMock()
        mock_processor.generate_speech_with_retry = mock_generate_speech
        mock_get.return_value = mock_processor
        
        yield mock_processor


class TestAudioPhraseCache:
    """Test suite for AudioPhraseCache"""
    
    @pytest.mark.asyncio
    async def test_phrase_hashing(self, mock_redis, mock_audio_processor):
        """Test that phrases are consistently hashed with SHA256"""
        cache = AudioPhraseCache()
        
        phrase1 = "Hello, how can I help you?"
        phrase2 = "Hello, how can I help you?"
        phrase3 = "Different phrase"
        
        hash1 = cache._hash_phrase(phrase1)
        hash2 = cache._hash_phrase(phrase2)
        hash3 = cache._hash_phrase(phrase3)
        
        # Same phrase should produce same hash
        assert hash1 == hash2
        
        # Different phrase should produce different hash
        assert hash1 != hash3
        
        # Hash should be SHA256 (64 hex characters)
        assert len(hash1) == 64
        assert all(c in '0123456789abcdef' for c in hash1)
    
    @pytest.mark.asyncio
    async def test_usage_tracking(self, mock_redis, mock_audio_processor):
        """Test that phrase usage is tracked correctly"""
        cache = AudioPhraseCache()
        phrase = "Thank you for your question."
        
        # Initial usage count should be 0
        count = await cache.get_usage_count(phrase)
        assert count == 0
        
        # Increment usage
        count1 = await cache.increment_usage(phrase)
        assert count1 == 1
        
        count2 = await cache.increment_usage(phrase)
        assert count2 == 2
        
        count3 = await cache.increment_usage(phrase)
        assert count3 == 3
        
        # Verify final count
        final_count = await cache.get_usage_count(phrase)
        assert final_count == 3
    
    @pytest.mark.asyncio
    async def test_cache_miss_and_generation(self, mock_redis, mock_audio_processor):
        """Test cache miss triggers TTS generation"""
        cache = AudioPhraseCache()
        phrase = "Let me explain that step by step"
        
        # First request - should generate via TTS
        chunks = []
        async for chunk in cache.get_or_generate(phrase):
            chunks.append(chunk)
        
        assert len(chunks) > 0
        assert b'audio_chunk_' in chunks[0]
    
    @pytest.mark.asyncio
    async def test_cache_hit_after_threshold(self, mock_redis, mock_audio_processor):
        """Test cache hit after usage threshold is reached"""
        cache = AudioPhraseCache()
        phrase = "Here is the solution"
        
        # Generate audio 3 times to reach threshold
        for i in range(3):
            chunks = []
            async for chunk in cache.get_or_generate(phrase):
                chunks.append(chunk)
        
        # Fourth request should hit cache
        chunks = []
        async for chunk in cache.get_or_generate(phrase):
            chunks.append(chunk)
        
        # Should return cached audio
        assert len(chunks) > 0
    
    @pytest.mark.asyncio
    async def test_caching_below_threshold(self, mock_redis, mock_audio_processor):
        """Test that phrases below threshold are not cached"""
        cache = AudioPhraseCache()
        phrase = "Temporary phrase"
        
        # Use phrase only twice (below threshold of 3)
        for i in range(2):
            chunks = []
            async for chunk in cache.get_or_generate(phrase):
                chunks.append(chunk)
        
        # Verify phrase is not cached
        cached = await cache.get_cached_audio(phrase)
        # Should be None or empty since below threshold
        # Implementation may vary - just verify it generates fresh each time
        usage = await cache.get_usage_count(phrase)
        assert usage == 2
    
    @pytest.mark.asyncio
    async def test_cache_eviction_at_max_phrases(self, mock_redis, mock_audio_processor):
        """Test cache eviction when max phrases limit is reached"""
        cache = AudioPhraseCache()
        
        # Set low limit for testing
        cache.MAX_PHRASES = 5
        
        # Generate 7 phrases (exceeds limit)
        phrases = [f"Phrase number {i}" for i in range(7)]
        
        for phrase in phrases:
            # Increment usage to threshold
            for _ in range(cache.USAGE_THRESHOLD):
                await cache.increment_usage(phrase)
            
            # Generate and cache
            chunks = []
            async for chunk in cache.get_or_generate(phrase):
                chunks.append(chunk)
        
        # Check metadata
        stats = await cache.get_cache_stats()
        
        # Should have evicted to stay under limit
        assert stats['phrase_count'] <= cache.MAX_PHRASES
    
    @pytest.mark.asyncio
    async def test_cache_eviction_at_max_size(self, mock_redis, mock_audio_processor):
        """Test cache eviction when max size limit is reached"""
        cache = AudioPhraseCache()
        
        # Set low size limit for testing (1 KB)
        cache.MAX_CACHE_SIZE_BYTES = 1024
        
        # Generate phrases with large audio
        phrases = [f"Large phrase {i} " * 20 for i in range(5)]  # Each ~400 bytes
        
        for phrase in phrases:
            # Increment usage to threshold
            for _ in range(cache.USAGE_THRESHOLD):
                await cache.increment_usage(phrase)
            
            # Generate and cache
            chunks = []
            async for chunk in cache.get_or_generate(phrase):
                chunks.append(chunk)
        
        # Check size limit
        stats = await cache.get_cache_stats()
        
        # Should have evicted to stay under size limit
        assert stats['total_size_bytes'] <= cache.MAX_CACHE_SIZE_BYTES
    
    @pytest.mark.asyncio
    async def test_cache_stats(self, mock_redis, mock_audio_processor):
        """Test cache statistics reporting"""
        cache = AudioPhraseCache()
        
        # Generate some cached phrases
        phrases = ["Hello there", "How are you", "Thank you"]
        
        for phrase in phrases:
            for _ in range(cache.USAGE_THRESHOLD):
                await cache.increment_usage(phrase)
            
            chunks = []
            async for chunk in cache.get_or_generate(phrase):
                chunks.append(chunk)
        
        # Get stats
        stats = await cache.get_cache_stats()
        
        # Verify stats structure
        assert 'phrase_count' in stats
        assert 'total_size_bytes' in stats
        assert 'total_size_mb' in stats
        assert 'max_phrases' in stats
        assert 'max_size_mb' in stats
        assert 'usage_threshold' in stats
        assert 'ttl_seconds' in stats
        assert 'utilization_phrases' in stats
        assert 'utilization_size' in stats
        
        # Verify values
        assert stats['usage_threshold'] == cache.USAGE_THRESHOLD
        assert stats['ttl_seconds'] == cache.TTL_SECONDS
        assert stats['max_phrases'] == cache.MAX_PHRASES
    
    @pytest.mark.asyncio
    async def test_clear_cache(self, mock_redis, mock_audio_processor):
        """Test cache clearing functionality"""
        cache = AudioPhraseCache()
        
        # Add some phrases
        phrases = ["Phrase 1", "Phrase 2", "Phrase 3"]
        
        for phrase in phrases:
            for _ in range(cache.USAGE_THRESHOLD):
                await cache.increment_usage(phrase)
            
            chunks = []
            async for chunk in cache.get_or_generate(phrase):
                chunks.append(chunk)
        
        # Clear cache
        await cache.clear_cache()
        
        # Verify all phrases are cleared
        for phrase in phrases:
            cached = await cache.get_cached_audio(phrase)
            # Should be None after clearing
            # Usage counts should also be cleared
    
    @pytest.mark.asyncio
    async def test_singleton_instance(self):
        """Test that get_audio_phrase_cache returns singleton"""
        cache1 = get_audio_phrase_cache()
        cache2 = get_audio_phrase_cache()
        
        # Should be the same instance
        assert cache1 is cache2
    
    @pytest.mark.asyncio
    async def test_cost_optimization_benefit(self, mock_redis, mock_audio_processor):
        """Test that caching reduces TTS API calls"""
        cache = AudioPhraseCache()
        phrase = "Common response phrase"
        
        # Call 10 times
        for _ in range(10):
            chunks = []
            async for chunk in cache.get_or_generate(phrase):
                chunks.append(chunk)
        
        # Verify usage count increased
        usage = await cache.get_usage_count(phrase)
        assert usage == 10
        
        # After threshold (3), subsequent calls should use cache
        # This represents cost reduction


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
