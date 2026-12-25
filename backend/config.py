import re
from functools import lru_cache

from typing import Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_GUID_RE = re.compile(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Steam — required; no empty defaults (see .env.example).
    # The user's own SteamID is NOT configured: it comes from the signed-in
    # account in the database (see tasks.sync_tasks.resolve_scheduled_steam_id).
    steam_api_key: str = Field(..., min_length=1)

    # IGDB
    igdb_client_id: str = Field(..., min_length=1)
    igdb_client_secret: str = Field(..., min_length=1)

    # Xbox — optional. NextGame must run fully on Steam alone: linking Xbox
    # needs a Microsoft app registration, which is real setup friction and
    # cannot be a precondition for using the app at all.
    xbox_client_id: str | None = None
    xbox_client_secret: str | None = None
    xbox_redirect_uri: str = "http://localhost:8000/api/platforms/xbox/callback"

    @field_validator("xbox_client_id", "xbox_client_secret", mode="before")
    @classmethod
    def _strip_xbox_values(cls, value: Any) -> Any:
        """Stray spaces or a Windows line ending in .env would pass the checks
        below and still be rejected by Microsoft, so one trimmed value is both
        checked and used."""
        return value.strip() if isinstance(value, str) else value

    @property
    def xbox_config_problem(self) -> str | None:
        """
        Why Xbox cannot be linked, or None when the settings look usable.

        A wrong value here does not fail in NextGame: Microsoft's sign-in page
        answers "unauthorized_client" instead, which says nothing about which
        setting is at fault. So the values are checked up front. The message
        names the setting only, never its value.
        """
        client_id = self.xbox_client_id or ""
        secret = self.xbox_client_secret or ""
        if not client_id or not secret:
            return (
                "Xbox is not configured. Set XBOX_CLIENT_ID and XBOX_CLIENT_SECRET "
                "to link an Xbox account; NextGame works without them."
            )
        if client_id.startswith("op://") or secret.startswith("op://"):
            return (
                "XBOX_CLIENT_ID or XBOX_CLIENT_SECRET still holds an unresolved "
                "1Password reference, so 1Password did not fill it in. Sign in to "
                "1Password again (or run `next-game secrets off`), then run "
                "`next-game up`; a plain restart does not read 1Password."
            )
        if not _GUID_RE.fullmatch(client_id):
            return (
                "XBOX_CLIENT_ID is not an Application (client) ID. It should look "
                "like 00000000-0000-0000-0000-000000000000 and come from the "
                "app's Overview page in Azure. If your secrets come from 1Password, check "
                "that item's XBOX_CLIENT_ID field: with 1Password on, its value is used "
                "instead of the one in .env, and `next-game up` (not restart) applies "
                "a change. See docs/platforms.md (Xbox)."
            )
        if secret.startswith("your_"):
            return (
                "XBOX_CLIENT_SECRET still holds the example text. Paste the secret "
                "Value from Azure. See docs/platforms.md (Xbox)."
            )
        return None

    @property
    def xbox_configured(self) -> bool:
        """Both halves present and shaped like real Azure values."""
        return self.xbox_config_problem is None

    # Discover catalog (IGDB-sourced games for recommendations outside library)
    catalog_size: int = 5000  # max number of catalog games to ingest (top by rating)

    # Auth — JWT signing and FastAPI bearer; minimum lengths match .env.example / README
    auth_secret: str = Field(..., min_length=32)
    api_secret_key: str = Field(..., min_length=32)

    # Database
    database_url: str = "postgresql://nextgame:nextgame@localhost:5432/nextgame"

    # Redis — app cache, rate limiter, and per-run counters (retrain_trigger,
    # psn_rate_limit). Logical DB 0.
    redis_url: str = "redis://localhost:6379/0"

    # Celery broker + result backend — deliberately a SEPARATE logical DB
    # (1) from redis_url's DB 0. Both used to share DB 0, which meant any
    # future cache eviction policy (maxmemory-policy) on the app's own
    # cache/rate-limiter keys could just as easily evict an in-flight Celery
    # task or unread task result — a correctness bug, not just a cache miss.
    # Splitting DBs first, before ever touching eviction policy, is the
    # cheaper and lower-risk fix (see perf/redis-logical-db-split).
    celery_redis_url: str = "redis://localhost:6379/1"

    # Encryption of stored platform tokens (specs/token-encryption.md). One key,
    # or several separated by commas or new lines (newest first, so keys can be
    # rotated). The variable wins over the file. `next-game` creates the file on
    # first run and mounts it into the containers; neither value is ever logged.
    token_encryption_key: str | None = None
    token_encryption_key_file: str | None = None

    # Whether the local AI (Ollama) is used at all. Off means no chat, mood
    # search, AI explanations or review check, and nothing here talks to
    # Ollama. Set by `next-game ai on|off` (specs/model-lifecycle.md, Phase 4).
    ai_enabled: bool = True

    # Whether Xbox and PlayStation sync once a day on their own. Set by
    # `next-game daily-sync on|off` (specs/year-wrap-up-truthful-data.md).
    daily_platform_sync: bool = True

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

    # The address the browser uses when LAN access is on (`next-game lan on`
    # sets NG_PUBLIC_URL). Empty when the app is only used on this PC.
    ng_public_url: str = Field(
        default="",
        description="The app's public address, e.g. http://192.168.1.50:3000. Used to know which addresses a browser may be sent back to.",
    )

    def allowed_app_origins(self) -> set[str]:
        """
        Every browser address the app is served on, normalised (lower case, no
        trailing slash): the CORS list, the public address, and the loopback
        aliases on the same ports. Used to decide where a redirect may go.
        """
        configured = [o.rstrip("/").lower() for o in self.cors_origin_list()]
        if self.ng_public_url.strip():
            configured.append(self.ng_public_url.strip().rstrip("/").lower())
        origins = set(configured)
        for origin in configured:
            port = origin.rsplit(":", 1)[-1] if origin.count(":") >= 2 else ""
            if port.isdigit():
                for host in ("localhost", "127.0.0.1", "[::1]"):
                    origins.add(f"http://{host}:{port}")
        return origins

    def cors_origin_list(self) -> list[str]:
        return [part.strip() for part in self.cors_allow_origins.split(",") if part.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
