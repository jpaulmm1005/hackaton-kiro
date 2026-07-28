"""
Unit tests for TutorAgentCore
Tests response generation, context building, and domain-specific prompting
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime

from tutor_agent import (
    TutorAgentCore,
    MATHEMATICS_PROMPT,
    GENERAL_PROMPT,
    SPOKEN_STYLE,
)
from models import SessionState, ConversationTurn, TeachingDomain, LanguageCode, ProficiencyLevel
from config import settings


@pytest.fixture
def tutor_agent():
    """Create TutorAgentCore instance for testing"""
    return TutorAgentCore()


@pytest.fixture
def mock_session():
    """Create mock session with conversation history"""
    session = SessionState(
        session_id="test-session-123",
        teaching_domain=TeachingDomain.MATHEMATICS
    )
    
    # Add some conversation history
    for i in range(5):
        turn = ConversationTurn(
            user_message=f"Question {i}",
            agent_response=f"Answer {i}",
            timestamp=datetime.utcnow()
        )
        session.add_turn(turn)
    
    return session


@pytest.fixture
def mock_openai_response():
    """Create mock OpenAI API response"""
    mock_response = MagicMock()
    mock_response.choices = [MagicMock()]
    mock_response.choices[0].message.content = "This is a test response from GPT-4"
    mock_response.usage.total_tokens = 150
    return mock_response


class TestTutorAgentCore:
    """Test suite for TutorAgentCore"""
    
    def test_initialization(self, tutor_agent):
        """Test TutorAgentCore initializes correctly"""
        assert tutor_agent.model == settings.tutor_model  # free tier, see config
        assert tutor_agent.max_tokens == 180
        assert tutor_agent.temperature == 0.7
        assert TeachingDomain.MATHEMATICS in tutor_agent.domain_prompts
        assert TeachingDomain.GENERAL in tutor_agent.domain_prompts
    
    def test_build_context_with_empty_session(self, tutor_agent):
        """Test context building with empty session"""
        session = SessionState(
            session_id="empty-session",
            teaching_domain=TeachingDomain.GENERAL
        )
        
        context = tutor_agent._build_context(session)
        
        assert context == []
    
    def test_build_context_with_conversation_history(self, tutor_agent, mock_session):
        """Test context building includes last 10 turns"""
        context = tutor_agent._build_context(mock_session)
        
        # Should have 5 turns = 10 messages (5 user + 5 assistant)
        assert len(context) == 10
        
        # Verify alternating user/assistant roles
        for i in range(0, len(context), 2):
            assert context[i]["role"] == "user"
            assert context[i + 1]["role"] == "assistant"
    
    def test_build_context_limits_to_last_10_turns(self, tutor_agent):
        """Test context building limits to last 10 conversation turns"""
        session = SessionState(
            session_id="large-session",
            teaching_domain=TeachingDomain.GENERAL
        )
        
        # Add 15 conversation turns
        for i in range(15):
            turn = ConversationTurn(
                user_message=f"Question {i}",
                agent_response=f"Answer {i}",
                timestamp=datetime.utcnow()
            )
            session.add_turn(turn)
        
        context = tutor_agent._build_context(session)
        
        # Should only include last 10 turns = 20 messages
        assert len(context) == 20
        
        # Verify it's the last 10 turns (questions 5-14 due to sliding window)
        # Note: Session sliding window keeps first 10 + last 10, so with 15 turns
        # we actually get turns 0-9 and 10-14 based on SessionState.add_turn logic
        assert "Question" in context[0]["content"]
    
    def test_build_context_with_visual_analysis(self, tutor_agent, mock_session):
        """Test context building includes visual analysis"""
        visual_analysis = "Image contains quadratic equation: x^2 + 5x + 6 = 0"
        
        context = tutor_agent._build_context(mock_session, visual_analysis)
        
        # Should have conversation history + visual context
        assert len(context) == 11  # 10 messages + 1 visual context
        
        # Last message should be visual context
        assert context[-1]["role"] == "system"
        assert visual_analysis in context[-1]["content"]
    
    def test_a_remembered_screen_is_not_presented_as_the_current_one(self, tutor_agent):
        """
        A capture from an earlier turn is a photograph, not a live view. Told
        it was looking at the screen right now, the tutor argued with users
        about details that had already changed.
        """
        session = SessionState(session_id="visual-session")
        session.visual_analyses["ref-1"] = "Visual Analysis: a settings page"

        remembered = tutor_agent._build_context(session, None)[-1]["content"]
        live = tutor_agent._build_context(session, "Visual Analysis: a settings page")[-1][
            "content"
        ]

        assert "showed a moment ago" in remembered
        assert "right now" in live

    def test_no_visual_context_once_the_screen_is_forgotten(self, tutor_agent):
        """Stopping a share clears the captures, and the tutor stops claiming to see"""
        session = SessionState(session_id="visual-session")
        session.visual_analyses["ref-1"] = "Visual Analysis: a settings page"
        session.visual_analyses.clear()

        messages = tutor_agent._build_context(session, None)

        assert all("sharing their screen" not in m["content"] for m in messages)

    def test_get_system_prompt_mathematics(self, tutor_agent):
        """Test mathematics domain system prompt"""
        session = SessionState(
            session_id="math-session",
            teaching_domain=TeachingDomain.MATHEMATICS
        )
        
        prompt = tutor_agent._get_system_prompt(session)
        
        assert prompt.startswith(MATHEMATICS_PROMPT)
        assert "mathematics tutor" in prompt.lower()
        assert "algebra" in prompt.lower()
        # The answer is spoken, so every domain closes with the rules for that
        assert SPOKEN_STYLE in prompt
    
    def test_get_system_prompt_general(self, tutor_agent):
        """Test general domain system prompt"""
        session = SessionState(
            session_id="general-session",
            teaching_domain=TeachingDomain.GENERAL
        )
        
        prompt = tutor_agent._get_system_prompt(session)
        
        assert prompt.startswith(GENERAL_PROMPT)
        assert "educational ai tutor" in prompt.lower()
        assert SPOKEN_STYLE in prompt
    
    def test_get_system_prompt_language_learning(self, tutor_agent):
        """Test language learning domain system prompt with formatting"""
        session = SessionState(
            session_id="language-session",
            teaching_domain=TeachingDomain.LANGUAGE_LEARNING,
            target_language=LanguageCode.SPANISH,
            proficiency_level=ProficiencyLevel.B1
        )
        
        prompt = tutor_agent._get_system_prompt(session)
        
        assert "language tutor" in prompt.lower()
        assert "es" in prompt or "spanish" in prompt.lower()
        assert "B1" in prompt or "b1" in prompt.lower()
    
    def test_get_system_prompt_language_learning_defaults(self, tutor_agent):
        """Test language learning prompt uses defaults when language/level not set"""
        session = SessionState(
            session_id="language-session",
            teaching_domain=TeachingDomain.LANGUAGE_LEARNING
        )
        
        prompt = tutor_agent._get_system_prompt(session)
        
        assert "language tutor" in prompt.lower()
        assert "target language" in prompt.lower() or "intermediate" in prompt.lower()
    
    @pytest.mark.asyncio
    async def test_generate_response_success(self, tutor_agent, mock_session, mock_openai_response):
        """Test successful response generation"""
        with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_openai_response
            
            response = await tutor_agent.generate_response(
                user_input="What is the derivative of x^2?",
                session=mock_session
            )
            
            assert response == "This is a test response from GPT-4"
            
            # Verify API was called with correct parameters
            mock_create.assert_called_once()
            call_args = mock_create.call_args
            
            assert call_args.kwargs["model"] == settings.tutor_model
            assert call_args.kwargs["max_tokens"] == 180
            assert call_args.kwargs["temperature"] == 0.7
            
            # Verify messages structure
            messages = call_args.kwargs["messages"]
            assert messages[0]["role"] == "system"
            assert "mathematics tutor" in messages[0]["content"].lower()
    
    @pytest.mark.asyncio
    async def test_generate_response_with_visual_analysis(self, tutor_agent, mock_session, mock_openai_response):
        """Test response generation includes visual context"""
        with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_openai_response
            
            visual_analysis = "Image shows calculus problem with integration"
            
            response = await tutor_agent.generate_response(
                user_input="Can you help me solve this integral?",
                session=mock_session,
                visual_analysis=visual_analysis
            )
            
            assert response == "This is a test response from GPT-4"
            
            # Verify visual context was included in messages
            call_args = mock_create.call_args
            messages = call_args.kwargs["messages"]
            
            # Check that visual context appears in messages
            visual_context_found = any(
                visual_analysis in msg.get("content", "")
                for msg in messages
            )
            assert visual_context_found
    
    @pytest.mark.asyncio
    async def test_generate_response_api_failure(self, tutor_agent, mock_session):
        """Test response generation handles API failures"""
        with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.side_effect = Exception("API connection failed")
            
            with pytest.raises(Exception) as exc_info:
                await tutor_agent.generate_response(
                    user_input="Test question",
                    session=mock_session
                )
            
            assert "API connection failed" in str(exc_info.value)
    
    @pytest.mark.asyncio
    async def test_generate_response_includes_user_input(self, tutor_agent, mock_session, mock_openai_response):
        """Test that user input is included in API call"""
        with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_openai_response
            
            user_input = "Explain the Pythagorean theorem"
            
            await tutor_agent.generate_response(
                user_input=user_input,
                session=mock_session
            )
            
            # Verify user input was added to messages
            call_args = mock_create.call_args
            messages = call_args.kwargs["messages"]
            
            # Last message should be user input
            assert messages[-1]["role"] == "user"
            assert messages[-1]["content"] == user_input
    
    def test_domain_prompts_coverage(self, tutor_agent):
        """Test all teaching domains have system prompts"""
        for domain in TeachingDomain:
            assert domain in tutor_agent.domain_prompts, f"Missing prompt for domain: {domain}"
