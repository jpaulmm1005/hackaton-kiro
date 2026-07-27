"""
Integration test for TutorAgentCore
Tests end-to-end interaction flow with mocked OpenAI API
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime

from tutor_agent import tutor_agent
from session_manager import session_manager
from models import TeachingDomain


@pytest.mark.asyncio
async def test_complete_conversation_flow():
    """Test complete conversation flow from user input to agent response"""
    
    # Create a new session
    session = await session_manager.get_or_create("integration-test-session")
    session.teaching_domain = TeachingDomain.MATHEMATICS
    await session_manager.save(session)

    # Mock OpenAI response
    mock_response = MagicMock()
    mock_response.choices = [MagicMock()]
    mock_response.choices[0].message.content = "The derivative of x^2 is 2x. Let me explain step by step: 1) Apply the power rule..."
    mock_response.usage.total_tokens = 85
    
    with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
        mock_create.return_value = mock_response
        
        # First interaction
        user_input_1 = "What is the derivative of x^2?"
        response_1 = await tutor_agent.generate_response(user_input_1, session)
        
        assert response_1 is not None
        assert len(response_1) > 0
        assert "derivative" in response_1.lower() or "2x" in response_1.lower()
        
        # Add to session
        await session_manager.add_conversation_turn(
            session_id=session.session_id,
            user_message=user_input_1,
            agent_response=response_1
        )
        
        # Mock second response
        mock_response.choices[0].message.content = "Great question! To integrate x^2, we add 1 to the exponent and divide by the new exponent: x^3/3 + C"

        # Reload the session, the same way the WebSocket handler does for every
        # incoming message, so the turn just persisted is part of the context
        session = await session_manager.get_or_create(session.session_id)

        # Second interaction with context
        user_input_2 = "How do I integrate x^2?"
        response_2 = await tutor_agent.generate_response(user_input_2, session)
        
        assert response_2 is not None
        assert len(response_2) > 0
        
        # Verify context was included in second call
        assert mock_create.call_count == 2
        second_call_messages = mock_create.call_args_list[1].kwargs["messages"]
        
        # Should include previous conversation
        message_contents = [msg.get("content", "") for msg in second_call_messages]
        conversation_text = " ".join(message_contents)
        assert "derivative" in conversation_text.lower()


@pytest.mark.asyncio
async def test_visual_context_integration():
    """Test conversation with visual context"""
    
    session = await session_manager.get_or_create("visual-test-session")
    session.teaching_domain = TeachingDomain.MATHEMATICS
    
    # Store visual analysis
    visual_ref_id = "visual-123"
    visual_analysis = "Image contains handwritten equation: 2x + 5 = 11"
    await session_manager.store_visual_analysis(
        session_id=session.session_id,
        visual_ref_id=visual_ref_id,
        analysis=visual_analysis
    )
    
    # Mock OpenAI response
    mock_response = MagicMock()
    mock_response.choices = [MagicMock()]
    mock_response.choices[0].message.content = "I can see the equation 2x + 5 = 11. Let's solve it step by step..."
    mock_response.usage.total_tokens = 120
    
    with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
        mock_create.return_value = mock_response
        
        # Generate response with visual context
        user_input = "Can you help me solve this equation?"
        response = await tutor_agent.generate_response(
            user_input=user_input,
            session=session,
            visual_analysis=visual_analysis
        )
        
        assert response is not None
        assert len(response) > 0
        
        # Verify visual context was included
        call_messages = mock_create.call_args.kwargs["messages"]
        visual_found = any(
            "Visual context analysis" in msg.get("content", "")
            for msg in call_messages
        )
        assert visual_found


@pytest.mark.asyncio
async def test_domain_specific_response():
    """Test that different domains use different system prompts"""
    
    # Test mathematics domain
    math_session = await session_manager.get_or_create("math-domain-test")
    math_session.teaching_domain = TeachingDomain.MATHEMATICS
    
    # Test language learning domain
    lang_session = await session_manager.get_or_create("lang-domain-test")
    lang_session.teaching_domain = TeachingDomain.LANGUAGE_LEARNING
    
    mock_response = MagicMock()
    mock_response.choices = [MagicMock()]
    mock_response.choices[0].message.content = "Test response"
    mock_response.usage.total_tokens = 50
    
    with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
        mock_create.return_value = mock_response
        
        # Generate math response
        await tutor_agent.generate_response("Test math question", math_session)
        math_call_system_msg = mock_create.call_args.kwargs["messages"][0]["content"]
        
        # Generate language response
        await tutor_agent.generate_response("Test language question", lang_session)
        lang_call_system_msg = mock_create.call_args.kwargs["messages"][0]["content"]
        
        # Verify different system prompts
        assert "mathematics tutor" in math_call_system_msg.lower()
        assert "language tutor" in lang_call_system_msg.lower()
        assert math_call_system_msg != lang_call_system_msg


@pytest.mark.asyncio
async def test_context_window_limit():
    """Test that context window limits to last 10 turns"""
    
    session = await session_manager.get_or_create("context-limit-test")
    session.teaching_domain = TeachingDomain.GENERAL
    
    # Add 15 conversation turns
    for i in range(15):
        await session_manager.add_conversation_turn(
            session_id=session.session_id,
            user_message=f"Question {i}",
            agent_response=f"Answer {i}"
        )
    
    # Reload session to get updated state
    session = await session_manager.get_or_create(session.session_id)
    
    mock_response = MagicMock()
    mock_response.choices = [MagicMock()]
    mock_response.choices[0].message.content = "Test response"
    mock_response.usage.total_tokens = 50
    
    with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
        mock_create.return_value = mock_response
        
        await tutor_agent.generate_response("New question", session)
        
        # Verify only last 10 turns + new question in context
        call_messages = mock_create.call_args.kwargs["messages"]
        
        # Count user and assistant messages (excluding system prompt and new question)
        user_assistant_messages = [
            msg for msg in call_messages[1:]  # Skip system prompt
            if msg["role"] in ["user", "assistant"]
        ]
        
        # Should have at most 20 messages (10 turns * 2) from history + 1 new user message
        assert len(user_assistant_messages) <= 21
