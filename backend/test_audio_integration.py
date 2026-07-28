"""
Integration test for AudioOutputProcessor with WebSocket
Tests end-to-end TTS flow through the WebSocket handler

A client-supplied transcription takes the same path as a spoken turn minus the
Whisper call, so the tutor agent is mocked here alongside the TTS layer.
"""

import pytest
import asyncio
from unittest.mock import patch, AsyncMock, MagicMock
from fastapi.testclient import TestClient
from main import app


@pytest.fixture
def mock_agent():
    """
    Answer without calling the real LLM.

    Patched on the agent module's singleton, not on `main`: the handler imports
    it inside the function body, so there is no `main.tutor_agent` attribute.
    """
    with patch("tutor_agent.tutor_agent.generate_response", new_callable=AsyncMock) as agent:
        agent.return_value = "Let me explain that step by step."
        yield agent


class TestAudioIntegration:
    """Integration tests for audio TTS through WebSocket"""

    @pytest.mark.asyncio
    async def test_transcription_triggers_tts_response(self, mock_agent):
        """
        Test that transcription message triggers TTS generation
        Requirement: 2.1, 2.3
        """
        with TestClient(app) as client:
            # Mock the audio processor in the handle_transcription_message scope
            with patch('audio_output_processor.get_audio_output_processor') as mock_get_processor:
                # Create mock processor
                mock_processor = AsyncMock()
                
                # Mock TTS stream - return audio chunks
                async def mock_stream(*args, **kwargs):
                    yield b'audio_chunk_1'
                    yield b'audio_chunk_2'
                
                mock_processor.generate_speech_with_retry = mock_stream
                mock_get_processor.return_value = mock_processor
                
                # Connect WebSocket
                with client.websocket_connect("/ws/test-session-123") as websocket:
                    # Send transcription message
                    websocket.send_json({
                        "type": "transcription",
                        "payload": "Hello, this is a test"
                    })
                    
                    # Receive info message (processing started)
                    response = websocket.receive_json()
                    assert response["type"] == "info"
                    assert "Generando la respuesta en audio" in response["payload"]["message"]
                    
                    # Receive audio chunks
                    chunk1 = websocket.receive_bytes()
                    assert chunk1 == b'audio_chunk_1'
                    
                    chunk2 = websocket.receive_bytes()
                    assert chunk2 == b'audio_chunk_2'

                    # The spoken text is the agent's answer, not an echo
                    mock_agent.assert_awaited_once()
                    assert mock_agent.await_args.kwargs["user_input"] == "Hello, this is a test"

    @pytest.mark.asyncio
    async def test_tts_error_sends_text_fallback(self, mock_agent):
        """
        Test that TTS errors result in text fallback message
        Requirement: 2.9
        """
        with TestClient(app) as client:
            with patch('audio_output_processor.get_audio_output_processor') as mock_get_processor:
                # Create mock processor that raises error
                mock_processor = AsyncMock()
                
                async def mock_stream_error(*args, **kwargs):
                    from audio_output_processor import TTSError
                    raise TTSError("API unavailable")
                    yield  # Never reached
                
                mock_processor.generate_speech_with_retry = mock_stream_error
                mock_get_processor.return_value = mock_processor
                
                # Connect WebSocket
                with client.websocket_connect("/ws/test-session-456") as websocket:
                    # Send transcription message
                    websocket.send_json({
                        "type": "transcription",
                        "payload": "Test message"
                    })
                    
                    # Receive info message
                    response = websocket.receive_json()
                    assert response["type"] == "info"
                    
                    # Receive error message with text fallback
                    error_response = websocket.receive_json()
                    assert error_response["type"] == "error"
                    assert error_response["payload"]["module"] == "audio_output_processor"
                    assert error_response["payload"]["error_type"] == "tts_failure"
                    assert "text_fallback" in error_response["payload"]
                    # The fallback shows what the tutor would have said aloud
                    assert error_response["payload"]["text_fallback"] == (
                        "Let me explain that step by step."
                    )


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
