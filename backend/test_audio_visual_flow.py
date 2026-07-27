"""
Integration test for complete audio-visual interaction flow
Tests Task 14.2: Wire complete audio-visual interaction flow

Requirements tested:
- 6.1: Total response latency under 5s for 95% of interactions
- 6.2: Audio-only response within 3s
- 6.3: Audio-visual response within 5s
- 6.4: Progress indicator after threshold
- 6.5: Error display after 10s
- 15.3: Parallel processing for audio-visual inputs
"""

import pytest
import asyncio
import time
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi.testclient import TestClient
from fastapi import WebSocket

# Import the application
from main import app, handle_audio_message, handle_image_message, handle_combined_audio_visual_message


@pytest.fixture
def test_client():
    """Create a test client for the FastAPI app"""
    return TestClient(app)


@pytest.fixture
def mock_session():
    """Create a mock session state"""
    from models import SessionState, TeachingDomain
    from datetime import datetime
    
    return SessionState(
        session_id="test-session-123",
        teaching_domain=TeachingDomain.MATHEMATICS,
        context_window=[],
        visual_analyses={},
        created_at=datetime.utcnow(),
        last_activity=datetime.utcnow()
    )


@pytest.fixture
def mock_websocket():
    """Create a mock WebSocket connection"""
    ws = AsyncMock(spec=WebSocket)
    ws.send_json = AsyncMock()
    ws.send_bytes = AsyncMock()
    return ws


@pytest.fixture
def sample_audio_data():
    """Generate sample audio data (fake WebM audio)"""
    # Mock audio data - in real scenario this would be actual audio bytes
    return b'\x1a\x45\xdf\xa3' + b'\x00' * 1000  # WebM header + padding


@pytest.fixture
def sample_image_data():
    """Generate sample image data (fake JPEG)"""
    # Mock image data - JPEG header + padding
    return b'\xff\xd8\xff\xe0' + b'\x00' * 20000  # JPEG header + 20KB padding


class TestAudioOnlyFlow:
    """Test audio-only interaction flow (Requirement 6.2: <3s)"""
    
    @pytest.mark.asyncio
    async def test_audio_to_response_latency(
        self,
        mock_websocket,
        mock_session,
        sample_audio_data
    ):
        """Test that audio-only flow completes within 3 seconds"""
        
        # Mock dependencies
        with patch('audio_processor.audio_processor') as mock_audio_proc, \
             patch('tutor_agent.tutor_agent') as mock_agent, \
             patch('audio_output_processor.get_audio_output_processor') as mock_audio_out, \
             patch('session_manager.session_manager') as mock_session_mgr:
            
            # Setup mocks
            mock_session_mgr.get_or_create = AsyncMock(return_value=mock_session)
            mock_session_mgr.save = AsyncMock()
            
            # Simulate transcription (0.5s delay)
            async def mock_transcribe(*args, **kwargs):
                await asyncio.sleep(0.5)
                return "What is 2 plus 2?"
            
            mock_audio_proc.process = mock_transcribe
            
            # Simulate agent response (1s delay)
            async def mock_generate_response(*args, **kwargs):
                await asyncio.sleep(1.0)
                return "2 plus 2 equals 4."
            
            mock_agent.generate_response = mock_generate_response
            
            # Simulate TTS streaming (0.5s delay)
            async def mock_tts_stream(*args, **kwargs):
                await asyncio.sleep(0.1)
                yield b'audio_chunk_1'
                await asyncio.sleep(0.1)
                yield b'audio_chunk_2'
                await asyncio.sleep(0.1)
                yield b'audio_chunk_3'
            
            mock_tts_instance = MagicMock()
            mock_tts_instance.generate_speech_with_retry = mock_tts_stream
            mock_audio_out.return_value = mock_tts_instance
            
            # Measure latency
            start_time = time.time()
            
            await handle_audio_message(
                websocket=mock_websocket,
                session_id="test-session-123",
                audio_data=sample_audio_data
            )
            
            latency = time.time() - start_time
            
            # Assert latency is under 3 seconds (Requirement 6.2)
            assert latency < 3.0, f"Audio-only latency {latency:.2f}s exceeded 3.0s threshold"
            
            # Verify TTS audio was sent
            assert mock_websocket.send_bytes.call_count >= 3, "Expected at least 3 audio chunks"
    
    @pytest.mark.asyncio
    async def test_audio_progress_indicator(
        self,
        mock_websocket,
        mock_session,
        sample_audio_data
    ):
        """Test progress indicator is sent after 3 seconds (Requirement 6.4)"""
        
        with patch('audio_processor.audio_processor') as mock_audio_proc, \
             patch('tutor_agent.tutor_agent') as mock_agent, \
             patch('audio_output_processor.get_audio_output_processor') as mock_audio_out, \
             patch('session_manager.session_manager') as mock_session_mgr:
            
            mock_session_mgr.get_or_create = AsyncMock(return_value=mock_session)
            mock_session_mgr.save = AsyncMock()
            
            # Simulate slow transcription (3.5s)
            async def slow_transcribe(*args, **kwargs):
                await asyncio.sleep(3.5)
                return "This took a while"
            
            mock_audio_proc.process = slow_transcribe
            
            # Fast response
            mock_agent.generate_response = AsyncMock(return_value="I understand")
            
            # Mock TTS
            async def mock_tts(*args, **kwargs):
                yield b'audio'
            
            mock_tts_instance = MagicMock()
            mock_tts_instance.generate_speech_with_retry = mock_tts
            mock_audio_out.return_value = mock_tts_instance
            
            await handle_audio_message(
                mock_websocket,
                "test-session-123",
                sample_audio_data
            )
            
            # Check that progress indicator was sent
            json_calls = [call for call in mock_websocket.send_json.call_args_list]
            progress_sent = any(
                'Processing' in str(call) or 'thinking' in str(call)
                for call in json_calls
            )
            
            assert progress_sent, "Progress indicator should be sent after 3s"


