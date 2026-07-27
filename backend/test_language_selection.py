"""
Target language and CEFR level selection.

`SessionState.target_language` was read in five places and written in none:
no control action set it and no UI offered it, so the tutor always answered in
English and the language prompt kept its literal "the target language"
placeholder. That left one of the two MVP domains inert.

Requirements: 2.7, 2.8, 8.5, 8.6, 8.7
"""

import pytest
from fastapi.testclient import TestClient

from models import LanguageCode, MessageType, ProficiencyLevel, TeachingDomain


@pytest.fixture
def client():
    from main import app
    return TestClient(app)


def set_language(websocket, language=None, level=None):
    params = {}
    if language:
        params["language"] = language
    if level:
        params["proficiency_level"] = level

    websocket.send_json({
        "type": "control",
        "payload": {"action": "set_language", "params": params},
    })
    return websocket.receive_json()


class TestSetLanguageControl:
    def test_language_and_level_are_stored(self, client):
        with client.websocket_connect("/ws/lang-basic") as websocket:
            response = set_language(websocket, "es", "B2")

        assert response["type"] == MessageType.INFO
        assert response["payload"]["target_language"] == "es"
        assert response["payload"]["proficiency_level"] == "B2"

    def test_selection_survives_a_domain_switch(self, client):
        """Switching domain must not silently drop the language (Req 12.8)"""
        with client.websocket_connect("/ws/lang-persist") as websocket:
            set_language(websocket, "fr", "C1")

            websocket.send_json({
                "type": "control",
                "payload": {"action": "change_domain",
                            "params": {"domain": "language_learning"}},
            })
            websocket.receive_json()

            # Re-sending only the level echoes the stored language back
            response = set_language(websocket, level="C1")

        assert response["payload"]["target_language"] == "fr"

    def test_unsupported_language_is_rejected(self, client):
        with client.websocket_connect("/ws/lang-bad") as websocket:
            response = set_language(websocket, "kl")

        assert response["type"] == MessageType.ERROR
        assert response["payload"]["error_type"] == "invalid_language"

    def test_level_can_be_changed_without_resending_the_language(self, client):
        with client.websocket_connect("/ws/lang-level-only") as websocket:
            set_language(websocket, "zh", "A1")
            response = set_language(websocket, level="C2")

        assert response["payload"]["target_language"] == "zh"
        assert response["payload"]["proficiency_level"] == "C2"


class TestLanguagePromptRendering:
    """The prompt names the language, rather than leaking an enum repr"""

    def _prompt_for(self, language, level):
        from models import SessionState
        from tutor_agent import tutor_agent

        session = SessionState(
            session_id="prompt-test",
            teaching_domain=TeachingDomain.LANGUAGE_LEARNING,
            target_language=language,
            proficiency_level=level,
        )
        return tutor_agent._get_system_prompt(session)

    def test_language_is_written_out(self):
        prompt = self._prompt_for(LanguageCode.SPANISH, ProficiencyLevel.B1)

        assert "Spanish" in prompt
        assert "B1" in prompt
        # Neither the enum repr nor the bare code belongs in a prompt
        assert "LanguageCode" not in prompt
        assert "ProficiencyLevel" not in prompt

    def test_mandarin_is_named_in_full(self):
        assert "Mandarin Chinese" in self._prompt_for(
            LanguageCode.MANDARIN, ProficiencyLevel.A2
        )

    def test_unset_language_falls_back_to_a_readable_phrase(self):
        prompt = self._prompt_for(None, None)

        assert "the target language" in prompt
        assert "intermediate" in prompt


class TestTTSSpeaksTheChosenLanguage:
    """The voice model has to be one that can actually speak it"""

    def test_model_is_multilingual(self):
        from audio_output_processor import AudioOutputProcessor

        # eleven_turbo_v2 is English-only and would mangle es/fr/zh
        assert AudioOutputProcessor.MODEL_ID != "eleven_turbo_v2"
        assert set(AudioOutputProcessor.SUPPORTED_LANGUAGES) == {"en", "es", "fr", "zh"}
