"""
Tests for privacy and data handling (task 16)

Covers Requirements 13.1 - 13.11
"""

import time

import pytest

import privacy
from privacy import (
    ALLOWED_API_HOSTS,
    DisallowedEndpointError,
    EphemeralMediaStore,
    HISTORY_RETENTION_SECONDS,
    MAX_ITEM_LIFETIME_SECONDS,
    assert_allowed_endpoint,
    close_session_data,
    is_allowed_endpoint,
    revoke_history_consent,
)
from session_manager import session_manager


class TestApprovedEndpoints:
    """User data only travels to the approved providers (Req 13.5, 13.6)"""

    @pytest.mark.parametrize("url", [
        "https://api.openai.com/v1/audio/transcriptions",
        "https://api.elevenlabs.io/v1/text-to-speech/abc/stream",
        "https://api.anthropic.com/v1/messages",
    ])
    def test_provider_endpoints_are_allowed(self, url):
        assert is_allowed_endpoint(url) is True

    @pytest.mark.parametrize("url", [
        "https://www.google-analytics.com/collect",
        "https://api.segment.io/v1/track",
        "https://doubleclick.net/ad",
        "https://evil.example.com/api.openai.com",
    ])
    def test_analytics_and_third_parties_are_blocked(self, url):
        assert is_allowed_endpoint(url) is False

    def test_lookalike_host_is_blocked(self):
        assert is_allowed_endpoint("https://api.openai.com.evil.net/v1") is False

    def test_malformed_url_is_blocked(self):
        assert is_allowed_endpoint("not a url") is False

    def test_assert_raises_for_blocked_host(self):
        with pytest.raises(DisallowedEndpointError):
            assert_allowed_endpoint("https://www.google-analytics.com/collect")

    def test_assert_passes_for_allowed_host(self):
        assert_allowed_endpoint("https://api.openai.com/v1/chat/completions")

    def test_allow_list_has_no_extras(self):
        assert ALLOWED_API_HOSTS == {
            "api.groq.com",
            "generativelanguage.googleapis.com",
            "api.elevenlabs.io",
            "api.anthropic.com",
            "api.openai.com",
        }


class TestEphemeralMediaStore:
    """Audio and images live in memory only, briefly (Req 13.1, 13.2, 13.4)"""

    def test_stored_item_is_retrievable(self):
        store = EphemeralMediaStore()
        store.store("session-1", "audio", b"pcm-bytes")

        items = store.items_for("session-1")
        assert len(items) == 1
        assert items[0].kind == "audio"

    def test_items_expire_after_the_lifetime(self):
        store = EphemeralMediaStore(max_lifetime=60.0)
        item = store.store("session-1", "image", b"jpeg-bytes")

        # Age the item past the limit
        item.created_at = time.time() - 61

        assert store.purge_expired() == 1
        assert store.items_for("session-1") == []

    def test_fresh_items_survive_a_purge(self):
        store = EphemeralMediaStore()
        store.store("session-1", "audio", b"pcm-bytes")

        assert store.purge_expired() == 0
        assert len(store.items_for("session-1")) == 1

    def test_default_lifetime_is_60_seconds(self):
        assert MAX_ITEM_LIFETIME_SECONDS == 60.0

    def test_purge_session_drops_everything_for_that_session(self):
        store = EphemeralMediaStore()
        store.store("session-1", "audio", b"a")
        store.store("session-1", "image", b"b")
        store.store("session-2", "audio", b"c")

        assert store.purge_session("session-1") == 2
        assert store.items_for("session-1") == []
        assert len(store.items_for("session-2")) == 1

    def test_purge_session_is_safe_for_unknown_sessions(self):
        assert EphemeralMediaStore().purge_session("never-existed") == 0

    def test_purge_all_clears_the_store(self):
        store = EphemeralMediaStore()
        store.store("session-1", "audio", b"a")
        store.store("session-2", "image", b"b")

        assert store.purge_all() == 2
        assert store.count() == 0

    def test_store_writes_nothing_to_disk(self, tmp_path, monkeypatch):
        # Any attempt to open a file while handling media should fail loudly
        def forbidden(*args, **kwargs):
            raise AssertionError("media handling must not touch the filesystem")

        monkeypatch.setattr("builtins.open", forbidden)

        store = EphemeralMediaStore()
        store.store("session-1", "image", b"jpeg-bytes")
        store.purge_expired()
        store.purge_session("session-1")


class TestSessionClose:
    """Session data is released when the connection ends (Req 13.3, 13.9)"""

    @pytest.mark.asyncio
    async def test_media_and_transcripts_are_deleted_without_consent(self, fake_redis):
        await session_manager.get_or_create("closing-session")
        privacy.media_store.store("closing-session", "audio", b"pcm")

        await close_session_data("closing-session", keep_history=False)

        assert privacy.media_store.items_for("closing-session") == []
        assert await fake_redis.exists("session:closing-session") == 0

    @pytest.mark.asyncio
    async def test_history_is_retained_for_30_days_with_consent(self, fake_redis):
        await session_manager.get_or_create("kept-session")
        privacy.media_store.store("kept-session", "image", b"jpeg")

        await close_session_data("kept-session", keep_history=True)

        # Media always goes, even when transcripts are kept
        assert privacy.media_store.items_for("kept-session") == []

        ttl = await fake_redis.ttl("session:kept-session")
        assert ttl > HISTORY_RETENTION_SECONDS - 60

    @pytest.mark.asyncio
    async def test_revoking_consent_deletes_transcripts(self, fake_redis):
        await session_manager.get_or_create("revoked-session")
        privacy.media_store.store("revoked-session", "audio", b"pcm")

        await revoke_history_consent("revoked-session")

        assert privacy.media_store.items_for("revoked-session") == []
        assert await fake_redis.exists("session:revoked-session") == 0


class TestConsentDefaults:
    """Visual features stay off until the notice is accepted (Req 13.7, 13.8)"""

    @pytest.mark.asyncio
    async def test_new_session_has_no_consent(self):
        session = await session_manager.get_or_create("fresh-session")

        assert session.visual_consent is False
        assert session.history_consent is False

    @pytest.mark.asyncio
    async def test_consent_survives_a_save_and_reload(self):
        session = await session_manager.get_or_create("consent-session")
        session.visual_consent = True
        await session_manager.save(session)

        reloaded = await session_manager.get_or_create("consent-session")
        assert reloaded.visual_consent is True
