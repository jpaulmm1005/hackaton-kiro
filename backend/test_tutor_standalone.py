"""
Standalone verification test for TutorAgentCore
Tests core functionality without external dependencies (Redis, API)
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from tutor_agent import TutorAgentCore
from models import SessionState, ConversationTurn, TeachingDomain
from config import settings
from datetime import datetime


@pytest.mark.asyncio
async def test_tutor_agent_basic_flow():
    """Test basic TutorAgentCore flow without external dependencies"""
    
    # Create agent
    agent = TutorAgentCore()
    
    # Create session
    session = SessionState(
        session_id="test-001",
        teaching_domain=TeachingDomain.MATHEMATICS
    )
    
    # Add conversation history
    session.add_turn(ConversationTurn(
        user_message="What is calculus?",
        agent_response="Calculus is the study of change and motion...",
        timestamp=datetime.utcnow()
    ))
    
    # Mock OpenAI response
    mock_response = MagicMock()
    mock_response.choices = [MagicMock()]
    mock_response.choices[0].message.content = "The derivative measures the rate of change..."
    mock_response.usage.total_tokens = 100
    
    with patch.object(agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
        mock_create.return_value = mock_response
        
        # Generate response
        response = await agent.generate_response(
            user_input="What is a derivative?",
            session=session
        )
        
        # Verify response
        assert response == "The derivative measures the rate of change..."
        
        # Verify API was called correctly
        mock_create.assert_called_once()
        call_kwargs = mock_create.call_args.kwargs
        
        # Check model and parameters
        assert call_kwargs["model"] == settings.tutor_model
        assert call_kwargs["max_tokens"] == 180
        assert call_kwargs["temperature"] == 0.7
        
        # Check messages structure
        messages = call_kwargs["messages"]
        assert messages[0]["role"] == "system"
        assert "mathematics tutor" in messages[0]["content"].lower()
        
        # Check conversation history is included
        assert len(messages) > 1  # System + history + current
        
        print("✓ Basic flow test passed")


@pytest.mark.asyncio
async def test_tutor_agent_with_visual_context():
    """Test TutorAgentCore with visual context"""
    
    agent = TutorAgentCore()
    
    session = SessionState(
        session_id="test-002",
        teaching_domain=TeachingDomain.MATHEMATICS
    )
    
    visual_analysis = "Image shows equation: x^2 + 3x + 2 = 0"
    
    mock_response = MagicMock()
    mock_response.choices = [MagicMock()]
    mock_response.choices[0].message.content = "Let me help you solve this quadratic equation..."
    mock_response.usage.total_tokens = 120
    
    with patch.object(agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
        mock_create.return_value = mock_response
        
        response = await agent.generate_response(
            user_input="How do I solve this equation?",
            session=session,
            visual_analysis=visual_analysis
        )
        
        assert response is not None
        
        # Verify visual context was included
        messages = mock_create.call_args.kwargs["messages"]
        visual_msg_found = any(
            visual_analysis in msg.get("content", "")
            for msg in messages
        )
        assert visual_msg_found
        
        print("✓ Visual context test passed")


@pytest.mark.asyncio
async def test_tutor_agent_context_building():
    """Test context building with multiple turns"""
    
    agent = TutorAgentCore()
    
    session = SessionState(
        session_id="test-003",
        teaching_domain=TeachingDomain.GENERAL
    )
    
    # Add multiple turns
    for i in range(12):
        session.add_turn(ConversationTurn(
            user_message=f"Question {i}",
            agent_response=f"Answer {i}",
            timestamp=datetime.utcnow()
        ))
    
    # Build context
    context = agent._build_context(session)
    
    # Should have last 10 turns = 20 messages
    assert len(context) == 20
    
    # Verify structure
    for i in range(0, len(context), 2):
        assert context[i]["role"] == "user"
        assert context[i + 1]["role"] == "assistant"
    
    print("✓ Context building test passed")


@pytest.mark.asyncio
async def test_tutor_agent_domain_prompts():
    """Test domain-specific system prompts"""
    
    agent = TutorAgentCore()
    
    # Test each domain
    domains = [
        TeachingDomain.MATHEMATICS,
        TeachingDomain.LANGUAGE_LEARNING,
        TeachingDomain.DESIGN,
        TeachingDomain.GENERAL
    ]
    
    for domain in domains:
        session = SessionState(
            session_id=f"test-{domain.value}",
            teaching_domain=domain
        )
        
        prompt = agent._get_system_prompt(session)
        
        assert prompt is not None
        assert len(prompt) > 0
        
        # Verify domain-specific content
        if domain == TeachingDomain.MATHEMATICS:
            assert "mathematics" in prompt.lower()
        elif domain == TeachingDomain.LANGUAGE_LEARNING:
            assert "language" in prompt.lower()
        elif domain == TeachingDomain.DESIGN:
            assert "design" in prompt.lower()
        elif domain == TeachingDomain.GENERAL:
            assert "educational" in prompt.lower()
    
    print("✓ Domain prompts test passed")


@pytest.mark.asyncio
async def test_tutor_agent_token_limit():
    """Test response token limit is applied"""
    
    agent = TutorAgentCore()
    
    session = SessionState(
        session_id="test-004",
        teaching_domain=TeachingDomain.GENERAL
    )
    
    mock_response = MagicMock()
    mock_response.choices = [MagicMock()]
    mock_response.choices[0].message.content = "Test response"
    mock_response.usage.total_tokens = 50
    
    with patch.object(agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
        mock_create.return_value = mock_response
        
        await agent.generate_response("Test question", session)
        
        # A spoken turn is a couple of sentences; the cap keeps a runaway one
        # from being read aloud for a minute, and caps the TTS bill with it
        call_kwargs = mock_create.call_args.kwargs
        assert call_kwargs["max_tokens"] == 180
        
        print("✓ Token limit test passed")


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-s"])
