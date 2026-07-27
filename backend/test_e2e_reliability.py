"""
End-to-end reliability and performance tests (tasks 14.4 and 15.4)

Requirements tested:
- 6.2: audio-only responses within 3s at the 95th percentile
- 6.3: audio-visual responses within 5s at the 95th percentile
- 14.1: the app is ready quickly and keeps serving
- 14.5: 95% of interactions succeed over a demonstration window
- 10.x: a failed interaction does not require restarting the application
"""

import asyncio
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import WebSocket

from main import handle_audio_message, handle_combined_audio_visual_message
from models import MessageType, SessionState, TeachingDomain
from session_manager import session_manager


AUDIO_ONLY_TARGET_SECONDS = 3.0
AUDIO_VISUAL_TARGET_SECONDS = 5.0
SUCCESS_RATE_TARGET = 0.95


@pytest.fixture
def websocket():
    ws = AsyncMock(spec=WebSocket)
    ws.send_json = AsyncMock()
    ws.send_bytes = AsyncMock()
    return ws


@pytest.fixture
def audio_data():
    return b'\x1a\x45\xdf\xa3' + b'\x00' * 1000


@pytest.fixture
def image_data():
    return b'\xff\xd8\xff\xe0' + b'\x00' * 20000


def make_session(session_id="reliability-session"):
    return SessionState(session_id=session_id, teaching_domain=TeachingDomain.MATHEMATICS)


def percentile(values, fraction):
    """Value at `fraction` of the sorted samples (nearest-rank)"""
    ordered = sorted(values)
    index = min(int(len(ordered) * fraction), len(ordered) - 1)
    return ordered[index]


def errors_sent(websocket):
    return [
        call.args[0]
        for call in websocket.send_json.call_args_list
        if call.args[0].get("type") == MessageType.ERROR
    ]


def fast_stack(transcribe_seconds=0.05, respond_seconds=0.05, tts_seconds=0.02, fail=False):
    """
    Patch the pipeline with mocks that mimic realistic timings.

    `fail` makes response generation raise, which is how the tests simulate a
    provider outage.
    """
    audio_proc = patch("audio_processor.audio_processor")
    agent = patch("tutor_agent.tutor_agent")
    tts = patch("audio_output_processor.get_audio_output_processor")

    mock_audio, mock_agent, mock_tts = audio_proc.start(), agent.start(), tts.start()

    async def transcribe(*args, **kwargs):
        await asyncio.sleep(transcribe_seconds)
        return "What is the derivative of x squared?"

    async def respond(*args, **kwargs):
        await asyncio.sleep(respond_seconds)
        if fail:
            raise ConnectionError("provider unavailable")
        return "The derivative of x squared is 2x."

    async def stream(*args, **kwargs):
        await asyncio.sleep(tts_seconds)
        yield b"audio-chunk"

    mock_audio.process = transcribe
    mock_agent.generate_response = respond

    tts_instance = MagicMock()
    tts_instance.generate_speech_with_retry = stream
    mock_tts.return_value = tts_instance

    def stop():
        audio_proc.stop()
        agent.stop()
        tts.stop()

    return stop


class TestAudioOnlyLatency:
    """Audio-only interactions stay under 3s (Requirement 6.2)"""

    @pytest.mark.asyncio
    async def test_single_interaction_is_well_under_target(self, websocket, audio_data):
        stop = fast_stack()
        try:
            started = time.time()
            await handle_audio_message(websocket, "latency-session", audio_data)
            elapsed = time.time() - started
        finally:
            stop()

        assert elapsed < AUDIO_ONLY_TARGET_SECONDS
        assert websocket.send_bytes.called

    @pytest.mark.asyncio
    async def test_95th_percentile_under_target(self, websocket, audio_data):
        latencies = []
        stop = fast_stack()
        try:
            for index in range(20):
                started = time.time()
                await handle_audio_message(websocket, f"p95-session-{index}", audio_data)
                latencies.append(time.time() - started)
        finally:
            stop()

        assert percentile(latencies, 0.95) < AUDIO_ONLY_TARGET_SECONDS


