"""
Unit tests for AudioProcessor module
Tests audio validation, duration checks, truncation, and Whisper API integration
"""

import pytest
import asyncio
import io
import struct
from unittest.mock import AsyncMock, MagicMock, patch, Mock

from audio_processor import (
    AudioProcessor,
    AudioValidationError,
    AudioTooShortError,
    AudioTruncatedWarning,
    TranscriptionError
)
from models import MessageType, SessionState, TeachingDomain
from config import settings


# Helper function to create test audio (raw PCM)
def create_test_audio_pcm(duration_seconds: float) -> bytes:
    """
    Create synthetic PCM audio data for testing
    
    Args:
        duration_seconds: Duration of audio in seconds
        
    Returns:
        Raw PCM audio data as bytes (16kHz, 16-bit, mono)
    """
    sample_rate = 16000  # 16kHz
    sample_width = 2  # 16-bit = 2 bytes
    channels = 1  # mono
    
    # Number of samples needed
    num_samples = int(sample_rate * duration_seconds)
    
    # Generate simple sine wave data
    audio_data = bytearray()
    for i in range(num_samples):
        # Simple sine wave at 440 Hz
        sample = int(16000 * 0.5 * (i % 100) / 100)  # Simple waveform
        audio_data.extend(struct.pack('<h', sample))  # Little-endian signed short
    
    return bytes(audio_data)


@pytest.fixture
def audio_processor():
    """Create AudioProcessor instance for testing"""
    return AudioProcessor()


@pytest.fixture
def mock_websocket():
    """Create mock WebSocket for testing"""
    websocket = AsyncMock()
    websocket.send_json = AsyncMock()
    websocket.send_bytes = AsyncMock()
    return websocket


@pytest.fixture
def mock_session():
    """Create mock session for testing"""
    return SessionState(
        session_id="test-session-123",
        teaching_domain=TeachingDomain.GENERAL
    )


class TestAudioDurationValidation:
    """Test audio duration validation (Requirements 1.4, 1.5, 1.6)"""
    
    def test_valid_audio_duration(self, audio_processor):
        """Test that valid audio (0.5s-120s) passes validation"""
        # Test minimum boundary
        audio_0_5s = create_test_audio_pcm(0.5)
        duration, truncated = audio_processor._validate_audio_duration(audio_0_5s)
        assert duration == pytest.approx(0.5, abs=0.1)
        assert truncated is None
        
        # Test mid-range
        audio_60s = create_test_audio_pcm(60.0)
        duration, truncated = audio_processor._validate_audio_duration(audio_60s)
        assert duration == pytest.approx(60.0, abs=1.0)
        assert truncated is None
        
        # Test maximum boundary
        audio_120s = create_test_audio_pcm(120.0)
        duration, truncated = audio_processor._validate_audio_duration(audio_120s)
        assert duration == pytest.approx(120.0, abs=1.0)
        assert truncated is None
    
    def test_audio_too_short_rejected(self, audio_processor):
        """Test that audio < 0.5s raises AudioTooShortError (Requirement 1.5)"""
        audio_0_3s = create_test_audio_pcm(0.3)
        
        with pytest.raises(AudioTooShortError) as exc_info:
            audio_processor._validate_audio_duration(audio_0_3s)
        
        assert "too short" in str(exc_info.value).lower()
        assert "0.5" in str(exc_info.value)
    
    def test_audio_truncated_when_too_long(self, audio_processor):
        """Test that audio > 120s raises AudioTruncatedWarning (Requirement 1.6)"""
        audio_150s = create_test_audio_pcm(150.0)
        
        with pytest.raises(AudioTruncatedWarning) as exc_info:
            audio_processor._validate_audio_duration(audio_150s)
        
        assert "truncated" in str(exc_info.value).lower()
        assert "120" in str(exc_info.value)
    
    def test_get_audio_duration_pcm(self, audio_processor):
        """Test duration extraction from PCM audio data"""
        # PCM format (raw)
        audio_pcm = create_test_audio_pcm(5.0)
        duration = audio_processor._get_audio_duration(audio_pcm)
        assert duration == pytest.approx(5.0, abs=0.5)
    
    def test_invalid_audio_format_raises_error(self, audio_processor):
        """Test that invalid audio data raises AudioValidationError"""
        invalid_data = b"not valid audio data"
        
        with pytest.raises(AudioValidationError):
            audio_processor._get_audio_duration(invalid_data)
    
    def test_empty_audio_raises_error(self, audio_processor):
        """Test that empty audio data raises AudioValidationError"""
        empty_data = b""
        
        with pytest.raises(AudioValidationError):
            audio_processor._get_audio_duration(empty_data)


