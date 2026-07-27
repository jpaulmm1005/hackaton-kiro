"""
Latency watchdog for long-running interactions

Implements Requirements 6.4 and 6.5: while a request is still being processed,
tell the user we're working on it once it crosses the domain threshold (3s for
audio-only, 5s for audio-visual), and surface a timeout error at 10s.

The checks run in a background task rather than after each step, so a slow step
cannot swallow the notification.
"""

import asyncio
import logging
import time
from typing import Optional

logger = logging.getLogger(__name__)

# Requirement 6.5: an error is displayed once the interaction exceeds 10 seconds
DEFAULT_TIMEOUT_SECONDS = 10.0


class LatencyWatchdog:
    """
    Async context manager that notifies the client about a slow interaction.

    Usage:
        async with LatencyWatchdog(websocket, "audio_handler", progress_after=3.0) as watchdog:
            transcript = await slow_work()
            if watchdog.timed_out:
                return
    """

    def __init__(
        self,
        websocket,
        module: str,
        progress_after: float,
        timeout_after: float = DEFAULT_TIMEOUT_SECONDS,
        progress_message: str = "Processing...",
        progress_status: str = "thinking",
        session_id: Optional[str] = None,
    ):
        self.websocket = websocket
        self.module = module
        self.progress_after = progress_after
        self.timeout_after = timeout_after
        self.progress_message = progress_message
        self.progress_status = progress_status
        self.session_id = session_id

        self._task: Optional[asyncio.Task] = None
        self._start_time = 0.0
        self._timed_out = False
        self._progress_sent = False

    @property
    def timed_out(self) -> bool:
        """True once the interaction exceeded the timeout threshold"""
        return self._timed_out

    @property
    def progress_sent(self) -> bool:
        """True once the progress indicator was sent to the client"""
        return self._progress_sent

    @property
    def elapsed(self) -> float:
        """Seconds since the watchdog started"""
        return time.time() - self._start_time if self._start_time else 0.0

    async def start(self) -> "LatencyWatchdog":
        """Begin watching. Use this when `async with` would force a re-indent."""
        self._start_time = time.time()
        self._task = asyncio.create_task(self._watch())
        return self

    async def stop(self) -> None:
        """Stop watching. Safe to call more than once."""
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def __aenter__(self) -> "LatencyWatchdog":
        return await self.start()

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        await self.stop()
        return False

    async def _watch(self) -> None:
        """Send the progress indicator, then the timeout error, unless cancelled"""
        try:
            await asyncio.sleep(self.progress_after)
            await self._send_progress()

            await asyncio.sleep(max(self.timeout_after - self.progress_after, 0))
            await self._send_timeout()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # A dead socket must not take the handler down with it
            logger.warning(f"Latency watchdog for {self.module} stopped: {exc}")

    async def _send_progress(self) -> None:
        from models import MessageType

        self._progress_sent = True
        logger.info(
            f"{self.module}: still working after {self.progress_after}s, notifying client"
        )
        await self.websocket.send_json({
            "type": MessageType.INFO,
            "payload": {
                "message": self.progress_message,
                "status": self.progress_status,
            },
        })

    async def _send_timeout(self) -> None:
        from error_handling import log_error
        from models import MessageType

        self._timed_out = True
        logger.error(
            f"{self.module}: interaction exceeded {self.timeout_after}s for "
            f"session {self.session_id or '-'}"
        )
        log_error(self.module, "response_timeout", f"exceeded {self.timeout_after}s", self.session_id)

        await self.websocket.send_json({
            "type": MessageType.ERROR,
            "payload": {
                "module": self.module,
                "error_type": "response_timeout",
                "message": "This is taking longer than expected. Please try again.",
            },
        })
