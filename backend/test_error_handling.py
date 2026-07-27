"""
Tests for the shared error handling utilities (task 14.3)

Covers Requirements 10.2, 10.3, 10.4, 10.7, 10.8
"""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

import error_handling
from error_handling import (
    CRITICAL_ERROR_TTL_SECONDS,
    MAX_RETRY_ATTEMPTS,
    error_payload,
    log_error,
    preserve_session,
    sanitize,
    send_error,
    user_message,
    with_retry,
)
from models import MessageType
from session_manager import session_manager


class TestSanitize:
    """Sensitive values must never reach the log file (Requirement 10.8)"""

    def test_redacts_openai_style_key(self):
        assert "sk-abcdef1234567890" not in sanitize("failed with key sk-abcdef1234567890")
        assert "[REDACTED]" in sanitize("failed with key sk-abcdef1234567890")

    def test_redacts_authorization_header(self):
        assert "[REDACTED]" in sanitize("Authorization: Bearer abc.def.ghi")

    def test_redacts_api_key_assignment(self):
        assert "supersecret" not in sanitize("api_key=supersecret")

    def test_truncates_long_messages(self):
        assert len(sanitize("x" * 5000)) <= 303

    def test_collapses_newlines(self):
        assert "\n" not in sanitize("line one\nline two")


class TestLogError:
    """Errors are appended to a local file with structured fields"""

    def test_writes_record_with_module_and_type(self, tmp_path):
        log_file = tmp_path / "errors.log"
        with patch.object(error_handling, "LOG_DIR", tmp_path), \
             patch.object(error_handling, "LOG_FILE", log_file):
            log_error("audio_processor", "TranscriptionError", "boom", "session-1")

        content = log_file.read_text(encoding="utf-8")
        assert "audio_processor" in content
        assert "TranscriptionError" in content
        assert "session=session-1" in content

    def test_never_raises_when_log_is_unwritable(self, tmp_path):
        unwritable = tmp_path / "nope" / "errors.log"
        with patch.object(error_handling, "LOG_DIR", unwritable), \
             patch.object(error_handling, "LOG_FILE", unwritable):
            # LOG_DIR points at a file path, so mkdir/open fail; must stay silent
            log_error("vision_processor", "AnalysisError", "boom")


class TestUserMessages:
    """Each module reports a clear, human message (Requirement 10.4)"""

    def test_known_module_has_specific_message(self):
        assert "audio" in user_message("audio_processor").lower()

    def test_unknown_module_falls_back(self):
        assert user_message("mystery_module")

    def test_payload_includes_module_and_error_type(self, tmp_path):
        with patch.object(error_handling, "LOG_DIR", tmp_path), \
             patch.object(error_handling, "LOG_FILE", tmp_path / "errors.log"):
            payload = error_payload("tutor_agent", ValueError("bad"), "session-1")

        assert payload["module"] == "tutor_agent"
        assert payload["error_type"] == "ValueError"
        assert payload["message"]

    @pytest.mark.asyncio
    async def test_send_error_emits_error_message(self, tmp_path):
        websocket = AsyncMock()
        with patch.object(error_handling, "LOG_DIR", tmp_path), \
             patch.object(error_handling, "LOG_FILE", tmp_path / "errors.log"):
            await send_error(
                websocket,
                module="audio_output_processor",
                error=RuntimeError("tts down"),
                text_fallback="here is the text",
            )

        sent = websocket.send_json.call_args.args[0]
        assert sent["type"] == MessageType.ERROR
        assert sent["payload"]["text_fallback"] == "here is the text"


class TestWithRetry:
    """Transient API failures are retried with exponential backoff (Req 10.2)"""

    @pytest.mark.asyncio
    async def test_returns_result_without_retrying_on_success(self):
        calls = []

        async def operation():
            calls.append(1)
            return "ok"

        assert await with_retry(operation, module="tutor_agent") == "ok"
        assert len(calls) == 1

    @pytest.mark.asyncio
    async def test_retries_until_success(self):
        attempts = []

        async def flaky():
            attempts.append(1)
            if len(attempts) < 3:
                raise ConnectionError("temporary")
            return "recovered"

        with patch("asyncio.sleep", new_callable=AsyncMock):
            assert await with_retry(flaky, module="tutor_agent") == "recovered"
        assert len(attempts) == 3

    @pytest.mark.asyncio
    async def test_gives_up_after_five_attempts(self):
        attempts = []

        async def always_fails():
            attempts.append(1)
            raise ConnectionError("down")

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with pytest.raises(ConnectionError):
                await with_retry(always_fails, module="tutor_agent")

        assert len(attempts) == MAX_RETRY_ATTEMPTS

    @pytest.mark.asyncio
    async def test_backoff_grows_exponentially_and_caps(self):
        delays = []

        async def fake_sleep(seconds):
            delays.append(seconds)

        async def always_fails():
            raise ConnectionError("down")

        with patch("asyncio.sleep", side_effect=fake_sleep):
            with pytest.raises(ConnectionError):
                await with_retry(always_fails, module="tutor_agent", max_attempts=6)

        assert delays == [1.0, 2.0, 4.0, 8.0, 16.0]

    @pytest.mark.asyncio
    async def test_does_not_retry_unlisted_exceptions(self):
        attempts = []

        async def bad_input():
            attempts.append(1)
            raise ValueError("not transient")

        with pytest.raises(ValueError):
            await with_retry(bad_input, module="tutor_agent", retry_on=(ConnectionError,))

        assert len(attempts) == 1


class TestPreserveSession:
    """Session state survives a critical error for 24 hours (Requirement 10.7)"""

    @pytest.mark.asyncio
    async def test_extends_ttl_of_existing_session(self, fake_redis):
        await session_manager.get_or_create("session-to-preserve")

        assert await preserve_session("session-to-preserve") is True

        ttl = await fake_redis.ttl("session:session-to-preserve")
        assert ttl > CRITICAL_ERROR_TTL_SECONDS - 60

    @pytest.mark.asyncio
    async def test_returns_false_when_session_is_gone(self):
        assert await preserve_session("session-that-never-existed") is False
