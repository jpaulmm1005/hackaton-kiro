"""
Tests for the latency watchdog (task 14.3)

Covers Requirements 6.4 (progress indicator) and 6.5 (timeout error)
"""

import asyncio
from unittest.mock import AsyncMock

import pytest

from latency_monitor import LatencyWatchdog
from models import MessageType


def sent_messages(websocket):
    return [call.args[0] for call in websocket.send_json.call_args_list]


@pytest.fixture
def websocket():
    return AsyncMock()


class TestProgressIndicator:
    """The client is told we're still working once the threshold passes"""

    @pytest.mark.asyncio
    async def test_nothing_is_sent_for_a_fast_interaction(self, websocket):
        async with LatencyWatchdog(websocket, "audio_handler", progress_after=0.2):
            await asyncio.sleep(0.01)

        assert sent_messages(websocket) == []

    @pytest.mark.asyncio
    async def test_progress_is_sent_after_the_threshold(self, websocket):
        async with LatencyWatchdog(websocket, "audio_handler", progress_after=0.05) as watchdog:
            await asyncio.sleep(0.15)
            assert watchdog.progress_sent is True

        messages = sent_messages(websocket)
        assert len(messages) == 1
        assert messages[0]["type"] == MessageType.INFO
        assert messages[0]["payload"]["message"] == "Processing..."

    @pytest.mark.asyncio
    async def test_progress_status_is_configurable(self, websocket):
        async with LatencyWatchdog(
            websocket,
            "combined_handler",
            progress_after=0.05,
            progress_status="generating_response",
        ):
            await asyncio.sleep(0.15)

        assert sent_messages(websocket)[0]["payload"]["status"] == "generating_response"

    @pytest.mark.asyncio
    async def test_progress_is_sent_only_once(self, websocket):
        async with LatencyWatchdog(websocket, "audio_handler", progress_after=0.05, timeout_after=10):
            await asyncio.sleep(0.3)

        assert len(sent_messages(websocket)) == 1


class TestTimeout:
    """A stuck interaction surfaces an error (Requirement 6.5)"""

    @pytest.mark.asyncio
    async def test_timeout_error_is_sent_after_the_ceiling(self, websocket, tmp_path):
        watchdog = LatencyWatchdog(
            websocket,
            "audio_handler",
            progress_after=0.05,
            timeout_after=0.1,
            session_id="session-1",
        )

        async with watchdog:
            await asyncio.sleep(0.25)
            assert watchdog.timed_out is True

        messages = sent_messages(websocket)
        assert messages[0]["type"] == MessageType.INFO
        assert messages[1]["type"] == MessageType.ERROR
        assert messages[1]["payload"]["error_type"] == "response_timeout"

    @pytest.mark.asyncio
    async def test_not_timed_out_before_the_ceiling(self, websocket):
        watchdog = LatencyWatchdog(
            websocket, "audio_handler", progress_after=0.05, timeout_after=5.0
        )

        async with watchdog:
            await asyncio.sleep(0.1)
            assert watchdog.timed_out is False


class TestLifecycle:
    """Starting and stopping the watchdog is safe in every order"""

    @pytest.mark.asyncio
    async def test_stop_cancels_the_pending_notification(self, websocket):
        watchdog = LatencyWatchdog(websocket, "audio_handler", progress_after=0.1)
        await watchdog.start()
        await watchdog.stop()
        await asyncio.sleep(0.2)

        assert sent_messages(websocket) == []

    @pytest.mark.asyncio
    async def test_stop_is_idempotent(self, websocket):
        watchdog = LatencyWatchdog(websocket, "audio_handler", progress_after=0.1)
        await watchdog.start()
        await watchdog.stop()
        await watchdog.stop()

    @pytest.mark.asyncio
    async def test_elapsed_tracks_time_since_start(self, websocket):
        watchdog = LatencyWatchdog(websocket, "audio_handler", progress_after=5.0)
        assert watchdog.elapsed == 0.0

        await watchdog.start()
        await asyncio.sleep(0.05)
        assert watchdog.elapsed > 0
        await watchdog.stop()

    @pytest.mark.asyncio
    async def test_a_broken_socket_does_not_propagate(self, websocket):
        websocket.send_json.side_effect = RuntimeError("socket closed")

        async with LatencyWatchdog(websocket, "audio_handler", progress_after=0.05):
            await asyncio.sleep(0.15)

        # The handler must survive a dead connection
        assert websocket.send_json.called
