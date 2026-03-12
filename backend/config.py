from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Steam
    steam_api_key: str = ""
    steam_user_id: str = ""

    # IGDB
    igdb_client_id: str = ""
    igdb_client_secret: str = ""

    # Discover catalog (IGDB-sourced games for recommendations outside library)
    catalog_size: int = 5000  # max number of catalog games to ingest (top by rating)

    # Auth
    auth_secret: str = "changeme-in-production"
    api_secret_key: str = "changeme-in-production"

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
