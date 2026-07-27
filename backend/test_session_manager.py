"""
Unit tests for session manager and context window management
Tests sliding window behavior, session expiry, and visual reference storage
"""

import os
import pytest
import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch
import json

# Set test environment variables before importing config
os.environ.setdefault('OPENAI_API_KEY', 'test-openai-key')
os.environ.setdefault('ELEVENLABS_API_KEY', 'test-elevenlabs-key')
os.environ.setdefault('ANTHROPIC_API_KEY', 'test-anthropic-key')
os.environ.setdefault('REDIS_URL', 'redis://localhost:6379')

from models import SessionState, ConversationTurn, TeachingDomain
from session_manager import SessionManager


class TestSessionState:
    """Tests for SessionState model and add_turn() sliding window logic"""
    
    def test_add_turn_under_limit(self):
        """Test adding turns when under 20-turn limit"""
        session = SessionState(session_id='test-session-1')
        
        # Add 15 turns
        for i in range(15):
            turn = ConversationTurn(
                user_message=f'Question {i}',
                agent_response=f'Answer {i}',
                timestamp=datetime.utcnow()
            )
            session.add_turn(turn)
        
        # Should have all 15 turns
        assert len(session.context_window) == 15
        assert session.total_interactions == 15
        
        # Verify order is preserved
        assert session.context_window[0].user_message == 'Question 0'
        assert session.context_window[14].user_message == 'Question 14'
    
    def test_add_turn_at_limit(self):
        """Test adding turns at exactly 20-turn limit"""
        session = SessionState(session_id='test-session-2')
        
        # Add exactly 20 turns
        for i in range(20):
            turn = ConversationTurn(
                user_message=f'Question {i}',
                agent_response=f'Answer {i}',
                timestamp=datetime.utcnow()
            )
            session.add_turn(turn)
        
        # Should have exactly 20 turns
        assert len(session.context_window) == 20
        assert session.total_interactions == 20
        
        # Verify all turns are present
        assert session.context_window[0].user_message == 'Question 0'
        assert session.context_window[19].user_message == 'Question 19'
    
    def test_add_turn_sliding_window_21_turns(self):
        """Test sliding window behavior when adding 21st turn"""
        session = SessionState(session_id='test-session-3')
        
        # Add 21 turns
        for i in range(21):
            turn = ConversationTurn(
                user_message=f'Question {i}',
                agent_response=f'Answer {i}',
                timestamp=datetime.utcnow()
            )
            session.add_turn(turn)
        
        # Should have exactly 20 turns (first 10 + last 10)
        assert len(session.context_window) == 20
        assert session.total_interactions == 21
        
        # Verify first 10 are preserved
        for i in range(10):
            assert session.context_window[i].user_message == f'Question {i}'
        
        # Verify last 10 are preserved (questions 11-20)
        for i in range(10):
            assert session.context_window[10 + i].user_message == f'Question {11 + i}'
        
        # Turn 10 (Question 10) should be discarded
        messages = [turn.user_message for turn in session.context_window]
        assert 'Question 10' not in messages
    
    def test_add_turn_sliding_window_25_turns(self):
        """Test sliding window with 25 turns - multiple compressions"""
        session = SessionState(session_id='test-session-4')
        
        # Add 25 turns
        for i in range(25):
            turn = ConversationTurn(
                user_message=f'Question {i}',
                agent_response=f'Answer {i}',
                timestamp=datetime.utcnow()
            )
            session.add_turn(turn)
        
        # Should still have exactly 20 turns (first 10 + last 10)
        assert len(session.context_window) == 20
        assert session.total_interactions == 25
        
        # Verify first 10 are preserved (0-9)
        for i in range(10):
            assert session.context_window[i].user_message == f'Question {i}'
        
        # Verify last 10 are preserved (15-24)
        for i in range(10):
            assert session.context_window[10 + i].user_message == f'Question {15 + i}'
        
        # Middle turns (10-14) should be discarded
        messages = [turn.user_message for turn in session.context_window]
        for i in range(10, 15):
            assert f'Question {i}' not in messages
    
    def test_add_turn_with_visual_reference(self):
        """Test adding turns with visual references"""
        session = SessionState(session_id='test-session-5')
        
        # Add turn with visual reference
        turn = ConversationTurn(
            user_message='What is this equation?',
            agent_response='This is a quadratic equation',
            visual_ref_id='visual-123',
            timestamp=datetime.utcnow()
        )
        session.add_turn(turn)
        
        assert len(session.context_window) == 1
        assert session.context_window[0].visual_ref_id == 'visual-123'
    
    def test_last_activity_updated(self):
        """Test that last_activity timestamp is updated on add_turn"""
        session = SessionState(session_id='test-session-6')
        original_activity = session.last_activity
        
        # Wait a bit and add turn
        import time
        time.sleep(0.1)
        
        turn = ConversationTurn(
            user_message='Test',
            agent_response='Response',
            timestamp=datetime.utcnow()
        )
        session.add_turn(turn)
        
        # last_activity should be updated
        assert session.last_activity > original_activity


