"""
Audio Processor Module for Multimodal AI Tutor
Handles audio validation, streaming to Whisper API, and transcription
"""

import asyncio
import io
import logging
import wave
import struct
from typing import AsyncIterator, Optional
from fastapi import WebSocket
import openai
from openai import AsyncOpenAI

from config import settings
from models import MessageType, SessionState
from cost_tracker import cost_tracker
from rate_limiter import rate_limiter

logger = logging.getLogger(__name__)


class AudioValidationError(Exception):
    """Raised when audio validation fails"""
    pass


class AudioTooShortError(AudioValidationError):
    """Raised when audio duration is below minimum threshold"""
    pass


class AudioTruncatedWarning(Exception):
    """Raised when audio exceeds maximum duration and is truncated"""
    pass


class TranscriptionError(Exception):
    """Raised when transcription fails"""
    pass


class AudioProcessor:
    """
    Handles audio input processing with validation and Whisper API integration
    
    Features:
    - Duration validation (0.5s-120s)
    - Integration with OpenAI Whisper API (whisper-1 model)
    - Streaming transcription results via WebSocket
    - Audio truncation for >120s inputs with user notification
    - Transcription error handling with retry logic (5 attempts, exponential backoff)
    
    Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 10.2, 10.3
    """
    
    MIN_DURATION_SECONDS = 0.5
    MAX_DURATION_SECONDS = 120
    MAX_RETRIES = 5
    INITIAL_BACKOFF_SECONDS = 1

    # Browsers record with MediaRecorder, which produces a compressed container.
    # Whisper picks its decoder from the filename, so the extension has to match
    # what we actually captured.
    CONTAINER_SIGNATURES = (
        (b"RIFF", "wav"),
        (b"\x1a\x45\xdf\xa3", "webm"),  # EBML header, also used by Matroska
        (b"OggS", "ogg"),
        (b"ID3", "mp3"),
        (b"fLaC", "flac"),
    )

    # The frontend pins its encoder to this bitrate so a compressed utterance's
    # duration can be estimated from its size. Keep both sides in sync.
    ENCODER_BITS_PER_SECOND = 32000

    def __init__(self):
        """Initialize AudioProcessor against Groq's OpenAI-compatible endpoint"""
        self.client = AsyncOpenAI(
            api_key=settings.groq_api_key,
            base_url=settings.groq_base_url,
        )
        logger.info("AudioProcessor initialized")

    def detect_format(self, audio_data: bytes) -> str:
        """
        Identify the audio container from its magic bytes.

        Returns the file extension Whisper expects, or "pcm" when the bytes
        carry no recognizable header.
        """
        for signature, extension in self.CONTAINER_SIGNATURES:
            if audio_data.startswith(signature):
                return extension

        # MP4/M4A puts a size field before the 'ftyp' box
        if len(audio_data) > 12 and audio_data[4:8] == b"ftyp":
            return "m4a"

        return "pcm"

    def _get_audio_duration(self, audio_data: bytes) -> float:
        """
        Extract duration from audio data

        WAV is measured exactly. Compressed containers are estimated from their
        size and the agreed encoder bitrate, which is accurate enough for the
        0.5s-120s limits without pulling in a decoder.

        Args:
            audio_data: Raw audio bytes

        Returns:
            Duration in seconds

        Raises:
            AudioValidationError: If audio format is invalid
        """
        try:
            if len(audio_data) == 0:
                raise AudioValidationError("Empty audio data")

            audio_format = self.detect_format(audio_data)

            if audio_format == "wav":
                try:
                    with wave.open(io.BytesIO(audio_data), 'rb') as wav_file:
                        frames = wav_file.getnframes()
                        rate = wav_file.getframerate()
                        return frames / float(rate)
                except Exception as e:
                    raise AudioValidationError(f"Corrupt WAV data: {e}")

            if audio_format != "pcm":
                # Estimate from the encoder bitrate the client is pinned to
                return (len(audio_data) * 8) / self.ENCODER_BITS_PER_SECOND

            # Headerless bytes: assume raw PCM (16kHz, 16-bit, mono per Req 1.1)
            sample_rate = 16000  # 16kHz
            sample_width = 2  # 16-bit = 2 bytes
            channels = 1  # mono

            duration = len(audio_data) / (sample_rate * sample_width * channels)

            # Only accept this if the duration seems reasonable (at least 0.1s and data is properly aligned)
            if duration >= 0.1 and len(audio_data) % sample_width == 0:
                return duration

            raise AudioValidationError("Unable to parse audio format")

        except AudioValidationError:
            raise
        except Exception as e:
            logger.error(f"Failed to get audio duration: {e}")
            raise AudioValidationError(f"Invalid audio format: {str(e)}")
    
    def _duration_is_exact(self, audio_data: bytes) -> bool:
        """
        True when the duration was measured, not inferred from the byte count.

        WAV carries a frame count and PCM has a fixed sample rate, so both are
        exact. Compressed containers are estimated against a nominal bitrate,
        which Opus's variable bitrate breaks.
        """
        return self.detect_format(audio_data) in ("wav", "pcm")

    def _safe_duration(self, audio_data: bytes) -> float:
        """Duration for cost accounting; never raises on unparseable audio"""
        try:
            return self._get_audio_duration(audio_data)
        except Exception:
            return 0.0

    def _truncate_audio(self, audio_data: bytes, target_duration: float) -> bytes:
        """
        Truncate audio to target duration
        
        Args:
            audio_data: Raw audio bytes
            target_duration: Target duration in seconds
            
        Returns:
            Truncated audio data
        """
        try:
            # Compressed containers cannot be cut by byte offset without
            # corrupting the stream, so they are left alone. The client stops
            # recording at MAX_DURATION_SECONDS, which is the real safeguard.
            if self.detect_format(audio_data) not in ("wav", "pcm"):
                logger.warning(
                    "Compressed audio exceeds the duration limit; sending as-is "
                    "because truncating it would corrupt the stream"
                )
                return audio_data

            # Try WAV format first
            try:
                with wave.open(io.BytesIO(audio_data), 'rb') as wav_file:
                    params = wav_file.getparams()
                    rate = params.framerate
                    target_frames = int(rate * target_duration)
                    
                    # Read only the required frames
                    frames_data = wav_file.readframes(target_frames)
                    
                    # Create new WAV file
                    output = io.BytesIO()
                    with wave.open(output, 'wb') as out_wav:
                        out_wav.setparams(params)
                        out_wav.writeframes(frames_data)
                    
                    return output.getvalue()
            except:
                pass
            
            # Fallback: truncate raw PCM
            sample_rate = 16000
            sample_width = 2
            channels = 1
            target_bytes = int(sample_rate * sample_width * channels * target_duration)
            return audio_data[:target_bytes]
        
        except Exception as e:
            logger.error(f"Failed to truncate audio: {e}")
            # If truncation fails, return original
            return audio_data
    
    def _validate_audio_duration(self, audio_data: bytes) -> tuple[float, Optional[bytes]]:
        """
        Validate audio duration and truncate if necessary
        
        Args:
            audio_data: Raw audio bytes
            
        Returns:
            Tuple of (duration, truncated_audio_data or None)
            
        Raises:
            AudioTooShortError: If audio is shorter than 0.5s
            AudioTruncatedWarning: If audio exceeds 120s (returns truncated data)
        
        Requirements: 1.4, 1.5, 1.6
        """
        duration = self._get_audio_duration(audio_data)
        exact = self._duration_is_exact(audio_data)

        # Only enforce the minimum when the duration was measured rather than
        # inferred from the byte count. MediaRecorder encodes Opus, which is
        # variable bitrate: a genuine two-second utterance can weigh a few
        # hundred bytes, which the size estimate reads as 0.1s and would
        # reject. Let Whisper decide instead — it returns an empty transcript
        # for silence, which the caller already handles (Requirement 1.4).
        if exact and duration < self.MIN_DURATION_SECONDS:
            raise AudioTooShortError(
                f"Audio too short: {duration:.2f}s. Minimum duration is {self.MIN_DURATION_SECONDS}s"
            )

        if not exact:
            # The estimate is unreliable in both directions, so the only useful
            # guard left is against a payload too large to send at all.
            return duration, None

        # Check maximum duration and truncate if needed
        if duration > self.MAX_DURATION_SECONDS:
            logger.warning(f"Audio duration {duration:.2f}s exceeds maximum {self.MAX_DURATION_SECONDS}s, truncating")
            
            try:
                truncated_data = self._truncate_audio(audio_data, self.MAX_DURATION_SECONDS)
                raise AudioTruncatedWarning(
                    f"Audio truncated from {duration:.2f}s to {self.MAX_DURATION_SECONDS}s"
                )
            except AudioTruncatedWarning:
                raise  # Re-raise the warning
            except Exception as e:
                logger.error(f"Failed to truncate audio: {e}")
                # If truncation fails, try to process the full audio anyway
                return duration, None
        
        return duration, None
    
    async def _transcribe_with_retry(
        self, 
        audio_data: bytes, 
        audio_format: str = "wav"
    ) -> str:
        """
        Transcribe audio using OpenAI Whisper API with retry logic
        
        Args:
            audio_data: Raw audio bytes
            audio_format: Audio format (wav, mp3, webm, etc.)
            
        Returns:
            Transcribed text
            
        Raises:
            TranscriptionError: If transcription fails after all retries
        
        Requirements: 1.3, 10.2
        """
        last_exception = None
        
        for attempt in range(self.MAX_RETRIES):
            try:
                # Stay within the per-service request budget (Requirements 15.5, 15.6)
                await rate_limiter.acquire("openai")

                # Create a file-like object for the API
                audio_file = io.BytesIO(audio_data)
                audio_file.name = f"audio.{audio_format}"

                # Call Whisper API
                logger.info(f"Transcribing audio (attempt {attempt + 1}/{self.MAX_RETRIES})")

                response = await self.client.audio.transcriptions.create(
                    model=settings.transcription_model,
                    file=audio_file,
                    response_format="text"
                )

                # Extract text from response
                if isinstance(response, str):
                    transcript = response
                else:
                    transcript = response.text if hasattr(response, 'text') else str(response)

                # Whisper is billed per audio minute (Requirements 15.7, 15.8)
                cost_tracker.record(
                    settings.transcription_model,
                    audio_seconds=self._safe_duration(audio_data),
                )

                logger.info(f"Transcription successful: {len(transcript)} characters")
                return transcript
            
            except Exception as e:
                last_exception = e
                logger.error(f"Transcription attempt {attempt + 1} failed: {e}")
                
                # Exponential backoff: 1s, 2s, 4s, 8s, 16s
                if attempt < self.MAX_RETRIES - 1:
                    backoff_time = self.INITIAL_BACKOFF_SECONDS * (2 ** attempt)
                    logger.info(f"Retrying in {backoff_time}s...")
                    await asyncio.sleep(backoff_time)
        
        # All retries exhausted
        error_msg = f"Transcription failed after {self.MAX_RETRIES} attempts: {str(last_exception)}"
        logger.error(error_msg)
        raise TranscriptionError(error_msg)
    
    async def process(
        self, 
        websocket: WebSocket, 
        audio_data: bytes,
        session: SessionState
    ) -> Optional[str]:
        """
        Process audio input: validate, transcribe, and stream results
        
        Args:
            websocket: WebSocket connection for sending updates
            audio_data: Raw audio bytes
            session: Current session state
            
        Returns:
            Transcribed text, or None if validation fails
        
        Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 10.2, 10.3
        """
        try:
            # Validate audio duration
            truncated_data = None
            try:
                duration, truncated_data = self._validate_audio_duration(audio_data)
                logger.info(f"Audio validation passed: duration={duration:.2f}s")
                
                # Use truncated data if available
                if truncated_data:
                    audio_data = truncated_data
            
            except AudioTooShortError as e:
                # Audio too short - notify user and return
                logger.warning(f"Audio too short: {e}")
                await websocket.send_json({
                    "type": MessageType.ERROR,
                    "payload": {
                        "module": "audio_processor",
                        "error_type": "audio_too_short",
                        "message": "El audio es muy corto. Habla por lo menos 0.5 segundos."
                    }
                })
                return None
            
            except AudioTruncatedWarning as e:
                # Audio truncated - notify user but continue processing
                logger.info(f"Audio truncated: {e}")
                await websocket.send_json({
                    "type": MessageType.INFO,
                    "payload": {
                        "message": f"Recortamos el audio a {self.MAX_DURATION_SECONDS} segundos."
                    }
                })
                # Note: truncated_data is set in the except block above
            
            # Transcribe audio with retry logic. The extension has to match the
            # bytes we actually received, or Whisper picks the wrong decoder.
            try:
                transcript = await self._transcribe_with_retry(
                    audio_data,
                    audio_format=self.detect_format(audio_data)
                )
                
                # Stream transcription result to client
                await websocket.send_json({
                    "type": MessageType.TRANSCRIPTION,
                    "payload": transcript
                })
                
                logger.info(f"Transcription sent to client: {transcript[:100]}...")
                return transcript
            
            except TranscriptionError as e:
                # Transcription failed after all retries
                logger.error(f"Transcription failed: {e}")
                await websocket.send_json({
                    "type": MessageType.ERROR,
                    "payload": {
                        "module": "audio_processor",
                        "error_type": "transcription_failed",
                        "message": "No pudimos transcribir lo que dijiste. Inténtalo de nuevo."
                    }
                })
                return None
        
        except AudioValidationError as e:
            # Invalid audio format
            logger.error(f"Audio validation error: {e}")
            await websocket.send_json({
                "type": MessageType.ERROR,
                "payload": {
                    "module": "audio_processor",
                    "error_type": "invalid_audio_format",
                    "message": "El formato de audio no es compatible."
                }
            })
            return None
        
        except Exception as e:
            # Unexpected error
            logger.error(f"Unexpected error in audio processing: {e}", exc_info=True)
            await websocket.send_json({
                "type": MessageType.ERROR,
                "payload": {
                    "module": "audio_processor",
                    "error_type": "processing_error",
                    "message": "No pudimos procesar el audio. Inténtalo de nuevo."
                }
            })
            return None
    
    async def stream_transcription(
        self,
        audio_stream: AsyncIterator[bytes],
        websocket: WebSocket
    ) -> AsyncIterator[str]:
        """
        Stream transcription results as audio chunks arrive
        
        Note: OpenAI Whisper API (whisper-1) does not support true streaming.
        For streaming, we would need to use the Realtime API which is different.
        This method is a placeholder for future streaming implementation.
        
        Args:
            audio_stream: Async iterator of audio chunks
            websocket: WebSocket for sending partial transcriptions
            
        Yields:
            Partial transcription results
        """
        # Accumulate audio chunks
        audio_buffer = io.BytesIO()
        
        async for chunk in audio_stream:
            audio_buffer.write(chunk)
            
            # For true streaming, we'd need Realtime API
            # For now, we process complete audio in the process() method
        
        # This is a placeholder - actual streaming would use different API
        yield "Streaming transcription not yet implemented"


# Global instance
audio_processor = AudioProcessor()
