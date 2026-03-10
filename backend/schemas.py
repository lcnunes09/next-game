from pydantic import BaseModel, ConfigDict
from typing import Optional, List
from datetime import datetime


# ── User ──────────────────────────────────────────────────────

class UserBase(BaseModel):
    steam_id: str
    display_name: Optional[str] = None
    avatar_url: Optional[str] = None

class UserRead(UserBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    created_at: datetime
    last_sync_at: Optional[datetime] = None


# ── Game ──────────────────────────────────────────────────────

class GameBase(BaseModel):
    steam_appid: int
    name: str
    header_image: Optional[str] = None
    capsule_image: Optional[str] = None

class GameRead(GameBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    igdb_id: Optional[int] = None
    description: Optional[str] = None
    genres: List[str] = []
    themes: List[str] = []
    game_modes: List[str] = []
    player_perspectives: List[str] = []
    developer: Optional[str] = None
    publisher: Optional[str] = None
    release_year: Optional[int] = None
    igdb_rating: Optional[float] = None
    igdb_rating_count: Optional[int] = None
    igdb_aggregated_rating: Optional[float] = None
    hltb_main: Optional[float] = None
    hltb_extra: Optional[float] = None
    hltb_completionist: Optional[float] = None


# ── UserGame ──────────────────────────────────────────────────

class UserGameUpdate(BaseModel):
    status: Optional[str] = None
    personal_rating: Optional[int] = None
    notes: Optional[str] = None

class UserGameRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    playtime_minutes: int = 0
    playtime_2weeks: int = 0
    achievement_count: int = 0
    achievement_unlocked: int = 0
    achievement_score: float = 0.0
    status: str = "backlog"
    personal_rating: Optional[int] = None
    notes: Optional[str] = None
    last_played: Optional[datetime] = None
    game: GameRead


# ── Recommendation ────────────────────────────────────────────

class RecommendationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    steam_appid: int
    name: Optional[str] = None
    header_image: Optional[str] = None
    score: float = 0.0
    als_score: float = 0.0
    content_score: float = 0.0
    explanation_text: Optional[str] = None
    generated_at: datetime
    game: Optional[GameRead] = None


# ── Stats ──────────────────────────────────────────────────────

class LibraryStats(BaseModel):
    total_games: int
    total_playtime_hours: float
    played_count: int
    backlog_count: int
    playing_count: int
    top_genres: List[dict]
    avg_achievement_completion: float


# ── LLM ───────────────────────────────────────────────────────

class ChatMessage(BaseModel):
    message: str
    context_game_ids: Optional[List[int]] = None

class ChatResponse(BaseModel):
    response: str

class ExplainRequest(BaseModel):
    steam_appid: int
