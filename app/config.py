"""
Application configuration loaded from environment variables.
"""

from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    """Application settings loaded from .env file."""

    # Groq LLM
    GROQ_API_KEY: str
    MODEL_NAME: str = "llama-3.1-8b-instant"
    MODEL_TEMPERATURE: float = 0.1

    # Database (optional — service works without it, just won't persist results)
    DATABASE_URL: str = ""

    # Limits
    MAX_TRANSCRIPT_CHARS: int = 50_000
    MAX_TASKS_PER_MEETING: int = 50

    # Retry
    LLM_MAX_RETRIES: int = 3
    LLM_RETRY_BASE_DELAY: float = 1.0  # seconds

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


@lru_cache()
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