class TestAudioVisualFlow:
    """Test audio-visual interaction flow (Requirement 6.3: <5s)"""
    
    @pytest.mark.asyncio
    async def test_combined_audio_visual_latency(
        self,
        mock_websocket,
        mock_session,
        sample_audio_data,
        sample_image_data
    ):
        """Test that audio-visual flow completes within 5 seconds with parallel processing"""
        
        with patch('audio_processor.audio_processor') as mock_audio_proc, \
             patch('vision_processor.VisionProcessor') as MockVisionProc, \
             patch('tutor_agent.tutor_agent') as mock_agent, \
             patch('audio_output_processor.get_audio_output_processor') as mock_audio_out, \
             patch('session_manager.session_manager') as mock_session_mgr:
            
            mock_session_mgr.get_or_create = AsyncMock(return_value=mock_session)
            mock_session_mgr.store_visual_analysis = AsyncMock()
            mock_session_mgr.save = AsyncMock()
            
            # Simulate parallel processing
            # Transcription: 2s
            async def mock_transcribe(*args, **kwargs):
                await asyncio.sleep(2.0)
                return "Explain this diagram"
            
            mock_audio_proc.process = mock_transcribe
            
            # Vision analysis: 2.5s (runs in parallel)
            async def mock_vision_analyze(*args, **kwargs):
                await asyncio.sleep(2.5)
                return (
                    "visual-ref-123",
                    MagicMock(content_types=['diagram', 'text'], mathematical_expressions=[]),
                    "This is a diagram showing a circle"
                )
            
            mock_vision_instance = MagicMock()
            mock_vision_instance.process_image_for_analysis = mock_vision_analyze
            MockVisionProc.return_value = mock_vision_instance
            
            # Agent response: 1s
            async def mock_generate(*args, **kwargs):
                await asyncio.sleep(1.0)
                return "This diagram represents a geometric circle."
            
            mock_agent.generate_response = mock_generate
            
            # TTS: 0.5s
            async def mock_tts(*args, **kwargs):
                await asyncio.sleep(0.5)
                yield b'audio_response'
            
            mock_tts_instance = MagicMock()
            mock_tts_instance.generate_speech_with_retry = mock_tts
            mock_audio_out.return_value = mock_tts_instance
            
            # Measure latency
            start_time = time.time()
            
            await handle_combined_audio_visual_message(
                websocket=mock_websocket,
                session_id="test-session-123",
                audio_data=sample_audio_data,
                image_data=sample_image_data
            )
            
            latency = time.time() - start_time
            
            # With parallel processing: max(2.0, 2.5) + 1.0 + 0.5 = 4.0s
            # Assert latency is under 5 seconds (Requirement 6.3)
            assert latency < 5.0, f"Audio-visual latency {latency:.2f}s exceeded 5.0s threshold"
            
            # Verify parallel processing benefit
            # Sequential would be: 2.0 + 2.5 + 1.0 + 0.5 = 6.0s
            # Parallel should save at least 1s
            assert latency < 5.5, "Parallel processing should provide latency improvement"
    
    @pytest.mark.asyncio
    async def test_audio_visual_progress_indicator(
        self,
        mock_websocket,
        mock_session,
        sample_audio_data,
        sample_image_data
    ):
        """Test progress indicator is sent after 5 seconds for audio-visual (Requirement 6.4)"""
        
        with patch('audio_processor.audio_processor') as mock_audio_proc, \
             patch('vision_processor.VisionProcessor') as MockVisionProc, \
             patch('tutor_agent.tutor_agent') as mock_agent, \
             patch('audio_output_processor.get_audio_output_processor') as mock_audio_out, \
             patch('session_manager.session_manager') as mock_session_mgr:
            
            mock_session_mgr.get_or_create = AsyncMock(return_value=mock_session)
            mock_session_mgr.store_visual_analysis = AsyncMock()
            mock_session_mgr.save = AsyncMock()
            
            # Both stages run in parallel, so each one has to exceed the 5s
            # threshold on its own for the progress indicator to be due
            async def slow_transcribe(*args, **kwargs):
                await asyncio.sleep(5.5)
                return "text"

            mock_audio_proc.process = slow_transcribe

            async def mock_vision(*args, **kwargs):
                await asyncio.sleep(5.5)
                return ("ref", MagicMock(content_types=['text'], mathematical_expressions=[]), "analysis")
            
            mock_vision_instance = MagicMock()
            mock_vision_instance.process_image_for_analysis = mock_vision
            MockVisionProc.return_value = mock_vision_instance
            
            mock_agent.generate_response = AsyncMock(return_value="response")
            
            async def mock_tts(*args, **kwargs):
                yield b'audio'
            
            mock_tts_instance = MagicMock()
            mock_tts_instance.generate_speech_with_retry = mock_tts
            mock_audio_out.return_value = mock_tts_instance
            
            await handle_combined_audio_visual_message(
                mock_websocket,
                "test-session-123",
                sample_audio_data,
                sample_image_data
            )
            
            # Check that progress indicator was sent
            json_calls = [call for call in mock_websocket.send_json.call_args_list]
            progress_sent = any(
                'Processing' in str(call) or 'generating_response' in str(call)
                for call in json_calls
            )
            
            assert progress_sent, "Progress indicator should be sent after 5s for audio-visual"


