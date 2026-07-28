"""
API usage and cost tracking

Implements task 15.2:
- Usage metrics (request count, token count, estimated cost) logged every 60s
  (Requirement 15.7)
- Cumulative cost over a rolling 24-hour period
- Warning once the daily budget threshold is reached (Requirement 15.8)

Prices are estimates used for budgeting, not billing. Update PRICING when the
providers change their published rates.
"""

import asyncio
import logging
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List

from config import settings

logger = logging.getLogger(__name__)

DAY_SECONDS = 24 * 60 * 60
REPORT_INTERVAL_SECONDS = 60.0


@dataclass(frozen=True)
class ServicePricing:
    """Unit prices for one API service (USD)"""
    per_1k_input_tokens: float = 0.0
    per_1k_output_tokens: float = 0.0
    per_1k_characters: float = 0.0
    per_audio_minute: float = 0.0
    per_image: float = 0.0


# Published list prices as of the 2025 provider pricing pages
PRICING: Dict[str, ServicePricing] = {
    "whisper": ServicePricing(per_audio_minute=0.006),
    "gpt-4": ServicePricing(per_1k_input_tokens=0.03, per_1k_output_tokens=0.06),
    "gpt-4o": ServicePricing(per_1k_input_tokens=0.0025, per_1k_output_tokens=0.01),
    "gpt-4v": ServicePricing(
        per_1k_input_tokens=0.01, per_1k_output_tokens=0.03, per_image=0.00765
    ),
    # Paid-plan rate, kept for anyone who upgrades. The demo runs on the free
    # tier, which cannot bill: it stops serving with a 402 instead. Recording
    # the paid rate reported $0.30 of spend that never happened.
    "elevenlabs-paid": ServicePricing(per_1k_characters=0.18),
    "elevenlabs": ServicePricing(),
    "claude": ServicePricing(per_1k_input_tokens=0.003, per_1k_output_tokens=0.015),
    # Free-tier providers. Priced at zero deliberately rather than left to the
    # default, so a missing entry stays distinguishable from a genuinely free
    # call when reading the usage report.
    "whisper-large-v3-turbo": ServicePricing(),
    "llama-3.3-70b-versatile": ServicePricing(),
    "gemini-3.1-flash-lite": ServicePricing(),
}
DEFAULT_PRICING = ServicePricing()


@dataclass
class UsageRecord:
    """A single billable API call"""
    timestamp: float
    service: str
    input_tokens: int = 0
    output_tokens: int = 0
    characters: int = 0
    audio_seconds: float = 0.0
    images: int = 0
    cost: float = 0.0


@dataclass
class ServiceTotals:
    """Aggregated usage for one service"""
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost: float = 0.0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


