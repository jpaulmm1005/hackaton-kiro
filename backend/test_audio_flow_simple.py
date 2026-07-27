"""
Simple integration test for audio-only flow without requiring Redis
Tests the wiring of components in Task 14.1
"""

import pytest
import asyncio
import io
import wave
import math
import struct
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime

from models import SessionState, TeachingDomain, ConversationTurn, MessageType


def create_test_audio(duration_seconds: float = 2.0) -> bytes:
    """Create test WAV audio"""
    sample_rate = 16000
    num_samples = int(sample_rate * duration_seconds)
    frequency = 440
    
    samples = []
    for i in range(num_samples):
        value = int(32767.0 * math.sin(2.0 * math.pi * frequency * i / sample_rate))
        samples.append(struct.pack('h', value))
    
    output = io.BytesIO()
    with wave.open(output, 'wb') as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(b''.join(samples))
    
    return output.getvalue()


@pytest.mark.asyncio
async def test_audio_processor_transcription():
    """Test that audio processor correctly transcribes audio"""
    from audio_processor import audio_processor
    
    audio_data = create_test_audio(duration_seconds=2.0)
    
    # Mock WebSocket
    mock_ws = AsyncMock()
    messages = []
    mock_ws.send_json = AsyncMock(side_effect=lambda x: messages.append(x))
    
    # Mock OpenAI client
    with patch.object(audio_processor.client.audio.transcriptions, 'create', new_callable=AsyncMock) as mock_create:
        mock_create.return_value = "Test transcription"
        
        # Create mock session
        session = SessionState(
            session_id="test",
            teaching_domain=TeachingDomain.GENERAL
        )
        
        # Process audio
        transcript = await audio_processor.process(mock_ws, audio_data, session)
        
        assert transcript == "Test transcription"
        assert mock_create.call_count == 1
        
        # Check that transcription message was sent
        transcription_msgs = [m for m in messages if m.get("type") == MessageType.TRANSCRIPTION]
        assert len(transcription_msgs) == 1
        assert transcription_msgs[0]["payload"] == "Test transcription"


@pytest.mark.asyncio
async def test_tutor_agent_response():
    """Test that tutor agent generates appropriate responses"""
    from tutor_agent import tutor_agent
    
    session = SessionState(
        session_id="test",
        teaching_domain=TeachingDomain.MATHEMATICS
    )
    
    # Mock GPT-4 response
    mock_response = MagicMock()
    mock_response.choices = [MagicMock()]
    mock_response.choices[0].message.content = "The answer is 4. Let me explain..."
    mock_response.usage.total_tokens = 50
    
    with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
        mock_create.return_value = mock_response
        
        response = await tutor_agent.generate_response(
            user_input="What is 2+2?",
            session=session
        )
        
        assert response == "The answer is 4. Let me explain..."
        assert mock_create.call_count == 1
        
        # Verify mathematics domain prompt was used
        call_args = mock_create.call_args
        system_msg = call_args.kwargs["messages"][0]["content"]
        assert "mathematics tutor" in system_msg.lower()


@pytest.mark.asyncio
async def test_audio_output_streaming():
    """Test that TTS audio output streams correctly"""
    from audio_output_processor import get_audio_output_processor
    
    audio_output = get_audio_output_processor()
    
    # Mock httpx streaming response
    mock_chunk_1 = b'audio_chunk_1'
    mock_chunk_2 = b'audio_chunk_2'
    
    async def mock_stream(*args, **kwargs):
        yield mock_chunk_1
        yield mock_chunk_2
    
    with patch.object(audio_output, 'generate_speech_stream', side_effect=mock_stream):
        chunks = []
        async for chunk in audio_output.generate_speech_with_retry("Test text", language="en"):
            chunks.append(chunk)
        
        assert len(chunks) == 2
        assert chunks[0] == mock_chunk_1
        assert chunks[1] == mock_chunk_2


