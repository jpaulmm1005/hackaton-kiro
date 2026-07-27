"""
Tests for per-service rate limiting (task 15.1)

Covers Requirements 15.5, 15.6 and the queue feedback of Requirement 10.5
"""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

import rate_limiter as rate_limiter_module
from rate_limiter import RateLimiter, RateLimitQueueFull


@pytest.fixture
def limiter():
    """A limiter with small limits so tests stay fast"""
    return RateLimiter(max_per_minute=5, soft_limit=3, max_queue_depth=2)


class TestUsageAccounting:
    """The sliding window reflects what was actually sent"""

    @pytest.mark.asyncio
    async def test_usage_starts_at_zero(self, limiter):
        assert limiter.current_usage("openai") == 0

    @pytest.mark.asyncio
    async def test_usage_counts_acquired_slots(self, limiter):
        with patch("asyncio.sleep", new_callable=AsyncMock):
            for _ in range(3):
                await limiter.acquire("openai")

        assert limiter.current_usage("openai") == 3

    @pytest.mark.asyncio
    async def test_services_are_tracked_independently(self, limiter):
        with patch("asyncio.sleep", new_callable=AsyncMock):
            await limiter.acquire("openai")
            await limiter.acquire("elevenlabs")

        assert limiter.current_usage("openai") == 1
        assert limiter.current_usage("elevenlabs") == 1

    @pytest.mark.asyncio
    async def test_old_calls_leave_the_window(self, limiter):
        with patch("asyncio.sleep", new_callable=AsyncMock):
            await limiter.acquire("openai")

        # Move every recorded call one full window into the past
        calls = limiter._calls["openai"]
        calls[0] -= rate_limiter_module.WINDOW_SECONDS + 1

        assert limiter.current_usage("openai") == 0


class TestSoftLimit:
    """Requests are delayed once the service passes the soft limit (Req 15.6)"""

    @pytest.mark.asyncio
    async def test_no_delay_below_soft_limit(self, limiter):
        delays = []

        async def fake_sleep(seconds):
            delays.append(seconds)

        with patch("asyncio.sleep", side_effect=fake_sleep):
            await limiter.acquire("openai")
            await limiter.acquire("openai")

        assert delays == []

    @pytest.mark.asyncio
    async def test_delays_once_soft_limit_is_reached(self, limiter):
        delays = []

        async def fake_sleep(seconds):
            delays.append(seconds)

        with patch("asyncio.sleep", side_effect=fake_sleep):
            for _ in range(4):  # soft_limit is 3
                await limiter.acquire("openai")

        assert rate_limiter_module.SOFT_LIMIT_DELAY_SECONDS in delays


class TestHardLimit:
    """A service never exceeds its requests-per-minute cap (Req 15.5)"""

    @pytest.mark.asyncio
    async def test_waits_for_the_window_to_free_a_slot(self, limiter):
        waits = []

        async def fake_sleep(seconds):
            waits.append(seconds)
            # Simulate the window advancing so the loop can make progress
            for index in range(len(limiter._calls["openai"])):
                limiter._calls["openai"][index] -= seconds

        with patch("asyncio.sleep", side_effect=fake_sleep):
            for _ in range(5):  # fills the window
                await limiter.acquire("openai")

            assert limiter.current_usage("openai") == 5
            await limiter.acquire("openai")

        # The last acquire had to wait for the oldest call to age out
        assert any(w > rate_limiter_module.SOFT_LIMIT_DELAY_SECONDS for w in waits)

    @pytest.mark.asyncio
    async def test_estimated_wait_is_zero_below_the_limit(self, limiter):
        with patch("asyncio.sleep", new_callable=AsyncMock):
            await limiter.acquire("openai")

        assert limiter.estimated_wait("openai") == 0.0

    @pytest.mark.asyncio
    async def test_estimated_wait_is_positive_at_the_limit(self, limiter):
        with patch("asyncio.sleep", new_callable=AsyncMock):
            for _ in range(5):
                await limiter.acquire("openai")

        assert limiter.estimated_wait("openai") > 0


class TestQueueDepth:
    """Callers are rejected with a wait estimate when the queue is full (Req 10.5)"""

    @pytest.mark.asyncio
    async def test_rejects_when_queue_is_full(self, limiter):
        # Pretend the maximum number of callers are already waiting
        limiter._queued["openai"] = limiter.max_queue_depth

        with pytest.raises(RateLimitQueueFull) as excinfo:
            await limiter.acquire("openai")

        assert excinfo.value.service == "openai"
        assert excinfo.value.queue_depth == limiter.max_queue_depth

    @pytest.mark.asyncio
    async def test_error_reports_an_estimated_wait(self, limiter):
        with patch("asyncio.sleep", new_callable=AsyncMock):
            for _ in range(5):
                await limiter.acquire("openai")

        limiter._queued["openai"] = limiter.max_queue_depth

        with pytest.raises(RateLimitQueueFull) as excinfo:
            await limiter.acquire("openai")

        assert excinfo.value.estimated_wait > 0
        assert "wait" in str(excinfo.value).lower()

    @pytest.mark.asyncio
    async def test_queue_depth_returns_to_zero_after_acquire(self, limiter):
        with patch("asyncio.sleep", new_callable=AsyncMock):
            await limiter.acquire("openai")

        assert limiter.queue_depth("openai") == 0


class TestReset:
    """The limiter can be cleared between runs"""

    @pytest.mark.asyncio
    async def test_reset_clears_a_single_service(self, limiter):
        with patch("asyncio.sleep", new_callable=AsyncMock):
            await limiter.acquire("openai")
            await limiter.acquire("elevenlabs")

        limiter.reset("openai")

        assert limiter.current_usage("openai") == 0
        assert limiter.current_usage("elevenlabs") == 1

    @pytest.mark.asyncio
    async def test_reset_clears_everything(self, limiter):
        with patch("asyncio.sleep", new_callable=AsyncMock):
            await limiter.acquire("openai")
            await limiter.acquire("elevenlabs")

        limiter.reset()

        assert limiter.current_usage("openai") == 0
        assert limiter.current_usage("elevenlabs") == 0
