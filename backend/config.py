from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Steam — required; no empty defaults (see .env.example)
    steam_api_key: str = Field(..., min_length=1)
    steam_user_id: str = Field(..., min_length=1)

    # IGDB
    igdb_client_id: str = Field(..., min_length=1)
    igdb_client_secret: str = Field(..., min_length=1)

    # Discover catalog (IGDB-sourced games for recommendations outside library)
    catalog_size: int = 5000  # max number of catalog games to ingest (top by rating)

    # Auth — JWT signing and FastAPI bearer; minimum lengths match .env.example / README
    auth_secret: str = Field(..., min_length=32)
    api_secret_key: str = Field(..., min_length=32)

    # Database
    database_url: str = "postgresql://nextgame:nextgame@localhost:5432/nextgame"

    # Redis / Celery
    redis_url: str = "redis://localhost:6379/0"

    # Ollama
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "mistral:7b"

    # Models path (for serialized recommender models)
    models_dir: str = "models"


@lru_cache
def get_settings() -> Settings:
    return Settings()
