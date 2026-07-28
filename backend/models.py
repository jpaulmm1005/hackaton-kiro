"""
Data models for the Multimodal AI Tutor
Defines session state, conversation turns, and message schemas
"""

from pydantic import BaseModel, Field
from typing import List, Dict, Optional, Any
from datetime import datetime
from enum import Enum


class MessageType(str, Enum):
    """WebSocket message types"""
    AUDIO_CHUNK = "audio_chunk"
    TRANSCRIPTION = "transcription"
    IMAGE_CAPTURE = "image_capture"
    TEXT_RESPONSE = "text_response"
    AUDIO_RESPONSE = "audio_response"
    ERROR = "error"
    CONTROL = "control"
    INFO = "info"
    AUDIO_VISUAL = "audio_visual"  # audio + screenshot in one turn
    # Marks the end of a synthesised reply. The stream is otherwise only
    # bounded by silence, which leaves the client unable to tell a finished
    # answer from a slow one — and unable to play the chunks as one sound.
    AUDIO_COMPLETE = "audio_complete"


class TeachingDomain(str, Enum):
    """Available teaching domains"""
    MATHEMATICS = "mathematics"
    LANGUAGE_LEARNING = "language_learning"
    DESIGN = "design"
    GENERAL = "general"


class LanguageCode(str, Enum):
    """Supported languages"""
    ENGLISH = "en"
    SPANISH = "es"
    FRENCH = "fr"
    MANDARIN = "zh"


class ProficiencyLevel(str, Enum):
    """CEFR language proficiency levels"""
    A1 = "A1"
    A2 = "A2"
    B1 = "B1"
    B2 = "B2"
    C1 = "C1"
    C2 = "C2"


class ConversationTurn(BaseModel):
    """Represents a single conversation turn (user + agent)"""
    user_message: str
    agent_response: str
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    visual_ref_id: Optional[str] = None


class VisualAnalysis(BaseModel):
    """Visual content analysis result"""
    visual_ref_id: str
    content_types: List[str] = []  # ['text', 'diagram', 'equation', 'code', 'design_element']
    extracted_text: Optional[str] = None
    mathematical_expressions: List[str] = []
    design_elements: Optional[Dict[str, Any]] = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class SessionState(BaseModel):
    """Session state stored in Redis"""
    session_id: str
    teaching_domain: TeachingDomain = TeachingDomain.GENERAL
    target_language: Optional[LanguageCode] = None
    proficiency_level: Optional[ProficiencyLevel] = None
    context_window: List[ConversationTurn] = []
    visual_analyses: Dict[str, str] = {}  # visual_ref_id -> analysis_text
    created_at: datetime = Field(default_factory=datetime.utcnow)
    last_activity: datetime = Field(default_factory=datetime.utcnow)
    total_interactions: int = 0
    api_requests: Dict[str, int] = {}  # service_name -> request_count
    estimated_cost: float = 0.0

    # Privacy consent (Requirements 13.7, 13.8, 13.9)
    visual_consent: bool = False   # user accepted the screen capture notice
    history_consent: bool = False  # user opted into 30-day session history
    
    def add_turn(self, turn: ConversationTurn):
        """
        Add a conversation turn to the context window
        Implements sliding window: retain first 10 + last 10 of 20 turns
        """
        self.context_window.append(turn)
        
        # Sliding window logic: when exceeding 20 turns, keep first 10 + last 10
        if len(self.context_window) > 20:
            # Keep first 10 and last 10, discard middle (turns 11-19)
            self.context_window = (
                self.context_window[:10] + 
                self.context_window[-10:]
            )
        
        self.last_activity = datetime.utcnow()
        self.total_interactions += 1


class WebSocketMessage(BaseModel):
    """Base WebSocket message structure"""
    type: MessageType
    session_id: str
    payload: Any
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class AudioChunkMessage(WebSocketMessage):
    """Audio chunk message"""
    type: MessageType = MessageType.AUDIO_CHUNK
    payload: bytes


class ImageCaptureMessage(WebSocketMessage):
    """Image capture message"""
    type: MessageType = MessageType.IMAGE_CAPTURE
    payload: bytes


class TranscriptionMessage(WebSocketMessage):
    """Transcription result message"""
    type: MessageType = MessageType.TRANSCRIPTION
    payload: str


class AudioResponseMessage(WebSocketMessage):
    """TTS audio response message"""
    type: MessageType = MessageType.AUDIO_RESPONSE
    payload: bytes


class ErrorMessage(WebSocketMessage):
    """Error message"""
    type: MessageType = MessageType.ERROR
    payload: Dict[str, str]  # {module: str, error_type: str, message: str}


class ControlMessage(WebSocketMessage):
    """Control message for session management"""
    type: MessageType = MessageType.CONTROL
    payload: Dict[str, Any]  # {action: str, params: dict}