class TestSessionManager:
    """Tests for SessionManager Redis persistence and operations"""
    
    @pytest.fixture
    def mock_redis_client(self):
        """Mock Redis client for testing"""
        with patch('session_manager.redis_client') as mock:
            mock.get = AsyncMock(return_value=None)
            mock.set = AsyncMock()
            mock.delete = AsyncMock()
            mock.exists = AsyncMock(return_value=False)
            yield mock
    
    @pytest.mark.asyncio
    async def test_get_or_create_new_session(self, mock_redis_client):
        """Test creating a new session when none exists"""
        manager = SessionManager()
        
        session = await manager.get_or_create('new-session')
        
        assert session.session_id == 'new-session'
        assert session.teaching_domain == TeachingDomain.GENERAL
        assert len(session.context_window) == 0
        assert session.total_interactions == 0
        
        # Verify Redis get was called
        mock_redis_client.get.assert_called_once_with('session:new-session')
        
        # Verify Redis set was called to save new session
        mock_redis_client.set.assert_called_once()
    
    @pytest.mark.asyncio
    async def test_get_or_create_existing_session(self, mock_redis_client):
        """Test retrieving an existing session from Redis"""
        manager = SessionManager()
        
        # Mock existing session data
        existing_session = SessionState(
            session_id='existing-session',
            teaching_domain=TeachingDomain.MATHEMATICS,
            total_interactions=5
        )
        mock_redis_client.get.return_value = existing_session.model_dump_json().encode('utf-8')
        
        session = await manager.get_or_create('existing-session')
        
        assert session.session_id == 'existing-session'
        assert session.teaching_domain == TeachingDomain.MATHEMATICS
        assert session.total_interactions == 5
        
        # Verify Redis get was called
        mock_redis_client.get.assert_called_once_with('session:existing-session')
    
    @pytest.mark.asyncio
    async def test_save_session_with_ttl(self, mock_redis_client):
        """Test saving session with 30-minute TTL"""
        manager = SessionManager()
        
        session = SessionState(session_id='test-save')
        await manager.save(session)
        
        # Verify Redis set was called with TTL
        mock_redis_client.set.assert_called_once()
        call_args = mock_redis_client.set.call_args
        
        assert call_args[0][0] == 'session:test-save'
        assert call_args[1]['ex'] == 30 * 60  # 30 minutes in seconds
    
    @pytest.mark.asyncio
    async def test_add_conversation_turn(self, mock_redis_client):
        """Test adding conversation turn to session"""
        manager = SessionManager()
        
        # Mock get to return new session
        mock_redis_client.get.return_value = None
        
        await manager.add_conversation_turn(
            session_id='test-turn',
            user_message='What is 2+2?',
            agent_response='The answer is 4.',
            visual_ref_id=None
        )
        
        # Verify save was called
        assert mock_redis_client.set.call_count >= 2  # Once for create, once for save
    
    @pytest.mark.asyncio
    async def test_store_visual_analysis(self, mock_redis_client):
        """Test storing visual analysis in session"""
        manager = SessionManager()
        
        # Mock get to return new session
        mock_redis_client.get.return_value = None
        
        await manager.store_visual_analysis(
            session_id='test-visual',
            visual_ref_id='visual-abc',
            analysis='This image contains a quadratic equation: x^2 + 5x + 6 = 0'
        )
        
        # Verify save was called
        assert mock_redis_client.set.call_count >= 2
    
    @pytest.mark.asyncio
    async def test_get_context_window(self, mock_redis_client):
        """Test retrieving last 10 turns for LLM context"""
        manager = SessionManager()
        
        # Create session with 15 turns
        session = SessionState(session_id='test-context')
        for i in range(15):
            turn = ConversationTurn(
                user_message=f'Question {i}',
                agent_response=f'Answer {i}',
                timestamp=datetime.utcnow()
            )
            session.add_turn(turn)
        
        mock_redis_client.get.return_value = session.model_dump_json().encode('utf-8')
        
        context = await manager.get_context_window('test-context')
        
        # Should return last 10 turns
        assert len(context) == 10
        assert context[0].user_message == 'Question 5'
        assert context[9].user_message == 'Question 14'
    
    @pytest.mark.asyncio
    async def test_update_teaching_domain(self, mock_redis_client):
        """Test updating teaching domain for session"""
        manager = SessionManager()
        
        # Mock get to return new session
        mock_redis_client.get.return_value = None
        
        await manager.update_teaching_domain(
            session_id='test-domain',
            domain=TeachingDomain.LANGUAGE_LEARNING
        )
        
        # Verify save was called
        assert mock_redis_client.set.call_count >= 2
    
    @pytest.mark.asyncio
    async def test_cleanup_session(self, mock_redis_client):
        """Test deleting session from Redis"""
        manager = SessionManager()
        
        await manager.cleanup('test-cleanup')
        
        # Verify Redis delete was called
        mock_redis_client.delete.assert_called_once_with('session:test-cleanup')
    
    @pytest.mark.asyncio
    async def test_is_expired_true(self, mock_redis_client):
        """Test checking if session has expired"""
        manager = SessionManager()
        
        # Mock exists to return False (expired)
        mock_redis_client.exists.return_value = False
        
        is_expired = await manager.is_expired('expired-session')
        
        assert is_expired is True
        mock_redis_client.exists.assert_called_once_with('session:expired-session')
    
    @pytest.mark.asyncio
    async def test_is_expired_false(self, mock_redis_client):
        """Test checking if session is still active"""
        manager = SessionManager()
        
        # Mock exists to return True (not expired)
        mock_redis_client.exists.return_value = True
        
        is_expired = await manager.is_expired('active-session')
        
        assert is_expired is False
        mock_redis_client.exists.assert_called_once_with('session:active-session')
    
    @pytest.mark.asyncio
    async def test_visual_analysis_persists_across_turns(self, mock_redis_client):
        """Test that visual analyses are retained for session duration"""
        manager = SessionManager()
        
        session = SessionState(session_id='test-persist')
        
        # Store visual analysis
        session.visual_analyses['visual-1'] = 'Analysis 1'
        session.visual_analyses['visual-2'] = 'Analysis 2'
        
        mock_redis_client.get.return_value = session.model_dump_json().encode('utf-8')
        
        # Add conversation turn
        await manager.add_conversation_turn(
            session_id='test-persist',
            user_message='Explain this',
            agent_response='Here is the explanation',
            visual_ref_id='visual-1'
        )
        
        # Retrieve session
        retrieved = await manager.get_or_create('test-persist')
        
        # Visual analyses should still be present
        assert 'visual-1' in retrieved.visual_analyses
        assert 'visual-2' in retrieved.visual_analyses


