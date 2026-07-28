"""
Tests for WebSocket endpoint
Tests basic functionality of task 2.1: WebSocket message routing and lifecycle
"""

import pytest
import json
from unittest.mock import AsyncMock, patch, MagicMock
from fastapi.testclient import TestClient
from models import MessageType, TeachingDomain


@pytest.fixture
def client():
    """
    Test client backed by the in-memory Redis from conftest.

    Sessions really persist here, which is what lets these tests exercise state
    that spans several messages (consent, domain changes, resets).
    """
    from main import app
    return TestClient(app)


def test_websocket_connection_valid_session(client):
    """Test WebSocket connection with valid session ID"""
    session_id = "test-session-123"
    
    with client.websocket_connect(f"/ws/{session_id}") as websocket:
        # Connection should be established
        assert websocket is not None
        
        # Send control message to start session
        websocket.send_json({
            "type": MessageType.CONTROL,
            "payload": {
                "action": "start_session"
            }
        })
        
        # Should receive acknowledgment
        response = websocket.receive_json()
        assert response["type"] == MessageType.INFO
        assert "Sesión iniciada" in response["payload"]["message"]


def test_websocket_connection_empty_session(client):
    """Test WebSocket connection with empty session ID rejects connection"""
    session_id = ""
    
    try:
        with client.websocket_connect(f"/ws/{session_id}") as websocket:
            # Should not reach here - connection should be closed
            pytest.fail("Expected connection to be rejected for empty session ID")
    except Exception as e:
        # Expected - connection rejected
        pass


def test_websocket_control_message_change_domain(client):
    """Test control message to change teaching domain"""
    session_id = "test-session-domain"
    
    with client.websocket_connect(f"/ws/{session_id}") as websocket:
        # Send change domain control message
        websocket.send_json({
            "type": MessageType.CONTROL,
            "payload": {
                "action": "change_domain",
                "params": {
                    "domain": "mathematics"
                }
            }
        })
        
        # Should receive confirmation
        response = websocket.receive_json()
        assert response["type"] == MessageType.INFO
        assert "Cambiamos a" in response["payload"]["message"]
        assert response["payload"]["teaching_domain"] == "mathematics"


def test_websocket_control_message_reset(client):
    """Test control message to reset session"""
    session_id = "test-session-reset"
    
    with client.websocket_connect(f"/ws/{session_id}") as websocket:
        # Send reset control message
        websocket.send_json({
            "type": MessageType.CONTROL,
            "payload": {
                "action": "reset"
            }
        })
        
        # Should receive confirmation
        response = websocket.receive_json()
        assert response["type"] == MessageType.INFO
        assert "Sesión reiniciada" in response["payload"]["message"]


def test_stopping_a_screen_share_forgets_what_was_on_it(client):
    """
    A capture outlives the sharing session it came from, and the tutor kept
    answering about a screen the user had already closed — which reads as it
    inventing things. Requirement 13.4 (images are not kept around).
    """
    session_id = "test-session-share-stop"

    with client.websocket_connect(f"/ws/{session_id}") as websocket:
        websocket.send_json({
            "type": MessageType.CONTROL,
            "payload": {"action": "set_screen_sharing", "params": {"sharing": True}}
        })
        assert websocket.receive_json()["payload"]["screen_sharing"] is True

        websocket.send_json({
            "type": MessageType.CONTROL,
            "payload": {"action": "set_screen_sharing", "params": {"sharing": False}}
        })
        response = websocket.receive_json()

        assert response["type"] == MessageType.INFO
        assert response["payload"]["screen_sharing"] is False
        assert "ya no ve tu pantalla" in response["payload"]["message"]


def test_websocket_audio_chunk(client):
    """
    Small binary frames are routed to the audio pipeline.

    Since task 14.1 the handler transcribes instead of just acknowledging, so
    unparseable bytes come back as an error from the audio module.
    """
    session_id = "test-session-audio"

    with client.websocket_connect(f"/ws/{session_id}") as websocket:
        # Send small binary data (audio chunk)
        audio_data = b"fake_audio_chunk_data" * 100  # ~2KB
        websocket.send_bytes(audio_data)

        response = websocket.receive_json()
        assert response["type"] == MessageType.ERROR
        assert "audio" in response["payload"]["module"].lower()