class TestWhisperAPIIntegration:
    """Test Whisper API integration (Requirements 1.3, 10.2)"""
    
    @pytest.mark.asyncio
    async def test_transcription_success(self, audio_processor):
        """Test successful transcription (Requirement 1.3)"""
        audio_data = create_test_audio_pcm(2.0)
        expected_transcript = "This is a test transcription"
        
        # Mock OpenAI client
        with patch.object(audio_processor.client.audio.transcriptions, 'create') as mock_create:
            mock_create.return_value = expected_transcript
            
            transcript = await audio_processor._transcribe_with_retry(audio_data)
            
            assert transcript == expected_transcript
            mock_create.assert_called_once()
            
            # Verify correct model is used
            call_kwargs = mock_create.call_args[1]
            assert call_kwargs['model'] == settings.transcription_model
    
    @pytest.mark.asyncio
    async def test_transcription_retry_on_failure(self, audio_processor):
        """Test retry logic with exponential backoff (Requirement 10.2)"""
        audio_data = create_test_audio_pcm(2.0)
        
        # Mock to fail 3 times then succeed
        with patch.object(audio_processor.client.audio.transcriptions, 'create') as mock_create:
            mock_create.side_effect = [
                Exception("API Error 1"),
                Exception("API Error 2"),
                Exception("API Error 3"),
                "Success on 4th attempt"
            ]
            
            # Should succeed on 4th attempt
            transcript = await audio_processor._transcribe_with_retry(audio_data)
            assert transcript == "Success on 4th attempt"
            assert mock_create.call_count == 4
    
    @pytest.mark.asyncio
    async def test_transcription_fails_after_max_retries(self, audio_processor):
        """Test that transcription fails after 5 retries (Requirement 10.2)"""
        audio_data = create_test_audio_pcm(2.0)
        
        # Mock to always fail
        with patch.object(audio_processor.client.audio.transcriptions, 'create') as mock_create:
            mock_create.side_effect = Exception("Persistent API Error")
            
            with pytest.raises(TranscriptionError) as exc_info:
                await audio_processor._transcribe_with_retry(audio_data)
            
            # Should have tried 5 times
            assert mock_create.call_count == 5
            assert "5 attempts" in str(exc_info.value).lower()


class TestAudioProcessing:
    """Test end-to-end audio processing (Requirements 1.1-1.7, 10.2, 10.3)"""
    
    @pytest.mark.asyncio
    async def test_process_valid_audio_success(
        self, 
        audio_processor, 
        mock_websocket, 
        mock_session
    ):
        """Test successful processing of valid audio"""
        audio_data = create_test_audio_pcm(5.0)
        expected_transcript = "Hello, this is a test"
        
        # Mock Whisper API
        with patch.object(audio_processor.client.audio.transcriptions, 'create') as mock_create:
            mock_create.return_value = expected_transcript
            
            transcript = await audio_processor.process(
                mock_websocket,
                audio_data,
                mock_session
            )
            
            assert transcript == expected_transcript
            
            # Verify transcription was sent via WebSocket
            mock_websocket.send_json.assert_called()
            calls = mock_websocket.send_json.call_args_list
            
            # Find the transcription message
            transcription_sent = False
            for call in calls:
                msg = call[0][0]
                if msg['type'] == MessageType.TRANSCRIPTION:
                    assert msg['payload'] == expected_transcript
                    transcription_sent = True
            
            assert transcription_sent, "Transcription message not sent"
    
    @pytest.mark.asyncio
    async def test_process_audio_too_short(
        self, 
        audio_processor, 
        mock_websocket, 
        mock_session
    ):
        """Test that audio < 0.5s is rejected with error message (Requirement 1.5)"""
        audio_data = create_test_audio_pcm(0.3)
        
        transcript = await audio_processor.process(
            mock_websocket,
            audio_data,
            mock_session
        )
        
        assert transcript is None
        
        # Verify error message sent
        mock_websocket.send_json.assert_called()
        error_msg = mock_websocket.send_json.call_args[0][0]
        assert error_msg['type'] == MessageType.ERROR
        assert 'audio_too_short' in error_msg['payload']['error_type']
        assert '0.5' in error_msg['payload']['message']
    
    @pytest.mark.asyncio
    async def test_process_audio_truncated(
        self, 
        audio_processor, 
        mock_websocket, 
        mock_session
    ):
        """Test that audio > 120s is truncated with notification (Requirement 1.6)"""
        # Mock _validate_audio_duration to simulate truncation
        with patch.object(audio_processor, '_validate_audio_duration') as mock_validate:
            # Simulate truncation by raising warning
            mock_validate.side_effect = AudioTruncatedWarning("Audio truncated from 150.00s to 120s")
            
            # Mock transcription
            expected_transcript = "This is the truncated audio transcription"
            with patch.object(audio_processor.client.audio.transcriptions, 'create') as mock_create:
                mock_create.return_value = expected_transcript
                
                # Create dummy audio data
                audio_data = create_test_audio_pcm(5.0)
                
                transcript = await audio_processor.process(
                    mock_websocket,
                    audio_data,
                    mock_session
                )
                
                # Should still get transcript
                assert transcript == expected_transcript
                
                # Verify truncation notification was sent
                calls = mock_websocket.send_json.call_args_list
                truncation_notified = False
                for call in calls:
                    msg = call[0][0]
                    if msg['type'] == MessageType.INFO:
                        if 'recortamos' in msg['payload']['message'].lower():
                            assert '120' in msg['payload']['message']
                            truncation_notified = True
                
                assert truncation_notified, "Truncation notification not sent"
    
    @pytest.mark.asyncio
    async def test_process_transcription_failure(
        self, 
        audio_processor, 
        mock_websocket, 
        mock_session
    ):
        """Test error handling when transcription fails (Requirement 1.7)"""
        audio_data = create_test_audio_pcm(5.0)
        
        # Mock Whisper API to always fail
        with patch.object(audio_processor.client.audio.transcriptions, 'create') as mock_create:
            mock_create.side_effect = Exception("API Failure")
            
            transcript = await audio_processor.process(
                mock_websocket,
                audio_data,
                mock_session
            )
            
            assert transcript is None
            
            # Verify error message sent
            calls = mock_websocket.send_json.call_args_list
            error_sent = False
            for call in calls:
                msg = call[0][0]
                if msg['type'] == MessageType.ERROR:
                    if 'transcription_failed' in msg['payload']['error_type']:
                        error_sent = True
            
            assert error_sent, "Transcription error message not sent"
    
    @pytest.mark.asyncio
    async def test_process_invalid_audio_format(
        self, 
        audio_processor, 
        mock_websocket, 
        mock_session
    ):
        """Test error handling for invalid audio format"""
        invalid_audio = b"invalid audio data"
        
        transcript = await audio_processor.process(
            mock_websocket,
            invalid_audio,
            mock_session
        )
        
        assert transcript is None
        
        # Verify error message sent
        calls = mock_websocket.send_json.call_args_list
        error_sent = False
        for call in calls:
            msg = call[0][0]
            if msg['type'] == MessageType.ERROR:
                if 'invalid_audio_format' in msg['payload']['error_type']:
                    error_sent = True
        
        assert error_sent, "Invalid format error message not sent"


