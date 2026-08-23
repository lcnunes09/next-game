from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Steam — required; no empty defaults (see .env.example).
    # The user's own SteamID is NOT configured: it comes from the signed-in
    # account in the database (see tasks.sync_tasks.resolve_scheduled_steam_id).
    steam_api_key: str = Field(..., min_length=1)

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

    # Serialized recommender artifacts. Deliberately NOT "models": that would
    # collide with models.py (the SQLAlchemy models module) on the import path.
    models_dir: str = "model_artifacts"

    # CORS — comma-separated browser origins (public frontend URL(s); include Docker hostname for compose)
    cors_allow_origins: str = Field(
        default="http://localhost:3000,http://frontend:3000",
        description="Comma-separated origins for FastAPI CORSMiddleware (staging/production: set to your real site URL).",
    )

    def cors_origin_list(self) -> list[str]:
        return [part.strip() for part in self.cors_allow_origins.split(",") if part.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