def _num(value) -> float:
    """
    Coerce a usage counter to a number.

    SDK responses do not always carry a usage block, and tests hand us mocks,
    so anything that is not a real number counts as zero rather than blowing up
    the request it was meant to measure.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    return float(value)


def estimate_cost(
    service: str,
    input_tokens: int = 0,
    output_tokens: int = 0,
    characters: int = 0,
    audio_seconds: float = 0.0,
    images: int = 0,
) -> float:
    """Estimated USD cost of a single call to `service`"""
    pricing = PRICING.get(service, DEFAULT_PRICING)
    input_tokens = _num(input_tokens)
    output_tokens = _num(output_tokens)
    characters = _num(characters)
    audio_seconds = _num(audio_seconds)
    images = _num(images)
    return (
        (input_tokens / 1000) * pricing.per_1k_input_tokens
        + (output_tokens / 1000) * pricing.per_1k_output_tokens
        + (characters / 1000) * pricing.per_1k_characters
        + (audio_seconds / 60) * pricing.per_audio_minute
        + images * pricing.per_image
    )


class CostTracker:
    """
    Records API usage and keeps a rolling 24-hour cost total.

    Records older than 24 hours are dropped, so `daily_cost` always answers
    "how much have we spent in the last day".
    """

    def __init__(self, daily_limit: float = None, warning_threshold: float = None):
        self.daily_limit = daily_limit if daily_limit is not None else settings.daily_cost_limit
        self.warning_threshold = (
            warning_threshold if warning_threshold is not None else settings.cost_warning_threshold
        )

        self._records: List[UsageRecord] = []
        self._warned = False
        self._report_task = None

    def _prune(self, now: float = None) -> None:
        now = now if now is not None else time.time()
        cutoff = now - DAY_SECONDS
        self._records = [r for r in self._records if r.timestamp > cutoff]

    def record(
        self,
        service: str,
        input_tokens: int = 0,
        output_tokens: int = 0,
        characters: int = 0,
        audio_seconds: float = 0.0,
        images: int = 0,
    ) -> UsageRecord:
        """Record one API call and return the resulting usage record"""
        cost = estimate_cost(
            service,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            characters=characters,
            audio_seconds=audio_seconds,
            images=images,
        )
        record = UsageRecord(
            timestamp=time.time(),
            service=service,
            input_tokens=int(_num(input_tokens)),
            output_tokens=int(_num(output_tokens)),
            characters=int(_num(characters)),
            audio_seconds=_num(audio_seconds),
            images=int(_num(images)),
            cost=cost,
        )
        self._records.append(record)
        self._prune(record.timestamp)
        self._check_budget()
        return record

    @property
    def daily_cost(self) -> float:
        """Total estimated spend over the last 24 hours"""
        self._prune()
        return sum(record.cost for record in self._records)

    @property
    def daily_requests(self) -> int:
        """Number of API calls made over the last 24 hours"""
        self._prune()
        return len(self._records)

    def totals_by_service(self) -> Dict[str, ServiceTotals]:
        """Per-service aggregates for the last 24 hours"""
        self._prune()
        totals: Dict[str, ServiceTotals] = defaultdict(ServiceTotals)
        for record in self._records:
            entry = totals[record.service]
            entry.requests += 1
            entry.input_tokens += record.input_tokens
            entry.output_tokens += record.output_tokens
            entry.cost += record.cost
        return dict(totals)

    def over_budget(self) -> bool:
        """True once the 24-hour spend reached the configured limit"""
        return self.daily_cost >= self.daily_limit

    def _check_budget(self) -> None:
        """Warn once per budget period when spend crosses the threshold"""
        cost = self.daily_cost

        if cost >= self.warning_threshold and not self._warned:
            self._warned = True
            logger.warning(
                f"Daily API spend reached ${cost:.2f} "
                f"(threshold ${self.warning_threshold:.2f}, limit ${self.daily_limit:.2f})"
            )
        elif cost < self.warning_threshold:
            # Spend fell out of the rolling window, re-arm the warning
            self._warned = False

    def log_metrics(self) -> dict:
        """Log a usage snapshot and return it (Requirement 15.7)"""
        totals = self.totals_by_service()
        snapshot = {
            "requests": self.daily_requests,
            "tokens": sum(t.total_tokens for t in totals.values()),
            "cost": round(self.daily_cost, 4),
            "by_service": {
                name: {
                    "requests": t.requests,
                    "tokens": t.total_tokens,
                    "cost": round(t.cost, 4),
                }
                for name, t in totals.items()
            },
        }
        logger.info(
            f"API usage (24h): {snapshot['requests']} requests, "
            f"{snapshot['tokens']} tokens, ${snapshot['cost']:.4f}"
        )
        return snapshot

    async def start_reporting(self, interval: float = REPORT_INTERVAL_SECONDS) -> None:
        """Start the periodic metrics logger (Requirement 15.7)"""
        if self._report_task and not self._report_task.done():
            return

        async def _loop():
            while True:
                await asyncio.sleep(interval)
                try:
                    self.log_metrics()
                except Exception as exc:
                    logger.warning(f"Could not log usage metrics: {exc}")

        self._report_task = asyncio.create_task(_loop())
        logger.info(f"Cost reporting started ({interval:.0f}s interval)")

    async def stop_reporting(self) -> None:
        """Stop the periodic metrics logger"""
        if self._report_task and not self._report_task.done():
            self._report_task.cancel()
            try:
                await self._report_task
            except asyncio.CancelledError:
                pass
        self._report_task = None

    def reset(self) -> None:
        """Drop all recorded usage (used by tests)"""
        self._records.clear()
        self._warned = False


# Global tracker shared by every processor
cost_tracker = CostTracker()
