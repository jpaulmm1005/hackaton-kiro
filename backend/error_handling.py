"""
Shared error handling utilities

Implements task 14.3:
- Retry with exponential backoff for third-party API failures (Req 10.2, 10.3)
- Consistent, user-facing error messages per module (Req 10.1, 10.4)
- Session preservation for 24 hours after a critical error (Req 10.7)
- Error logging to a local file with no sensitive data (Req 10.8)
"""

import asyncio
import logging
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional, Tuple, Type, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")

# Retry policy: 5 attempts with backoff 1s, 2s, 4s, 8s, 16s (Requirement 10.2)
MAX_RETRY_ATTEMPTS = 5
INITIAL_BACKOFF_SECONDS = 1.0
MAX_BACKOFF_SECONDS = 16.0

# Session state is kept for 24 hours after a critical error (Requirement 10.7)
CRITICAL_ERROR_TTL_SECONDS = 24 * 60 * 60

LOG_DIR = Path(os.getenv("ERROR_LOG_DIR", Path(__file__).parent / "logs"))
LOG_FILE = LOG_DIR / "errors.log"

# Patterns that must never reach the log file
_SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{8,}"),          # OpenAI / Anthropic style keys
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]+"),   # Authorization headers
    re.compile(r"(?i)(api[_-]?key\S{0,3}\s*[=:]\s*)\S+"),
]

# Human-readable message per module, used when an error reaches the user
MODULE_MESSAGES = {
    "audio_processor": "We couldn't understand the audio. Please try speaking again.",
    "audio_output_processor": "Speech synthesis failed. Showing the text response instead.",
    "vision_processor": "We couldn't analyze the screenshot. Try capturing it again.",
    "tutor_agent": "The tutor couldn't generate a response. Please try again.",
    "session_manager": "We couldn't load your session. Your progress has been preserved.",
    "rate_limiter": "Too many requests right now. Please wait a moment.",
}
DEFAULT_MODULE_MESSAGE = "Something went wrong. Please try again."


def sanitize(text: str, max_length: int = 300) -> str:
    """Strip credentials from a message and cap its length before logging"""
    cleaned = str(text)
    for pattern in _SECRET_PATTERNS:
        cleaned = pattern.sub("[REDACTED]", cleaned)
    cleaned = cleaned.replace("\n", " ").replace("\r", " ")
    if len(cleaned) > max_length:
        cleaned = cleaned[:max_length] + "..."
    return cleaned


def log_error(
    module: str,
    error_type: str,
    message: str = "",
    session_id: Optional[str] = None,
) -> None:
    """
    Append an error record to the local log file (Requirement 10.8).

    Only the timestamp, module, error type and a sanitized message are written.
    Audio, images, transcripts and API keys never reach this file.
    """
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        record = (
            f"{datetime.utcnow().isoformat()}Z\t"
            f"{module}\t"
            f"{error_type}\t"
            f"session={session_id or '-'}\t"
            f"{sanitize(message)}\n"
        )
        with open(LOG_FILE, "a", encoding="utf-8") as handle:
            handle.write(record)
    except Exception as exc:  # logging must never break the request
        logger.warning(f"Could not write to error log: {exc}")


def user_message(module: str) -> str:
    """User-facing message for a failing module (Requirement 10.4)"""
    return MODULE_MESSAGES.get(module, DEFAULT_MODULE_MESSAGE)


def error_payload(
    module: str,
    error: Exception,
    session_id: Optional[str] = None,
    text_fallback: Optional[str] = None,
    message: Optional[str] = None,
) -> dict:
    """
    Build a WebSocket error payload and log the error.

    Returns the payload so callers can send it with their own message type.
    """
    error_type = type(error).__name__
    log_error(module, error_type, str(error), session_id)

    payload = {
        "module": module,
        "error_type": error_type,
        "message": message or user_message(module),
    }
    if text_fallback:
        payload["text_fallback"] = text_fallback
    return payload


async def send_error(
    websocket,
    module: str,
    error: Exception,
    session_id: Optional[str] = None,
    text_fallback: Optional[str] = None,
    message: Optional[str] = None,
) -> None:
    """Send a consistent error message to the client and log it"""
    from models import MessageType

    await websocket.send_json({
        "type": MessageType.ERROR,
        "payload": error_payload(
            module=module,
            error=error,
            session_id=session_id,
            text_fallback=text_fallback,
            message=message,
        ),
    })


async def with_retry(
    operation: Callable[[], Awaitable[T]],
    module: str,
    max_attempts: int = MAX_RETRY_ATTEMPTS,
    retry_on: Tuple[Type[Exception], ...] = (Exception,),
    session_id: Optional[str] = None,
) -> T:
    """
    Run an async operation, retrying transient failures with exponential backoff.

    Backoff grows 1s → 2s → 4s → 8s → 16s and is capped at MAX_BACKOFF_SECONDS
    (Requirements 10.2, 10.3).

    Args:
        operation: zero-argument coroutine factory to execute
        module: module name used for logging
        max_attempts: total attempts, including the first one
        retry_on: exception types that should be retried
        session_id: optional session id for the log record

    Returns:
        The operation's result

    Raises:
        The last exception if every attempt fails
    """
    last_error: Optional[Exception] = None

    for attempt in range(max_attempts):
        try:
            return await operation()
        except retry_on as exc:
            last_error = exc
            log_error(module, type(exc).__name__, f"attempt {attempt + 1}: {exc}", session_id)

            if attempt == max_attempts - 1:
                break

            backoff = min(INITIAL_BACKOFF_SECONDS * (2 ** attempt), MAX_BACKOFF_SECONDS)
            logger.warning(
                f"{module} attempt {attempt + 1}/{max_attempts} failed, retrying in {backoff}s"
            )
            await asyncio.sleep(backoff)

    assert last_error is not None
    logger.error(f"{module} failed after {max_attempts} attempts")
    raise last_error


async def preserve_session(session_id: str) -> bool:
    """
    Extend a session's TTL to 24 hours after a critical error (Requirement 10.7).

    Returns True when the TTL was extended, False when there was nothing to keep.
    """
    from redis_client import redis_client

    try:
        key = f"session:{session_id}"
        if not await redis_client.exists(key):
            return False
        await redis_client.expire(key, CRITICAL_ERROR_TTL_SECONDS)
        logger.info(f"Session {session_id} preserved for 24h after a critical error")
        return True
    except Exception as exc:
        logger.error(f"Could not preserve session {session_id}: {exc}")
        return False