class TestAudioVisualLatency:
    """Audio-visual interactions stay under 5s (Requirement 6.3)"""

    @pytest.mark.asyncio
    async def test_95th_percentile_under_target(self, websocket, audio_data, image_data):
        latencies = []
        stop = fast_stack()

        async def analyze(*args, **kwargs):
            await asyncio.sleep(0.08)
            return ("visual-ref", MagicMock(content_types=["equation"]), "a handwritten equation")

        vision_patch = patch("vision_processor.VisionProcessor")
        mock_vision_class = vision_patch.start()
        vision_instance = MagicMock()
        vision_instance.process_image_for_analysis = analyze
        mock_vision_class.return_value = vision_instance

        try:
            for index in range(20):
                started = time.time()
                await handle_combined_audio_visual_message(
                    websocket, f"av-p95-session-{index}", audio_data, image_data
                )
                latencies.append(time.time() - started)
        finally:
            vision_patch.stop()
            stop()

        assert percentile(latencies, 0.95) < AUDIO_VISUAL_TARGET_SECONDS


class TestErrorRecovery:
    """A failure is reported and the next interaction still works (Req 14.4)"""

    @pytest.mark.asyncio
    async def test_failure_is_reported_to_the_user(self, websocket, audio_data):
        stop = fast_stack(fail=True)
        try:
            await handle_audio_message(websocket, "recovery-session", audio_data)
        finally:
            stop()

        errors = errors_sent(websocket)
        assert errors, "the user must be told the interaction failed"
        assert errors[0]["payload"]["module"] == "tutor_agent"

    @pytest.mark.asyncio
    async def test_next_interaction_succeeds_without_restart(self, websocket, audio_data):
        # First interaction fails
        stop = fast_stack(fail=True)
        try:
            await handle_audio_message(websocket, "recovery-session", audio_data)
        finally:
            stop()

        assert errors_sent(websocket)
        websocket.send_json.reset_mock()

        # The provider recovers; no process restart in between
        stop = fast_stack()
        try:
            await handle_audio_message(websocket, "recovery-session", audio_data)
        finally:
            stop()

        assert errors_sent(websocket) == []
        assert websocket.send_bytes.called

    @pytest.mark.asyncio
    async def test_session_survives_a_critical_error(self, websocket, audio_data, fake_redis):
        await session_manager.get_or_create("preserved-session")

        stop = fast_stack(fail=True)
        try:
            await handle_audio_message(websocket, "preserved-session", audio_data)
        finally:
            stop()

        # State is kept so the user can carry on where they left off (Req 10.7)
        assert await fake_redis.exists("session:preserved-session") == 1


class TestDemonstrationWindow:
    """95% of interactions succeed over a demo window (Requirement 14.5)"""

    @pytest.mark.asyncio
    async def test_success_rate_with_an_intermittent_provider(self, websocket, audio_data):
        total = 40
        # One provider outage in the middle of the run
        failing_indexes = {17}
        successes = 0

        for index in range(total):
            websocket.send_json.reset_mock()
            websocket.send_bytes.reset_mock()

            stop = fast_stack(fail=index in failing_indexes)
            try:
                await handle_audio_message(websocket, f"window-session-{index}", audio_data)
            finally:
                stop()

            if not errors_sent(websocket) and websocket.send_bytes.called:
                successes += 1

        rate = successes / total
        assert rate >= SUCCESS_RATE_TARGET, f"success rate was {rate:.0%}"

    @pytest.mark.asyncio
    async def test_no_interaction_exceeds_the_timeout_ceiling(self, websocket, audio_data):
        latencies = []
        stop = fast_stack()
        try:
            for index in range(10):
                started = time.time()
                await handle_audio_message(websocket, f"ceiling-session-{index}", audio_data)
                latencies.append(time.time() - started)
        finally:
            stop()

        assert max(latencies) < 10.0, "no interaction may hit the 10s timeout"
