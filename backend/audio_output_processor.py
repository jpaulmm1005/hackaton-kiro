"""
Audio Output Processor - ElevenLabs TTS Integration
Handles text-to-speech conversion with streaming support for <2s TTFB
Requirements: 2.1, 2.2, 2.3, 2.9
"""

import httpx
import logging
import asyncio
from typing import AsyncGenerator, Optional
from config import settings
from cost_tracker import cost_tracker
from privacy import assert_allowed_endpoint
from rate_limiter import rate_limiter

logger = logging.getLogger(__name__)


class AudioOutputProcessor:
    """
    Handles audio output generation using ElevenLabs TTS API
    
    Features:
    - Streaming audio generation with <2s TTFB (Time To First Byte)
    - eleven_turbo_v2 model for lowest latency
    - Notification tone fallback for empty responses
    - Error handling with text fallback display
    
    Requirements: 2.1, 2.2, 2.3, 2.9
    """
    
    # ElevenLabs API configuration
    BASE_URL = "https://api.elevenlabs.io/v1"
    # Jessica: clear and expressive. Rachel, the previous default, is a library
    # voice, and the free tier rejects those over the API with a 402.
    DEFAULT_VOICE_ID = "cgSgspJ2msm6clMCkdW9"

    # `eleven_turbo_v2` is English-only. The tutor has to speak Spanish, French
    # and Mandarin as well (Requirements 2.7, 2.8, 8.7), and the v2.5 turbo
    # model covers them at the same latency class.
    MODEL_ID = "eleven_turbo_v2_5"

    # Languages the tutor is specified to speak, as ISO-639-1 codes
    SUPPORTED_LANGUAGES = ("en", "es", "fr", "zh")
    
    # Notification tone (simple beep - 440Hz for 200ms)
    # Base64 encoded WAV file for notification
    NOTIFICATION_TONE = b'\x52\x49\x46\x46\x24\x08\x00\x00\x57\x41\x56\x45\x66\x6D\x74\x20\x10\x00\x00\x00\x01\x00\x01\x00\x44\xAC\x00\x00\x88\x58\x01\x00\x02\x00\x10\x00\x64\x61\x74\x61\x00\x08\x00\x00'
    
    def __init__(self):
        """Initialize the audio output processor"""
        self.api_key = settings.elevenlabs_api_key
        
        if not self.api_key or self.api_key == "your-elevenlabs-api-key-here":
            logger.warning("ElevenLabs API key not configured. TTS will not work.")
        
        # HTTP client for streaming requests
        self.client = httpx.AsyncClient(timeout=30.0)
        
        logger.info("AudioOutputProcessor initialized with eleven_turbo_v2 model")
    
    async def generate_speech_stream(
        self, 
        text: str, 
        voice_id: Optional[str] = None,
        language: str = "en"
    ) -> AsyncGenerator[bytes, None]:
        """
        Generate speech from text with streaming support
        
        Args:
            text: Text to convert to speech
            voice_id: Optional custom voice ID (defaults to Rachel)
            language: Language code (en, es, fr, zh)
            
        Yields:
            Audio chunks as bytes
            
        Raises:
            TTSError: If TTS generation fails after retries
            
        Requirements: 2.1, 2.3
        """
        # Handle empty response with notification tone
        if not text or text.strip() == "":
            logger.info("Empty response detected, returning notification tone")
            yield self.NOTIFICATION_TONE
            return
        
        # Use default voice if not specified
        voice_id = voice_id or self.DEFAULT_VOICE_ID
        
        # Validate API key
        if not self.api_key or self.api_key == "your-elevenlabs-api-key-here":
            error_msg = "ElevenLabs API key not configured"
            logger.error(error_msg)
            raise TTSError(error_msg)
        
        url = f"{self.BASE_URL}/text-to-speech/{voice_id}/stream"

        # User speech only goes to approved providers (Requirements 13.5, 13.6)
        assert_allowed_endpoint(url)
        
        headers = {
            "xi-api-key": self.api_key,
            "Content-Type": "application/json"
        }
        
        # Voice settings for natural speech
        payload = {
            "text": text,
            "model_id": self.MODEL_ID,
            "voice_settings": {
                "stability": 0.5,  # Balance between consistency and expressiveness
                "similarity_boost": 0.75  # Higher similarity to base voice
            }
        }
        
        # Pin the output language instead of letting the model infer it from
        # the text. Tutor replies mix languages constantly ("in Spanish we say
        # ..."), and inference picks the wrong one on short or mixed answers.
        if language in self.SUPPORTED_LANGUAGES:
            payload["language_code"] = language
            if language != "en":
                logger.info(f"Generating speech in language: {language}")
        elif language:
            logger.warning(
                f"Unsupported TTS language '{language}', letting the model infer it"
            )

        logger.info(f"Starting TTS stream for {len(text)} characters with voice {voice_id}")

        # Stay within the per-service request budget (Requirements 15.5, 15.6)
        await rate_limiter.acquire("elevenlabs")

        # ElevenLabs bills per character (Requirements 15.7, 15.8)
        cost_tracker.record("elevenlabs", characters=len(text))

        try:
            # Stream audio chunks from ElevenLabs
            async with self.client.stream(
                'POST',
                url,
                headers=headers,
                json=payload
            ) as response:
                # Check for API errors
                if response.status_code != 200:
                    error_text = await response.aread()
                    error_msg = f"ElevenLabs API error {response.status_code}: {error_text.decode()}"
                    logger.error(error_msg)
                    raise TTSError(error_msg)
                
                # Track first byte timing for latency monitoring
                first_byte = True
                chunk_count = 0
                
                # Stream audio chunks
                async for chunk in response.aiter_bytes(chunk_size=4096):
                    if chunk:
                        if first_byte:
                            logger.info("First audio byte received (TTFB)")
                            first_byte = False
                        
                        chunk_count += 1
                        yield chunk
                
                logger.info(f"TTS stream completed: {chunk_count} chunks delivered")
        
        except httpx.TimeoutException as e:
            error_msg = f"TTS request timed out: {e}"
            logger.error(error_msg)
            raise TTSError(error_msg)
        
        except httpx.HTTPError as e:
            error_msg = f"HTTP error during TTS: {e}"
            logger.error(error_msg)
            raise TTSError(error_msg)
        
        except Exception as e:
            error_msg = f"Unexpected error during TTS: {e}"
            logger.error(error_msg)
            raise TTSError(error_msg)
    
    async def generate_speech_with_retry(
        self,
        text: str,
        voice_id: Optional[str] = None,
        language: str = "en",
        max_retries: int = 3
    ) -> AsyncGenerator[bytes, None]:
        """
        Generate speech with retry logic and error handling
        
        Implements exponential backoff for API failures
        
        Args:
            text: Text to convert to speech
            voice_id: Optional custom voice ID
            language: Language code
            max_retries: Maximum retry attempts (default 3)
            
        Yields:
            Audio chunks as bytes
            
        Raises:
            TTSError: If all retry attempts fail
            
        Requirements: 2.9
        """
        for attempt in range(max_retries):
            try:
                # Attempt to generate speech
                async for chunk in self.generate_speech_stream(text, voice_id, language):
                    yield chunk
                
                # Success - exit retry loop
                return
            
            except TTSError as e:
                if attempt < max_retries - 1:
                    # Calculate backoff delay: 1s, 2s, 4s
                    backoff_delay = 2 ** attempt
                    logger.warning(
                        f"TTS attempt {attempt + 1} failed: {e}. "
                        f"Retrying in {backoff_delay}s..."
                    )
                    await asyncio.sleep(backoff_delay)
                else:
                    # Final attempt failed
                    logger.error(f"TTS failed after {max_retries} attempts: {e}")
                    raise
    
    async def close(self):
        """Close the HTTP client"""
        await self.client.aclose()
        logger.info("AudioOutputProcessor closed")
    
    def __del__(self):
        """Cleanup on deletion"""
        try:
            asyncio.create_task(self.close())
        except RuntimeError:
            # Event loop may be closed already
            pass


class TTSError(Exception):
    """Exception raised when TTS generation fails"""
    pass


# Singleton instance for reuse across requests
_audio_output_processor: Optional[AudioOutputProcessor] = None


def get_audio_output_processor() -> AudioOutputProcessor:
    """
    Get or create the singleton AudioOutputProcessor instance
    
    Returns:
        AudioOutputProcessor instance
    """
    global _audio_output_processor
    
    if _audio_output_processor is None:
        _audio_output_processor = AudioOutputProcessor()
    
    return _audio_output_processor