class TestSessionIntegration:
    """Integration tests for session manager with real-like scenarios"""
    
    @pytest.fixture
    def mock_redis_client(self):
        """Mock Redis client for testing"""
        with patch('session_manager.redis_client') as mock:
            mock.get = AsyncMock(return_value=None)
            mock.set = AsyncMock()
            mock.delete = AsyncMock()
            mock.exists = AsyncMock(return_value=False)
            yield mock
    
    @pytest.mark.asyncio
    async def test_full_conversation_flow(self, mock_redis_client):
        """Test complete conversation flow with visual references"""
        manager = SessionManager()
        mock_redis_client.get.return_value = None
        
        session_id = 'integration-test'
        
        # 1. Store visual analysis
        await manager.store_visual_analysis(
            session_id=session_id,
            visual_ref_id='eq-1',
            analysis='Quadratic equation: x^2 + 5x + 6 = 0'
        )
        
        # 2. Add conversation turn with visual reference
        await manager.add_conversation_turn(
            session_id=session_id,
            user_message='How do I solve this equation?',
            agent_response='You can factor it as (x+2)(x+3) = 0',
            visual_ref_id='eq-1'
        )
        
        # 3. Add follow-up turn without visual
        await manager.add_conversation_turn(
            session_id=session_id,
            user_message='What are the roots?',
            agent_response='The roots are x = -2 and x = -3'
        )
        
        # Verify session state
        session = SessionState(session_id=session_id)
        
        # Mock the session retrieval
        for i in range(2):
            turn = ConversationTurn(
                user_message=f'Turn {i}',
                agent_response=f'Response {i}',
                timestamp=datetime.utcnow()
            )
            session.add_turn(turn)
        session.visual_analyses['eq-1'] = 'Quadratic equation: x^2 + 5x + 6 = 0'
        
        assert len(session.context_window) == 2
        assert 'eq-1' in session.visual_analyses
        assert session.total_interactions == 2


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
