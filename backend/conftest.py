"""
Shared pytest fixtures for the Multimodal AI Tutor backend

Keeps the test suite independent from the developer's machine:
- Redis is replaced by an in-memory fakeredis server (no local Redis needed)
- Tests that talk to real paid APIs are marked `live_api` and skipped unless
  real API keys are configured in `.env`

Run the live tests explicitly with: pytest -m live_api
"""

import os
import sys

import pytest
import fakeredis.aioredis
from dotenv import load_dotenv

# Make sure the backend package modules are importable regardless of the cwd
sys.path.insert(0, os.path.dirname(__file__))

# Settings requires these, so seed placeholders before anything imports config.
# Load .env into the environment first: pydantic-settings ranks environment
# variables above the .env file, so seeding unconditionally would mask real
# credentials and silently skip every `live_api` test.
load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))
for _required_key in ("GROQ_API_KEY", "GEMINI_API_KEY", "ELEVENLABS_API_KEY"):
    os.environ.setdefault(_required_key, "your-placeholder-key")

from redis_client import redis_client  # noqa: E402


# Values shipped in .env.template. If the configured key still looks like one of
# these, there is no point in calling the real API.
PLACEHOLDER_MARKERS = ("your-", "-here", "changeme", "xxx")


def _is_placeholder(value: str) -> bool:
    if not value:
        return True
    lowered = value.lower()
    return any(marker in lowered for marker in PLACEHOLDER_MARKERS)


def has_real_api_keys() -> bool:
    """
    True when every third-party API key looks like a real credential.

    Anthropic is excluded: it only backs the design domain, which is optional.
    """
    from config import settings

    return not any(
        _is_placeholder(key)
        for key in (
            settings.groq_api_key,
            settings.gemini_api_key,
            settings.elevenlabs_api_key,
        )
    )


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "live_api: test calls a real third-party API; skipped unless real keys are set",
    )


def pytest_collection_modifyitems(config, items):
    """Skip live API tests when only placeholder keys are available"""
    if has_real_api_keys():
        return

    skip_live = pytest.mark.skip(
        reason="requires real API keys in backend/.env (run with -m live_api once configured)"
    )
    for item in items:
        if "live_api" in item.keywords:
            item.add_marker(skip_live)


@pytest.fixture(autouse=True)
def fake_redis():
    """
    Point the global redis_client at an isolated in-memory Redis.

    A fresh FakeRedis instance per test gives every test a clean keyspace, so
    tests cannot leak session state into each other.
    """
    previous = redis_client._client
    redis_client._client = fakeredis.aioredis.FakeRedis(decode_responses=False)

    yield redis_client._client

    redis_client._client = previous
