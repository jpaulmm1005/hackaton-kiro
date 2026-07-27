"""
Configuration management for the Multimodal AI Tutor backend
Loads environment variables and provides centralized settings
"""

from pydantic_settings import BaseSettings
from typing import Optional


class Settings(BaseSettings):
    """Application settings loaded from environment variables"""
    
    # API Keys
    openai_api_key: str
    elevenlabs_api_key: str
    anthropic_api_key: str
    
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


# Singleton instance
settings = Settings()