class TestRetryLogic:
    """Test exponential backoff retry logic (Requirement 10.2)"""
    
    @pytest.mark.asyncio
    async def test_exponential_backoff_timing(self, audio_processor):
        """Test that backoff timing follows exponential pattern: 1s, 2s, 4s, 8s, 16s"""
        audio_data = create_test_audio_pcm(2.0)
        
        call_times = []
        
        async def mock_create_with_timing(*args, **kwargs):
            call_times.append(asyncio.get_event_loop().time())
            raise Exception("API Error")
        
        with patch.object(
            audio_processor.client.audio.transcriptions, 
            'create',
            side_effect=mock_create_with_timing
        ):
            try:
                await audio_processor._transcribe_with_retry(audio_data)
            except TranscriptionError:
                pass
        
        # Verify 5 attempts were made
        assert len(call_times) == 5
        
        # Verify exponential backoff between attempts (with some tolerance)
        # Expected delays: 1s, 2s, 4s, 8s
        expected_delays = [1, 2, 4, 8]
        for i in range(len(call_times) - 1):
            actual_delay = call_times[i + 1] - call_times[i]
            expected_delay = expected_delays[i]
            
            # Allow 20% tolerance for timing variations
            assert actual_delay == pytest.approx(expected_delay, rel=0.2)


class TestEdgeCases:
    """Test edge cases and boundary conditions"""
    
    @pytest.mark.asyncio
    async def test_empty_audio_data(self, audio_processor, mock_websocket, mock_session):
        """Test handling of empty audio data"""
        empty_audio = b""
        
        transcript = await audio_processor.process(
            mock_websocket,
            empty_audio,
            mock_session
        )
        
        assert transcript is None
        mock_websocket.send_json.assert_called()
    
    @pytest.mark.asyncio
    async def test_exact_boundary_durations(self, audio_processor):
        """Test exact boundary durations (0.5s and 120s)"""
        # Exactly 0.5s - should pass
        audio_0_5s = create_test_audio_pcm(0.5)
        duration, truncated = audio_processor._validate_audio_duration(audio_0_5s)
        assert duration == pytest.approx(0.5, abs=0.1)
        assert truncated is None
        
        # Exactly 120s - should pass
        audio_120s = create_test_audio_pcm(120.0)
        duration, truncated = audio_processor._validate_audio_duration(audio_120s)
        assert duration == pytest.approx(120.0, abs=1.0)
        assert truncated is None
        
        # Just below 0.5s - should fail
        audio_0_49s = create_test_audio_pcm(0.49)
        with pytest.raises(AudioTooShortError):
            audio_processor._validate_audio_duration(audio_0_49s)
        
        # Just above 120s - should truncate
        audio_120_1s = create_test_audio_pcm(120.1)
        with pytest.raises(AudioTruncatedWarning):
            audio_processor._validate_audio_duration(audio_120_1s)
    
    def test_pcm_audio_format_detection(self, audio_processor):
        """Test that PCM audio format is correctly detected"""
        # This tests the fallback logic in _get_audio_duration
        audio_data = create_test_audio_pcm(2.0)
        
        # Should successfully detect duration
        duration = audio_processor._get_audio_duration(audio_data)
        assert duration == pytest.approx(2.0, abs=0.5)
