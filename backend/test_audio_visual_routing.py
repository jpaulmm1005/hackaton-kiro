"""
Routing of a combined audio + screenshot turn

These tests exist because the parallel audio-visual handler was unreachable:
the router looked for a "combined" key that `websocket.receive()` never
produces, so the whole path was dead code while its own unit tests passed by
calling the handler directly.

Requirements: 6.3, 15.3, 13.7, 13.8
"""

import base64
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from models import MessageType


@pytest.fixture
def client():
    from main import app
    return TestClient(app)


@pytest.fixture
def audio_b64():
    return base64.b64encode(b"\x1a\x45\xdf\xa3" + b"\x00" * 8000).decode()


@pytest.fixture
def image_b64():
    return base64.b64encode(b"\xff\xd8\xff\xe0" + b"\x00" * 20000).decode()


def grant_visual_consent(websocket):
    websocket.send_json({
        "type": "control",
        "payload": {"action": "set_visual_consent", "params": {"granted": True}}
    })
    return websocket.receive_json()


class TestCombinedTurnReachesTheHandler:
    """An audio_visual message is dispatched to the parallel handler"""

    def test_handler_is_invoked_with_decoded_bytes(self, client, audio_b64, image_b64):
        with patch("main.handle_combined_audio_visual_message", new_callable=AsyncMock) as handler:
            with client.websocket_connect("/ws/combined-routing") as websocket:
                websocket.send_json({
                    "type": "audio_visual",
                    "payload": {"audio": audio_b64, "image": image_b64},
                })
                # Give the server a turn to process before closing
                websocket.send_json({"type": "control", "payload": {"action": "start_session"}})
                websocket.receive_json()

        handler.assert_awaited_once()
        _, _, audio, image = handler.await_args.args
        assert audio == base64.b64decode(audio_b64)
        assert image == base64.b64decode(image_b64)

    def test_audio_only_payload_is_accepted(self, client, audio_b64):
        with patch("main.handle_combined_audio_visual_message", new_callable=AsyncMock) as handler:
            with client.websocket_connect("/ws/combined-audio-only") as websocket:
                websocket.send_json({
                    "type": "audio_visual",
                    "payload": {"audio": audio_b64},
                })
                websocket.send_json({"type": "control", "payload": {"action": "start_session"}})
                websocket.receive_json()

        _, _, audio, image = handler.await_args.args
        assert audio == base64.b64decode(audio_b64)
        assert image is None

    def test_unknown_message_type_still_reports_an_error(self, client):
        with client.websocket_connect("/ws/unknown-type") as websocket:
            websocket.send_json({"type": "not_a_real_type", "payload": {}})

            response = websocket.receive_json()
            assert response["type"] == MessageType.ERROR
            assert response["payload"]["error_type"] == "unknown_message_type"


class TestCombinedTurnRespectsConsent:
    """The image half needs the same consent as a plain screenshot"""

    def test_image_is_dropped_without_consent(self, client, audio_b64, image_b64):
        with client.websocket_connect("/ws/combined-no-consent") as websocket:
            websocket.send_json({
                "type": "audio_visual",
                "payload": {"audio": audio_b64, "image": image_b64},
            })

            response = websocket.receive_json()
            assert response["type"] == MessageType.ERROR
            assert response["payload"]["error_type"] == "visual_consent_required"

    def test_image_is_processed_once_consent_is_given(self, client, audio_b64, image_b64):
        with client.websocket_connect("/ws/combined-with-consent") as websocket:
            ack = grant_visual_consent(websocket)
            assert ack["payload"]["visual_consent"] is True

            websocket.send_json({
                "type": "audio_visual",
                "payload": {"audio": audio_b64, "image": image_b64},
            })

            # The fake bytes are not a decodable image, but the point is that
            # the turn got past the consent gate into the vision pipeline
            response = websocket.receive_json()
            assert response["payload"].get("error_type") != "visual_consent_required"
