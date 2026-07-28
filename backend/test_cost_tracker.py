"""
Tests for API usage and cost tracking (task 15.2)

Covers Requirements 15.7, 15.8
"""

import asyncio
import time
from unittest.mock import MagicMock

import pytest

import cost_tracker as cost_tracker_module
from cost_tracker import CostTracker, estimate_cost


@pytest.fixture
def tracker():
    return CostTracker(daily_limit=5.0, warning_threshold=4.5)


class TestEstimateCost:
    """Per-service pricing produces the expected estimates"""

    def test_whisper_is_billed_per_minute(self):
        assert estimate_cost("whisper", audio_seconds=60) == pytest.approx(0.006)

    def test_gpt4_separates_input_and_output_tokens(self):
        cost = estimate_cost("gpt-4", input_tokens=1000, output_tokens=1000)
        assert cost == pytest.approx(0.03 + 0.06)

    def test_elevenlabs_paid_plan_is_billed_per_character(self):
        assert estimate_cost("elevenlabs-paid", characters=1000) == pytest.approx(0.18)

    def test_elevenlabs_free_tier_costs_nothing(self):
        # The free tier returns 402 rather than billing, so spend is genuinely
        # zero and the reported daily total has to say so.
        assert estimate_cost("elevenlabs", characters=1000) == 0.0

    def test_unknown_service_costs_nothing(self):
        assert estimate_cost("mystery", input_tokens=10_000) == 0.0

    def test_non_numeric_usage_is_ignored(self):
        # SDK mocks and missing usage blocks must not break accounting
        assert estimate_cost("gpt-4", input_tokens=MagicMock()) == 0.0


class TestRecording:
    """Recorded calls roll up into daily totals"""

    def test_daily_cost_starts_at_zero(self, tracker):
        assert tracker.daily_cost == 0.0
        assert tracker.daily_requests == 0

    def test_records_accumulate(self, tracker):
        tracker.record("gpt-4", input_tokens=1000, output_tokens=500)
        tracker.record("whisper", audio_seconds=30)

        assert tracker.daily_requests == 2
        assert tracker.daily_cost > 0

    def test_totals_are_grouped_by_service(self, tracker):
        tracker.record("gpt-4", input_tokens=1000, output_tokens=500)
        tracker.record("gpt-4", input_tokens=500, output_tokens=250)
        tracker.record("whisper", audio_seconds=30)

        totals = tracker.totals_by_service()

        assert totals["gpt-4"].requests == 2
        assert totals["gpt-4"].total_tokens == 2250
        assert totals["whisper"].requests == 1

    def test_records_older_than_24h_are_dropped(self, tracker):
        tracker.record("gpt-4", input_tokens=1000, output_tokens=1000)
        assert tracker.daily_requests == 1

        # Push the record just past the 24 hour window
        tracker._records[0].timestamp = time.time() - cost_tracker_module.DAY_SECONDS - 1

        assert tracker.daily_requests == 0
        assert tracker.daily_cost == 0.0


class TestBudget:
    """The daily budget is monitored and warned about (Requirement 15.8)"""

    def test_not_over_budget_initially(self, tracker):
        assert tracker.over_budget() is False

    def test_warns_once_threshold_is_crossed(self, tracker, caplog):
        # 100k output tokens on gpt-4 is $6.00, past both threshold and limit
        with caplog.at_level("WARNING"):
            tracker.record("gpt-4", output_tokens=100_000)

        assert any("Daily API spend" in message for message in caplog.messages)

    def test_warning_is_not_repeated(self, tracker, caplog):
        with caplog.at_level("WARNING"):
            tracker.record("gpt-4", output_tokens=100_000)
            tracker.record("gpt-4", output_tokens=100_000)

        warnings = [m for m in caplog.messages if "Daily API spend" in m]
        assert len(warnings) == 1

    def test_over_budget_once_limit_is_reached(self, tracker):
        tracker.record("gpt-4", output_tokens=100_000)  # $6.00 > $5.00 limit
        assert tracker.over_budget() is True

    def test_llm_cost_of_100_interactions_is_negligible(self, tracker):
        """
        Speech-to-text and the LLM are not what threatens the budget.

        100 audio-only interactions on gpt-4o cost well under a dollar; the same
        volume on gpt-4 would cost about $4.20 on its own, which is why the agent
        uses gpt-4o.
        """
        for _ in range(100):
            tracker.record("whisper", audio_seconds=10)
            tracker.record("gpt-4o", input_tokens=500, output_tokens=200)

        assert tracker.daily_cost < 0.5, f"daily cost was ${tracker.daily_cost:.2f}"

    def test_tts_dominates_the_cost_of_a_demo(self, tracker):
        """
        On a paid plan text-to-speech is the budget driver, which is what makes
        the phrase cache (task 4.2) load-bearing for Requirement 15.8.

        Measured against the paid rate on purpose: the demo runs on the free
        tier at zero cost, so only `elevenlabs-paid` still exercises the budget
        logic this test exists to protect.
        """
        for _ in range(100):
            tracker.record("elevenlabs-paid", characters=400)

        tts_cost = tracker.daily_cost
        assert tts_cost > 5.0, (
            "Uncached TTS for 100 interactions is expected to exceed the daily "
            f"budget on its own, measured ${tts_cost:.2f}"
        )

    def test_cached_tts_brings_a_demo_under_budget(self, tracker):
        """
        With the phrase cache serving repeated responses, only a fraction of the
        interactions reach ElevenLabs, which puts the demo inside the $5 budget.
        """
        cache_hit_rate = 0.7  # phrases used 3+ times are served from Redis
        billed_calls = int(100 * (1 - cache_hit_rate))

        for _ in range(100):
            tracker.record("whisper", audio_seconds=10)
            tracker.record("gpt-4o", input_tokens=500, output_tokens=200)
        for _ in range(billed_calls):
            tracker.record("elevenlabs-paid", characters=400)

        assert tracker.over_budget() is False, f"daily cost was ${tracker.daily_cost:.2f}"


class TestMetricsReporting:
    """Usage snapshots are logged periodically (Requirement 15.7)"""

    def test_log_metrics_returns_a_snapshot(self, tracker):
        tracker.record("gpt-4", input_tokens=1000, output_tokens=500)

        snapshot = tracker.log_metrics()

        assert snapshot["requests"] == 1
        assert snapshot["tokens"] == 1500
        assert "gpt-4" in snapshot["by_service"]

    @pytest.mark.asyncio
    async def test_reporting_task_starts_and_stops(self, tracker):
        await tracker.start_reporting(interval=0.01)
        assert tracker._report_task is not None

        await asyncio.sleep(0.05)
        await tracker.stop_reporting()

        assert tracker._report_task is None

    @pytest.mark.asyncio
    async def test_starting_twice_reuses_the_same_task(self, tracker):
        await tracker.start_reporting(interval=10)
        first = tracker._report_task

        await tracker.start_reporting(interval=10)
        assert tracker._report_task is first

        await tracker.stop_reporting()

    def test_reset_clears_everything(self, tracker):
        tracker.record("gpt-4", output_tokens=100_000)
        tracker.reset()

        assert tracker.daily_cost == 0.0
        assert tracker.daily_requests == 0
