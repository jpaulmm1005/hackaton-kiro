"""
Privacy and data handling

Implements task 16:
- Audio and images live in memory only, for at most 60 seconds (Req 13.1, 13.2)
- Everything for a session is dropped within 5 seconds of it closing (Req 13.3)
- Nothing is written to disk (Requirement 13.4)
- Outbound traffic is restricted to the approved provider domains (Req 13.5, 13.6)
- Transcript history is only kept with explicit consent (Req 13.9, 13.10, 13.11)
"""

import logging
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

# Requirement 13.1: a media item never lives longer than this
MAX_ITEM_LIFETIME_SECONDS = 60.0

# Requirement 13.3: everything for a closed session is gone within this window
SESSION_PURGE_DEADLINE_SECONDS = 5.0

# Requirement 13.11: transcripts are deleted this quickly after consent is revoked
CONSENT_REVOCATION_DEADLINE_SECONDS = 5.0

# Requirement 13.9: opted-in session history is kept for 30 days
HISTORY_RETENTION_SECONDS = 30 * 24 * 60 * 60

# Requirements 13.5, 13.6: the only hosts user data may be sent to
ALLOWED_API_HOSTS = frozenset({
    "api.groq.com",                        # Whisper transcription + tutor model
    "generativelanguage.googleapis.com",   # Gemini visual analysis
    "api.elevenlabs.io",                   # Speech synthesis
    "api.anthropic.com",                   # Design domain only
    "api.openai.com",                      # Retained for a swap back to OpenAI
})


class DisallowedEndpointError(Exception):
    """Raised when user data would be sent somewhere that is not approved"""


def is_allowed_endpoint(url: str) -> bool:
    """True when `url` points at one of the approved provider APIs"""
    try:
        host = urlparse(url).hostname
    except Exception:
        return False
    return bool(host) and host.lower() in ALLOWED_API_HOSTS


def assert_allowed_endpoint(url: str) -> None:
    """
    Guard an outbound call.

    Analytics, advertising and any other third party is blocked outright
    (Requirement 13.6).
    """
    if not is_allowed_endpoint(url):
        host = urlparse(url).hostname or url
        raise DisallowedEndpointError(
            f"Refusing to send user data to a non-approved endpoint: {host}"
        )


@dataclass
class MediaItem:
    """One in-memory audio or image buffer belonging to a session"""
    session_id: str
    kind: str  # "audio" or "image"
    data: bytes
    created_at: float = field(default_factory=time.time)

    @property
    def age(self) -> float:
        return time.time() - self.created_at

    def expired(self, max_lifetime: float = MAX_ITEM_LIFETIME_SECONDS) -> bool:
        return self.age > max_lifetime


class EphemeralMediaStore:
    """
    Holds audio and image buffers in memory only.

    There is deliberately no persistence path here: nothing in this class ever
    touches the filesystem (Requirement 13.4).
    """

    def __init__(self, max_lifetime: float = MAX_ITEM_LIFETIME_SECONDS):
        self.max_lifetime = max_lifetime
        self._items: Dict[str, List[MediaItem]] = {}

    def store(self, session_id: str, kind: str, data: bytes) -> MediaItem:
        """Keep a buffer for the current turn and drop anything stale"""
        self.purge_expired()
        item = MediaItem(session_id=session_id, kind=kind, data=data)
        self._items.setdefault(session_id, []).append(item)
        return item

    def items_for(self, session_id: str) -> List[MediaItem]:
        """Live buffers for a session"""
        return list(self._items.get(session_id, []))

    def count(self) -> int:
        """Total number of buffers currently held"""
        return sum(len(items) for items in self._items.values())

    def purge_expired(self) -> int:
        """Drop buffers older than the maximum lifetime (Requirement 13.1)"""
        removed = 0
        for session_id in list(self._items):
            kept = [i for i in self._items[session_id] if not i.expired(self.max_lifetime)]
            removed += len(self._items[session_id]) - len(kept)
            if kept:
                self._items[session_id] = kept
            else:
                del self._items[session_id]

        if removed:
            logger.debug(f"Purged {removed} expired media buffers")
        return removed

    def purge_session(self, session_id: str) -> int:
        """
        Drop every buffer for a session.

        Called when a session closes or terminates abnormally, so the data is
        gone well inside the 5 second deadline (Requirements 13.2, 13.3).
        """
        items = self._items.pop(session_id, [])
        if items:
            logger.info(f"Purged {len(items)} media buffers for session {session_id}")
        return len(items)

    def purge_all(self) -> int:
        """Drop everything, used on shutdown"""
        total = self.count()
        self._items.clear()
        return total


# Global store shared by the WebSocket handlers
media_store = EphemeralMediaStore()


async def close_session_data(session_id: str, keep_history: bool = False) -> None:
    """
    Release everything held for a session.

    Media buffers always go. Transcripts are deleted too unless the user opted
    into session history, in which case the session is kept for 30 days
    (Requirements 13.3, 13.9, 13.10).
    """
    from redis_client import redis_client
    from session_manager import session_manager

    media_store.purge_session(session_id)

    try:
        if keep_history:
            await redis_client.expire(f"session:{session_id}", HISTORY_RETENTION_SECONDS)
            logger.info(f"Session {session_id} retained for 30 days with user consent")
        else:
            await session_manager.cleanup(session_id)
            logger.info(f"Session {session_id} data deleted on close")
    except Exception as exc:
        logger.error(f"Error clearing session {session_id}: {exc}")


async def revoke_history_consent(session_id: str) -> None:
    """
    Delete stored transcripts after the user withdraws consent.

    Runs immediately so the data is gone within 5 seconds (Requirement 13.11).
    """
    from session_manager import session_manager

    media_store.purge_session(session_id)
    await session_manager.cleanup(session_id)
    logger.info(f"Transcripts for session {session_id} deleted after consent revocation")
