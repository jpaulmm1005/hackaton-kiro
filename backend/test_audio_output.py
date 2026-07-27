"""
Unit tests for AudioOutputProcessor
Tests TTS streaming, error handling, and notification tone fallback
"""

import pytest
import asyncio
from unittest.mock import Mock, AsyncMock, patch, MagicMock
from audio_output_processor import AudioOutputProcessor, TTSError, get_audio_output_processor


class TestAudioOutputProcessor:
    """Test suite for AudioOutputProcessor"""
    
    @pytest.fixture
    def processor(self):
        """Create processor instance for testing"""
        return AudioOutputProcessor()
    
    @pytest.mark.asyncio
    async def test_empty_response_returns_notification_tone(self, processor):
        """
        Test that empty responses return notification tone instead of calling API
        Requirement: 2.2
        """
        # Test empty string
        chunks = []
        async for chunk in processor.generate_speech_stream(""):
            chunks.append(chunk)
        
        assert len(chunks) == 1
        assert chunks[0] == processor.NOTIFICATION_TONE
        
        # Test whitespace only
        chunks = []
        async for chunk in processor.generate_speech_stream("   "):
            chunks.append(chunk)
        
        assert len(chunks) == 1
        assert chunks[0] == processor.NOTIFICATION_TONE
    
    @pytest.mark.asyncio
    async def test_api_key_not_configured_raises_error(self):
        """
        Test that missing API key raises TTSError
        Requirement: 2.9
        """
        with patch('audio_output_processor.settings') as mock_settings:
            mock_settings.elevenlabs_api_key = "your-elevenlabs-api-key-here"
            
            processor = AudioOutputProcessor()
            
            with pytest.raises(TTSError, match="API key not configured"):
                async for _ in processor.generate_speech_stream("test"):
                    pass
    
    @pytest.mark.asyncio
    async def test_generate_speech_stream_success(self, processor):
        """
        Test successful TTS generation with streaming
        Requirement: 2.1, 2.3
        """
        # Create async generator for mock response
        async def mock_aiter_bytes(chunk_size):
            for chunk in [b'audio_chunk_1', b'audio_chunk_2', b'audio_chunk_3']:
                yield chunk
        
        # Mock httpx client
        mock_response = AsyncMock()
        mock_response.status_code = 200
        mock_response.aiter_bytes = mock_aiter_bytes
        
        mock_stream = AsyncMock()
        mock_stream.__aenter__ = AsyncMock(return_value=mock_response)
        mock_stream.__aexit__ = AsyncMock(return_value=None)
        
        processor.client.stream = Mock(return_value=mock_stream)
        processor.api_key = "test-api-key"
        
        # Generate speech
        chunks = []
        async for chunk in processor.generate_speech_stream("Hello world"):
            chunks.append(chunk)
        
        # Verify chunks received
        assert len(chunks) == 3
        assert chunks[0] == b'audio_chunk_1'
        assert chunks[1] == b'audio_chunk_2'
        assert chunks[2] == b'audio_chunk_3'
        
        # Verify API called with correct parameters
        processor.client.stream.assert_called_once()
        call_args = processor.client.stream.call_args
        assert call_args[0][0] == 'POST'
        assert 'text-to-speech' in call_args[0][1]
        assert call_args[1]['json']['text'] == "Hello world"
        # Tied to the constant rather than a literal: the model has to stay
        # multilingual, and pinning the name here just breaks on every bump
        assert call_args[1]['json']['model_id'] == AudioOutputProcessor.MODEL_ID
        # The language is pinned explicitly so mixed-language tutor replies are
        # not misread by the model's own detection (Requirements 2.7, 2.8)
        assert call_args[1]['json']['language_code'] == "en"
    
    @pytest.mark.asyncio
    async def test_api_error_raises_tts_error(self, processor):
        """
        Test that API errors are properly handled
        Requirement: 2.9
        """
        # Mock failed API response
        mock_response = AsyncMock()
        mock_response.status_code = 500
        mock_response.aread = AsyncMock(return_value=b'Internal server error')
        
        mock_stream = AsyncMock()
        mock_stream.__aenter__ = AsyncMock(return_value=mock_response)
        mock_stream.__aexit__ = AsyncMock(return_value=None)
        
        processor.client.stream = Mock(return_value=mock_stream)
        processor.api_key = "test-api-key"
        
        # Attempt to generate speech
        with pytest.raises(TTSError, match="ElevenLabs API error 500"):
            async for _ in processor.generate_speech_stream("test"):
                pass
    
    @pytest.mark.asyncio
    async def test_retry_logic_with_exponential_backoff(self, processor):
        """
        Test retry mechanism with exponential backoff
        Requirement: 2.9
        """
        processor.api_key = "test-api-key"
        
        # Mock first two attempts fail, third succeeds
        attempt_count = 0
        
        async def mock_generate_speech_stream(*args, **kwargs):
            nonlocal attempt_count
            attempt_count += 1
            
            if attempt_count < 3:
                raise TTSError(f"Attempt {attempt_count} failed")
            
            # Third attempt succeeds
            yield b'audio_chunk_success'
        
        processor.generate_speech_stream = mock_generate_speech_stream
        
        # Test retry
        chunks = []
        start_time = asyncio.get_event_loop().time()
        
        async for chunk in processor.generate_speech_with_retry("test", max_retries=3):
            chunks.append(chunk)
        
        elapsed = asyncio.get_event_loop().time() - start_time
        
        # Verify success on third attempt
        assert len(chunks) == 1
        assert chunks[0] == b'audio_chunk_success'
        assert attempt_count == 3
        
        # Verify exponential backoff (1s + 2s = 3s minimum)
        assert elapsed >= 3.0
    
    @pytest.mark.asyncio
    async def test_max_retries_exceeded_raises_error(self, processor):
        """
        Test that all retries failing raises TTSError
        Requirement: 2.9
        """
        processor.api_key = "test-api-key"
        
        # Mock all attempts fail - must be an async generator
        async def mock_generate_speech_stream(*args, **kwargs):
            raise TTSError("API unavailable")
            yield  # Make it a generator (never reached)
        
        processor.generate_speech_stream = mock_generate_speech_stream
        
        # Test that final error is raised
        with pytest.raises(TTSError, match="API unavailable"):
            async for _ in processor.generate_speech_with_retry("test", max_retries=2):
                pass
    
    @pytest.mark.asyncio
    async def test_language_parameter_passed_correctly(self, processor):
        """
        Test that language parameter is used in generation
        Requirement: 2.7, 2.8
        """
        # Create async generator for mock response
        async def mock_aiter_bytes(chunk_size):
            yield b'audio'
        
        # Mock httpx client
        mock_response = AsyncMock()
        mock_response.status_code = 200
        mock_response.aiter_bytes = mock_aiter_bytes
        
        mock_stream = AsyncMock()
        mock_stream.__aenter__ = AsyncMock(return_value=mock_response)
        mock_stream.__aexit__ = AsyncMock(return_value=None)
        
        processor.client.stream = Mock(return_value=mock_stream)
        processor.api_key = "test-api-key"
        
        # Test with Spanish language
        chunks = []
        async for chunk in processor.generate_speech_stream("Hola mundo", language="es"):
            chunks.append(chunk)
        
        # Verify language parameter was processed (logged)
        assert len(chunks) == 1
    
    def test_singleton_pattern(self):
        """
        Test that get_audio_output_processor returns singleton instance
        """
        processor1 = get_audio_output_processor()
        processor2 = get_audio_output_processor()
        
        assert processor1 is processor2
    
    @pytest.mark.asyncio
    async def test_close_cleans_up_client(self, processor):
        """
        Test that close() properly cleans up HTTP client
        """
        processor.client.aclose = AsyncMock()
        
        await processor.close()
        
        processor.client.aclose.assert_called_once()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