@pytest.mark.asyncio
async def test_complete_flow_logic():
    """
    Test the complete audio-only flow logic without Redis:
    Audio → Transcription → Agent → TTS → Output
    
    Requirement 6.1: Complete flow integration
    """
    from audio_processor import audio_processor
    from tutor_agent import tutor_agent
    from audio_output_processor import get_audio_output_processor
    
    # Create test data
    audio_data = create_test_audio(duration_seconds=1.5)
    session = SessionState(
        session_id="flow-test",
        teaching_domain=TeachingDomain.GENERAL
    )
    
    # Mock WebSocket
    mock_ws = AsyncMock()
    json_messages = []
    audio_chunks = []
    
    mock_ws.send_json = AsyncMock(side_effect=lambda x: json_messages.append(x))
    mock_ws.send_bytes = AsyncMock(side_effect=lambda x: audio_chunks.append(x))
    
    # Step 1: Mock audio transcription
    with patch.object(audio_processor.client.audio.transcriptions, 'create', new_callable=AsyncMock) as mock_whisper:
        mock_whisper.return_value = "Hello, how are you?"
        
        # Step 2: Mock agent response
        mock_gpt_response = MagicMock()
        mock_gpt_response.choices = [MagicMock()]
        mock_gpt_response.choices[0].message.content = "I'm doing well, thank you for asking!"
        mock_gpt_response.usage.total_tokens = 40
        
        with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_gpt:
            mock_gpt.return_value = mock_gpt_response
            
            # Step 3: Mock TTS
            mock_audio_chunk = b'tts_audio_data'
            
            async def mock_tts(*args, **kwargs):
                yield mock_audio_chunk
            
            audio_output = get_audio_output_processor()
            with patch.object(audio_output, 'generate_speech_stream', side_effect=mock_tts):
                
                # Execute flow step by step
                
                # 1. Transcribe audio
                transcript = await audio_processor.process(mock_ws, audio_data, session)
                assert transcript == "Hello, how are you?"
                
                # 2. Generate response
                response_text = await tutor_agent.generate_response(transcript, session)
                assert response_text == "I'm doing well, thank you for asking!"
                
                # 3. Convert to speech
                tts_chunks = []
                async for chunk in audio_output.generate_speech_with_retry(response_text, language="en"):
                    tts_chunks.append(chunk)
                    # Simulate sending to client
                    await mock_ws.send_bytes(chunk)
                
                assert len(tts_chunks) == 1
                assert tts_chunks[0] == mock_audio_chunk
                
                # 4. Verify WebSocket messages
                transcription_msgs = [m for m in json_messages if m.get("type") == MessageType.TRANSCRIPTION]
                assert len(transcription_msgs) == 1
                
                # Verify audio chunks sent
                assert len(audio_chunks) == 1
                assert audio_chunks[0] == mock_audio_chunk
                
                # 5. Save to session context
                turn = ConversationTurn(
                    user_message=transcript,
                    agent_response=response_text,
                    timestamp=datetime.utcnow()
                )
                session.add_turn(turn)
                
                assert len(session.context_window) == 1
                assert session.context_window[0].user_message == "Hello, how are you?"
                assert session.context_window[0].agent_response == "I'm doing well, thank you for asking!"


@pytest.mark.asyncio
async def test_session_context_window():
    """Test that session properly manages conversation context"""
    session = SessionState(
        session_id="context-test",
        teaching_domain=TeachingDomain.GENERAL
    )
    
    # Add 25 turns to test sliding window
    for i in range(25):
        turn = ConversationTurn(
            user_message=f"Question {i}",
            agent_response=f"Answer {i}",
            timestamp=datetime.utcnow()
        )
        session.add_turn(turn)
    
    # Should have only 20 turns (first 10 + last 10)
    assert len(session.context_window) == 20
    
    # Verify first 10 are preserved
    assert session.context_window[0].user_message == "Question 0"
    assert session.context_window[9].user_message == "Question 9"
    
    # Verify last 10 are preserved
    assert session.context_window[10].user_message == "Question 15"
    assert session.context_window[19].user_message == "Question 24"


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-s"])
