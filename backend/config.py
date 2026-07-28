"""
Configuration management for the Multimodal AI Tutor backend
Loads environment variables and provides centralized settings
"""

from pydantic import ValidationError
from pydantic_settings import BaseSettings
from typing import Optional


class Settings(BaseSettings):
    """Application settings loaded from environment variables"""
    
    # API Keys
    # Groq serves both Whisper (STT) and the text model; Gemini handles vision.
    # Both speak the OpenAI wire protocol, so a single SDK covers all three.
    groq_api_key: str
    gemini_api_key: str
    elevenlabs_api_key: str

    # Optional so an .env still carrying the old OpenAI/Anthropic keys loads
    # without error. Nothing reads them any more.
    openai_api_key: Optional[str] = None
    anthropic_api_key: Optional[str] = None

    # Provider endpoints. Overridable so a swap back to OpenAI is one env var.
    groq_base_url: str = "https://api.groq.com/openai/v1"
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"

    # Models, kept here so the free-tier choices are visible in one place.
    transcription_model: str = "whisper-large-v3-turbo"
    tutor_model: str = "llama-3.3-70b-versatile"
    # Pinned rather than an alias like gemini-flash-latest: an alias can shift
    # under a live demo. Chosen over the larger Flash models because their free
    # tier allows only 20 requests a day, which one demo exhausts; this one
    # sustained 8 back-to-back calls with room to spare. 2.5-flash is retired
    # for new API keys.
    vision_model: str = "gemini-3.1-flash-lite"

    # Gemini 3 models reason before answering, which costs 8-11s on an image
    # analysis that needs none of it. Disabling it brings a screen capture back
    # to ~1s, inside the 4s budget of Requirement 4.7.
    vision_reasoning_effort: str = "none"

    # Redis Configuration
    redis_url: str = "redis://localhost:6379"
    redis_password: Optional[str] = None

    # Comma-separated list of origins allowed to call the API.
    # In production this is the deployed frontend URL.
    allowed_origins: str = "http://localhost:3000,http://localhost:3001"

    # Shared secret the frontend appends to the WebSocket URL. When empty the
    # socket is open, which is fine locally but leaves a public deployment
    # paying for anyone who finds the URL.
    access_token: Optional[str] = None

    @property
    def cors_origins(self) -> list[str]:
        """Allowed origins as a list, ignoring blanks"""
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]
    
    # Performance Settings
    max_concurrent_sessions: int = 100
    session_ttl_minutes: int = 30
    
    # Cost Limits
    daily_cost_limit: float = 5.0
    cost_warning_threshold: float = 4.5
    
    # Latency Targets (seconds)
    audio_only_latency_target: float = 3.0
    audio_visual_latency_target: float = 5.0
    
    # Audio Settings
    max_audio_duration_seconds: int = 120
    min_audio_duration_seconds: float = 0.5
    
    # Image Settings
    max_image_size_mb: int = 5
    max_compressed_image_size_kb: int = 200
    min_image_resolution_dpi: int = 150
    min_image_dimensions: int = 200
    
    # Context Window
    max_conversation_turns: int = 20
    
    # Rate Limiting
    max_requests_per_minute: int = 60
    
    # Cache Settings
    max_cached_phrases: int = 100
    max_cache_size_mb: int = 50
    phrase_cache_threshold: int = 3
    
    class Config:
        env_file = ".env"
        case_sensitive = False


def _load_settings() -> "Settings":
    """
    Build the settings, or say plainly what is missing.

    A missing key surfaces as a pydantic ValidationError at import time, which
    reaches the operator as forty lines of traceback ending in "Field required"
    — accurate, and useless if you are looking at a deploy log wondering what
    to type into which dashboard. On a hosted deploy this is the first thing
    anyone sees, so it is worth spelling out.
    """
    try:
        return Settings()
    except ValidationError as exc:
        missing = [
            str(error["loc"][0]).upper()
            for error in exc.errors()
            if error["type"] == "missing"
        ]

        if not missing:
            raise

        raise RuntimeError(
            "The backend cannot start because these environment variables are "
            f"not set: {', '.join(missing)}.\n"
            "Set them where the service runs (on Render, the service's "
            "Environment tab) or in backend/.env for a local run. "
            "DEPLOYMENT.md lists where each key comes from."
        ) from exc


# Singleton instance
settings = _load_settings()