class TestErrorHandling:
    """Test error handling and timeout scenarios"""
    
    @pytest.mark.asyncio
    async def test_timeout_error_after_10s(
        self,
        mock_websocket,
        mock_session,
        sample_audio_data
    ):
        """Test that error is displayed after 10 seconds (Requirement 6.5)"""
        
        with patch('audio_processor.audio_processor') as mock_audio_proc, \
             patch('session_manager.session_manager') as mock_session_mgr:
            
            mock_session_mgr.get_or_create = AsyncMock(return_value=mock_session)
            
            # Simulate very slow transcription (>10s)
            async def very_slow_transcribe(*args, **kwargs):
                await asyncio.sleep(11.0)
                return "too slow"
            
            mock_audio_proc.process = very_slow_transcribe
            
            await handle_audio_message(
                mock_websocket,
                "test-session-123",
                sample_audio_data
            )
            
            # Check that timeout error was sent
            json_calls = [call for call in mock_websocket.send_json.call_args_list]
            timeout_error_sent = any(
                'timeout' in str(call).lower()
                for call in json_calls
            )
            
            assert timeout_error_sent, "Timeout error should be displayed after 10s"
    
    @pytest.mark.asyncio
    async def test_tts_failure_fallback(
        self,
        mock_websocket,
        mock_session,
        sample_audio_data
    ):
        """Test text fallback when TTS fails (Requirement 2.9)"""
        
        from audio_output_processor import TTSError
        
        with patch('audio_processor.audio_processor') as mock_audio_proc, \
             patch('tutor_agent.tutor_agent') as mock_agent, \
             patch('audio_output_processor.get_audio_output_processor') as mock_audio_out, \
             patch('session_manager.session_manager') as mock_session_mgr:
            
            mock_session_mgr.get_or_create = AsyncMock(return_value=mock_session)
            mock_session_mgr.save = AsyncMock()
            
            mock_audio_proc.process = AsyncMock(return_value="test input")
            mock_agent.generate_response = AsyncMock(return_value="test response")
            
            # Simulate TTS failure
            async def failing_tts(*args, **kwargs):
                raise TTSError("TTS service unavailable")
                yield  # Make it a generator
            
            mock_tts_instance = MagicMock()
            mock_tts_instance.generate_speech_with_retry = failing_tts
            mock_audio_out.return_value = mock_tts_instance
            
            await handle_audio_message(
                mock_websocket,
                "test-session-123",
                sample_audio_data
            )
            
            # Check that text fallback was provided
            json_calls = [call for call in mock_websocket.send_json.call_args_list]
            text_fallback_sent = any(
                'text_fallback' in str(call) or 'tts_failure' in str(call)
                for call in json_calls
            )
            
            assert text_fallback_sent, "Text fallback should be provided when TTS fails"


