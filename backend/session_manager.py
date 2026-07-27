"""
Session management for the Multimodal AI Tutor
Handles session state persistence, context window management, and Redis operations
"""

import json
import logging
from typing import Optional
from datetime import datetime, timedelta

from models import SessionState, ConversationTurn, TeachingDomain
from redis_client import redis_client
from config import settings

logger = logging.getLogger(__name__)


class SessionManager:
    """Manages session state with Redis persistence"""
    
    def __init__(self):
        self.ttl_seconds = settings.session_ttl_minutes * 60
    
    async def get_or_create(self, session_id: str) -> SessionState:
        """
        Get existing session or create new one
        
        Args:
            session_id: Unique session identifier
            
        Returns:
            SessionState object
        """
        # Try to retrieve from Redis
        session_data = await redis_client.get(f"session:{session_id}")
        
        if session_data:
            # Deserialize from JSON
            session_dict = json.loads(session_data.decode('utf-8'))
            session = SessionState(**session_dict)
            logger.info(f"Retrieved existing session: {session_id}")
        else:
            # Create new session
            session = SessionState(session_id=session_id)
            await self.save(session)
            logger.info(f"Created new session: {session_id}")
        
        return session
    
    async def save(self, session: SessionState):
        """
        Save session state to Redis with TTL
        
        Args:
            session: SessionState to persist
        """
        # Update last activity timestamp
        session.last_activity = datetime.utcnow()
        
        # Serialize to JSON
        session_json = session.model_dump_json()
        
        # Save to Redis with TTL
        await redis_client.set(
            f"session:{session.session_id}",
            session_json.encode('utf-8'),
            ex=self.ttl_seconds
        )
        
        logger.debug(f"Saved session: {session.session_id}")
    
    async def add_conversation_turn(
        self, 
        session_id: str, 
        user_message: str, 
        agent_response: str,
        visual_ref_id: Optional[str] = None
    ):
        """
        Add a conversation turn to the session
        
        Args:
            session_id: Session identifier
            user_message: User's input message
            agent_response: Agent's response
            visual_ref_id: Optional reference to visual analysis
        """
        session = await self.get_or_create(session_id)
        
        turn = ConversationTurn(
            user_message=user_message,
            agent_response=agent_response,
            visual_ref_id=visual_ref_id
        )
        
        session.add_turn(turn)
        await self.save(session)
        
        logger.info(f"Added conversation turn to session {session_id}")
    
    async def store_visual_analysis(
        self, 
        session_id: str, 
        visual_ref_id: str, 
        analysis: str
    ):
        """
        Store visual analysis in session
        
        Args:
            session_id: Session identifier
            visual_ref_id: Unique visual reference ID
            analysis: Analysis text
        """
        session = await self.get_or_create(session_id)
        session.visual_analyses[visual_ref_id] = analysis
        await self.save(session)
        
        logger.info(f"Stored visual analysis {visual_ref_id} in session {session_id}")
    
    async def get_context_window(self, session_id: str) -> list:
        """
        Get conversation context for LLM
        
        Args:
            session_id: Session identifier
            
        Returns:
            List of conversation turns (last 10 for LLM context)
        """
        session = await self.get_or_create(session_id)
        
        # Return last 10 turns for LLM context
        return session.context_window[-10:]
    
    async def update_teaching_domain(
        self, 
        session_id: str, 
        domain: TeachingDomain
    ):
        """
        Update teaching domain for session
        
        Args:
            session_id: Session identifier
            domain: New teaching domain
        """
        session = await self.get_or_create(session_id)
        session.teaching_domain = domain
        await self.save(session)
        
        logger.info(f"Updated teaching domain to {domain} for session {session_id}")
    
    async def cleanup(self, session_id: str):
        """
        Delete session from Redis
        
        Args:
            session_id: Session identifier
        """
        await redis_client.delete(f"session:{session_id}")
        logger.info(f"Cleaned up session: {session_id}")
    
    async def is_expired(self, session_id: str) -> bool:
        """
        Check if session has expired
        
        Args:
            session_id: Session identifier
            
        Returns:
            True if expired, False otherwise
        """
        exists = await redis_client.exists(f"session:{session_id}")
        return not exists


# Global session manager instance
session_manager = SessionManager()