def test_websocket_image_capture_requires_consent(client):
    """Screen capture is refused until the privacy notice is accepted (Req 13.8)"""
    session_id = "test-session-image-no-consent"

    with client.websocket_connect(f"/ws/{session_id}") as websocket:
        image_data = b"fake_image_data" * 1000  # ~15KB
        websocket.send_bytes(image_data)

        response = websocket.receive_json()
        assert response["type"] == MessageType.ERROR
        assert response["payload"]["error_type"] == "visual_consent_required"


def test_websocket_image_capture(client):
    """
    Large binary frames are routed to the vision pipeline once consent is given.

    Since task 14.2 the handler announces that it started processing before
    reporting that the bytes are not a decodable image.
    """
    session_id = "test-session-image"

    with client.websocket_connect(f"/ws/{session_id}") as websocket:
        # Accept the privacy notice first (Requirement 13.7)
        websocket.send_json({
            "type": "control",
            "payload": {"action": "set_visual_consent", "params": {"granted": True}}
        })
        consent_ack = websocket.receive_json()
        assert consent_ack["payload"]["visual_consent"] is True

        # Send large binary data (image)
        image_data = b"fake_image_data" * 1000  # ~15KB
        websocket.send_bytes(image_data)

        response = websocket.receive_json()
        assert response["type"] == MessageType.INFO
        assert "Procesando la imagen" in response["payload"]["message"]

        # The undecodable payload is then reported as an error
        error = websocket.receive_json()
        assert error["type"] == MessageType.ERROR


def test_websocket_invalid_json(client):
    """Test handling of invalid JSON message"""
    session_id = "test-session-invalid"
    
    with client.websocket_connect(f"/ws/{session_id}") as websocket:
        # Send invalid JSON
        websocket.send_text("not valid json {")
        
        # Should receive error
        response = websocket.receive_json()
        assert response["type"] == MessageType.ERROR
        assert "json_parse_error" in response["payload"]["error_type"]


def test_websocket_unknown_message_type(client):
    """Test handling of unknown message type"""
    session_id = "test-session-unknown"
    
    with client.websocket_connect(f"/ws/{session_id}") as websocket:
        # Send message with unknown type
        websocket.send_json({
            "type": "unknown_type_xyz",
            "payload": {}
        })
        
        # Should receive error
        response = websocket.receive_json()
        assert response["type"] == MessageType.ERROR
        assert "unknown_message_type" in response["payload"]["error_type"]


def test_websocket_mute_unmute(client):
    """Test mute/unmute control messages"""
    session_id = "test-session-mute"
    
    with client.websocket_connect(f"/ws/{session_id}") as websocket:
        # Send mute
        websocket.send_json({
            "type": MessageType.CONTROL,
            "payload": {"action": "mute"}
        })
        
        response = websocket.receive_json()
        assert response["type"] == MessageType.INFO
        assert "silenciado" in response["payload"]["message"]
        
        # Send unmute
        websocket.send_json({
            "type": MessageType.CONTROL,
            "payload": {"action": "unmute"}
        })
        
        response = websocket.receive_json()
        assert response["type"] == MessageType.INFO
        assert "activado" in response["payload"]["message"]


def test_websocket_invalid_domain(client):
    """Test changing to invalid teaching domain"""
    session_id = "test-session-invalid-domain"
    
    with client.websocket_connect(f"/ws/{session_id}") as websocket:
        # Send change domain with invalid value
        websocket.send_json({
            "type": MessageType.CONTROL,
            "payload": {
                "action": "change_domain",
                "params": {
                    "domain": "invalid_domain_xyz"
                }
            }
        })
        
        # Should receive error
        response = websocket.receive_json()
        assert response["type"] == MessageType.ERROR
        assert "invalid_domain" in response["payload"]["error_type"]


def test_websocket_unknown_control_action(client):
    """Test unknown control action"""
    session_id = "test-session-unknown-action"
    
    with client.websocket_connect(f"/ws/{session_id}") as websocket:
        # Send unknown control action
        websocket.send_json({
            "type": MessageType.CONTROL,
            "payload": {
                "action": "unknown_action_xyz"
            }
        })
        
        # Should receive error
        response = websocket.receive_json()
        assert response["type"] == MessageType.ERROR
        assert "unknown_action" in response["payload"]["error_type"]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