class TestParallelProcessing:
    """Test parallel processing optimization (Requirement 15.3)"""
    
    @pytest.mark.asyncio
    async def test_parallel_faster_than_sequential(
        self,
        mock_websocket,
        mock_session,
        sample_audio_data,
        sample_image_data
    ):
        """Verify parallel processing is faster than sequential"""
        
        with patch('audio_processor.audio_processor') as mock_audio_proc, \
             patch('vision_processor.VisionProcessor') as MockVisionProc, \
             patch('tutor_agent.tutor_agent') as mock_agent, \
             patch('audio_output_processor.get_audio_output_processor') as mock_audio_out, \
             patch('session_manager.session_manager') as mock_session_mgr:
            
            mock_session_mgr.get_or_create = AsyncMock(return_value=mock_session)
            mock_session_mgr.store_visual_analysis = AsyncMock()
            mock_session_mgr.save = AsyncMock()
            
            # Both audio and vision take 2s each
            audio_duration = 2.0
            vision_duration = 2.0
            
            async def audio_task(*args, **kwargs):
                await asyncio.sleep(audio_duration)
                return "transcript"
            
            async def vision_task(*args, **kwargs):
                await asyncio.sleep(vision_duration)
                return ("ref", MagicMock(content_types=[], mathematical_expressions=[]), "analysis")
            
            mock_audio_proc.process = audio_task
            
            mock_vision_instance = MagicMock()
            mock_vision_instance.process_image_for_analysis = vision_task
            MockVisionProc.return_value = mock_vision_instance
            
            mock_agent.generate_response = AsyncMock(return_value="response")
            
            async def mock_tts(*args, **kwargs):
                yield b'audio'
            
            mock_tts_instance = MagicMock()
            mock_tts_instance.generate_speech_with_retry = mock_tts
            mock_audio_out.return_value = mock_tts_instance
            
            start_time = time.time()
            
            await handle_combined_audio_visual_message(
                mock_websocket,
                "test-session-123",
                sample_audio_data,
                sample_image_data
            )
            
            elapsed = time.time() - start_time
            
            # Sequential would be: 2 + 2 = 4s
            # Parallel should be: max(2, 2) = ~2s
            # With overhead, expect <3s for parallel vs 4s for sequential
            assert elapsed < 3.0, "Parallel processing should complete in ~2s (max of both tasks)"
            
            # Verify savings: should be at least 1s faster than sequential
            sequential_time = audio_duration + vision_duration
            savings = sequential_time - elapsed
            assert savings > 1.0, f"Expected >1s savings from parallel processing, got {savings:.2f}s"


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-s"])
