from pydantic import BaseModel, ConfigDict, Field, computed_field, StrictBool
from typing import Optional, List, Literal
from datetime import datetime


# ── User ──────────────────────────────────────────────────────

class UserBase(BaseModel):
    # None for an account linked through another platform
    steam_id: Optional[str] = None
    display_name: Optional[str] = None
    avatar_url: Optional[str] = None

class UserRead(UserBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    created_at: datetime
    last_sync_at: Optional[datetime] = None
    time_zone: str = "UTC"


class TimeZoneUpdate(BaseModel):
    """An IANA zone name; the endpoint checks it against the zone database."""
    time_zone: str = Field(max_length=64)


# ── Game ──────────────────────────────────────────────────────

class GameBase(BaseModel):
    steam_appid: Optional[int] = None  # None for catalog-only (IGDB) games
    name: str
    header_image: Optional[str] = None
    capsule_image: Optional[str] = None
    #: IGDB's portrait cover — GameCard's portrait-grid fallback for a
    #: non-Steam game. Never header_image's shape; see models.py.
    igdb_cover_url: Optional[str] = None
    #: IGDB's widescreen artwork — the universal wide image across all three
    #: platforms once IGDB-matched; header_image is Steam-only banner-shaped.
    igdb_artwork_url: Optional[str] = None
    #: The chosen artwork's real pixel dimensions — lets the frontend detect
    #: a mismatched aspect ratio (e.g. a portrait pick that slipped past the
    #: landscape filter) and fall back to the placeholder instead of force-
    #: cropping it. Null on rows ingested before these columns existed.
    igdb_artwork_width: Optional[int] = None
    igdb_artwork_height: Optional[int] = None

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
    # Full precision behind release_year above — populated only by ingest
    # paths written after this field existed (the new-releases lane); null
    # on most of the existing catalog, which release_year already covers.
    first_release_date: Optional[datetime] = None
    igdb_rating: Optional[float] = None
    igdb_rating_count: Optional[int] = None
    igdb_aggregated_rating: Optional[float] = None
    hltb_main: Optional[float] = None
    hltb_extra: Optional[float] = None
    hltb_completionist: Optional[float] = None
    hltb_coop: Optional[float] = None
    hltb_listed_no_data: Optional[bool] = None
    hltb_enriched_at: Optional[datetime] = None
    igdb_enriched_at: Optional[datetime] = None
    # Real player-voted community tags (Souls-like, Roguelike, Difficult, ...)
    # — distinct from genres/themes above, which are IGDB's own categorization.
    steam_tags: Optional[list[str]] = None
    # IGDB's own "where can I get this" — catalog-wide platform availability,
    # not this user's ownership (see UserGame.platforms for that). Null on
    # rows never re-checked since 0065_game_igdb_platforms existed.
    igdb_platforms: Optional[list[str]] = None
    # Failed-lookup bookkeeping (services/enrichment_state.py). Read from the
    # row to work out `enrichment_state` below but kept out of the JSON: the
    # library list sends hundreds of these, and only the state matters.
    igdb_attempts: int = Field(default=0, exclude=True)
    hltb_attempts: int = Field(default=0, exclude=True)
    igdb_last_error: Optional[str] = Field(default=None, exclude=True)
    hltb_last_error: Optional[str] = Field(default=None, exclude=True)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def enrichment_state(self) -> Literal["ok", "retrying", "gave_up"]:
        """`retrying` while a lookup keeps failing and is still pending,
        `gave_up` once it stopped trying, otherwise `ok`."""
        from services import enrichment_state

        return enrichment_state.state(self)


# ── UserGame ──────────────────────────────────────────────────

VALID_STATUSES = {"backlog", "playing", "played", "paused", "abandoned"}
VALID_TROPHY_HUNT_GOALS = {"base", "full"}
TrophyHuntGoal = Literal["base", "full"]

class UserGameUpdate(BaseModel):
    status: Optional[str] = None
    # Only meaningful alongside `status`. Omitted or True: lock status to the
    # given value (the existing "user set this by hand" behavior). Explicit
    # False: release the lock and let the server recompute status from
    # playtime/achievements — `status` in the same request is ignored in
    # that case, since "reset to auto" means the server decides, not the
    # client's possibly-stale guess.
    status_locked: Optional[bool] = None
    personal_rating: Optional[int] = None
    notes: Optional[str] = None
    hidden: Optional[bool] = None
    is_favorite: Optional[bool] = None
    trophy_hunting: Optional[bool] = None
    trophy_hunt_goal: Optional[TrophyHuntGoal] = None


class LibraryMergeRequest(BaseModel):
    loser_game_id: int
    winner_game_id: int
    allow_same_platform_conflict: bool = False


class GamePlatformRefRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    platform: str
    platform_game_id: str


class UnlinkPlatformRefResponse(BaseModel):
    removed_ref_id: int
    platform: str
    platform_game_id: str
    message: str
    remaining_refs: list[GamePlatformRefRead]

class UserGameSourceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    platform: str
    #: "digital" | "physical" — see UserGameSource.format's own docstring on
    #: why this can't be inferred and is corrected per-source, not per-game.
    format: str
    #: Per-source evidence — lets the UI show which platform a game's
    #: combined totals actually came from instead of only the summed
    #: total. Null across the board for a manually added copy that has
    #: never actually synced (see UserGameSource's own nullability notes).
    playtime_minutes: Optional[int] = None
    achievements_unlocked: Optional[int] = None
    achievements_total: Optional[int] = None
    last_played: Optional[datetime] = None
    #: A user-set override for which source is "the one I'm playing" — see
    #: 0043. Takes priority over inferring it from last_played, which a
    #: manually recorded copy never has.
    is_current: bool = False

#: One game's details loading: ``pending`` until both lookups (genres and
#: play-time estimate) were attempted, then ``ready`` when either found
#: something or ``unavailable`` when neither did. "Not pending" is the same
#: rule ``services.sync_status.build_details`` counts as done.
GameDetailsState = Literal["pending", "ready", "unavailable"]


def game_details_state(game: GameRead) -> GameDetailsState:
    if game.igdb_enriched_at is None or game.hltb_enriched_at is None:
        return "pending"
    has_times = any(
        t is not None for t in (game.hltb_main, game.hltb_extra, game.hltb_completionist, game.hltb_coop)
    )
    return "ready" if game.genres or has_times else "unavailable"


class UserGameRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    playtime_minutes: int = 0
    playtime_2weeks: int = 0
    achievement_count: int = 0
    achievement_unlocked: int = 0
    achievement_score: float = 0.0
    status: str = "backlog"
    status_locked: bool = False
    hidden: bool = False
    is_favorite: bool = False
    trophy_hunting: bool = False
    trophy_hunt_goal: Optional[TrophyHuntGoal] = None
    personal_rating: Optional[int] = None
    notes: Optional[str] = None
    last_played: Optional[datetime] = None
    #: Derived at read time from last_played + user_profile.active_window_days
    #: (see specs/active-status.md). Never stored.
    active: bool = False
    #: True when auto-pause is enabled and skipped this unlocked playing row
    #: because last_played is missing (see specs/active-status.md).
    auto_pause_skipped_no_date: bool = False
    #: Which platforms this entry has evidence from — "steam", "xbox".
    platforms: list[str] = []
    #: One row per platform this entry is owned on, each with its own
    #: digital/physical format — a game can be owned on the same platform
    #: both ways (a PS4 disc and a separately-linked PS4 digital purchase),
    #: so this is a list, not a single value alongside `platforms` above.
    sources: list[UserGameSourceRead] = []
    #: Which subscription catalogs (Game Pass, PS Plus) this owned game also
    #: happens to be in right now — informational, ownership already stands
    #: on its own. None when it's in no subscription catalog.
    subscription_sources: Optional[list[str]] = None
    game: GameRead

    @computed_field  # type: ignore[prop-decorator]
    @property
    def details_state(self) -> GameDetailsState:
        """Whether this game's details (genres, play-time estimate) are still loading."""
        return game_details_state(self.game)


class LibraryMergeResponse(UserGameRead):
    merge_id: int


class MergeHistoryRead(BaseModel):
    id: int
    winner_game_id: int
    loser_game_id: int
    winner_name: str
    loser_name: str
    merge_source: str
    created_at: datetime
    undone_at: Optional[datetime] = None
    can_undo: bool


class UndoMergeResponse(BaseModel):
    merge_id: int
    restored: UserGameRead
    winner: UserGameRead
    undone_at: datetime


# ── Recommendation ────────────────────────────────────────────

class RecommendationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    game_id: int
    steam_appid: Optional[int] = None  # Xbox/PSN games have no Steam appid at all
    name: Optional[str] = None
    header_image: Optional[str] = None
    score: float = 0.0
    als_score: float = 0.0
    content_score: float = 0.0
    learned_score: Optional[float] = None
    novelty_score: Optional[float] = None
    quality_prior_score: Optional[float] = None
    using_learned_ranker: Optional[bool] = None
    diversity_badge: Optional[str] = None
    diversity_score: Optional[float] = None  # Semantic similarity score (0-1)
    strength_score: Optional[float] = None  # Uncalibrated recommendation strength (0-100)
    strength_factors: Optional[dict[str, str]] = None  # Human-readable factor breakdown
    explanation_text: Optional[str] = None
    generated_at: datetime
    # RecommendationDelivered.id for this row's delivery — the frontend reports
    # view/interaction tracking events against this, not game_id.
    delivered_id: Optional[int] = None
    # Which of the user's linked platforms this game is owned on (e.g. ["steam", "xbox"]).
    platforms: list[str] = []
    # Which subscriptions ALSO grant access (e.g. ["gamepass_console"]) — informational,
    # since a library game is already owned regardless.
    subscription_sources: Optional[list[str]] = None
    game: Optional[GameRead] = None


class MoodMatchRead(BaseModel):
    """One Mood Search result — a real, retrieved Game the model picked
    from a bounded candidate list, never a name it invented. Backlog
    matches (in_backlog=True) are already owned; the rest are unowned
    catalog games that already passed the same exclusion filters every
    other lane uses (dismissed/disliked/wishlisted/DLC/erotic)."""
    model_config = ConfigDict(from_attributes=True)
    game_id: int
    name: str
    steam_appid: Optional[int] = None
    header_image: Optional[str] = None
    igdb_cover_url: Optional[str] = None
    in_backlog: bool
    similarity: float
    reason: str
    game: Optional[GameRead] = None


class MoodSearchRead(BaseModel):
    """Response for POST /api/llm/mood. `note` carries an honest static
    message when there's nothing to show (no candidates, or the model
    found no confident match) — never a fabricated result."""
    query: str
    matches: List[MoodMatchRead] = []
    note: Optional[str] = None


class DiscoverItemRead(BaseModel):
    """One discover recommendation (live, not persisted). steam_appid is optional for catalog-only games."""
    model_config = ConfigDict(from_attributes=True)
    game_id: int
    steam_appid: Optional[int] = None
    name: Optional[str] = None
    header_image: Optional[str] = None
    score: float = 0.0
    als_score: float = 0.0
    content_score: float = 0.0
    learned_score: Optional[float] = None
    novelty_score: Optional[float] = None
    quality_prior_score: Optional[float] = None
    using_learned_ranker: Optional[bool] = None
    diversity_badge: Optional[str] = None
    strength_score: Optional[float] = None  # Uncalibrated recommendation strength (0-100)
    strength_factors: Optional[dict[str, str]] = None  # Human-readable factor breakdown
    diversity_score: Optional[float] = None  # Semantic similarity score (0-1)
    # Which subscriptions grant access to this game (e.g. ["gamepass_console"]),
    # empty/absent for games reachable only through the general catalog pool.
    subscription_sources: Optional[list[str]] = None
    # Wishlist rows only: which platform the user intends to play this on
    # once they get it. Always null for a plain (not-yet-wishlisted) discover row.
    intended_platform: Optional[str] = None
    # RecommendationDelivered.id for this row's delivery — the frontend reports
    # view/interaction tracking events against this, not game_id. Null for
    # wishlist rows, which aren't a scored delivery.
    delivered_id: Optional[int] = None
    game: Optional[GameRead] = None


class WishlistItemRead(BaseModel):
    """One pinned/wishlisted discover game."""
    model_config = ConfigDict(from_attributes=True)
    game_id: int
    steam_appid: Optional[int] = None
    name: Optional[str] = None
    header_image: Optional[str] = None


class ContinuePlayingItemRead(BaseModel):
    """One stale "playing" game worth resurfacing (live, not persisted)."""
    model_config = ConfigDict(from_attributes=True)
    game_id: int
    steam_appid: Optional[int] = None
    name: Optional[str] = None
    header_image: Optional[str] = None
    score: float = 0.0
    taste_fit_score: float = 0.0
    staleness_score: float = 0.0
    # See specs/enhanced-recommendations.md Phase 7 Round 3 ranking terms
    # (see hybrid.CONTINUE_PLAYING_WEIGHT_*): how much
    # is already invested (completion tier + favorite + own rating) and the
    # game's own quality prior — surfaced so the card can show why a game
    # ranks where it does.
    investment_score: float = 0.0
    quality_score: Optional[float] = None
    # Under an hour in and no real progress — shown in a reserved minority of
    # slots as "give it a real try", not as something left unfinished.
    barely_started: bool = False
    # RecommendationDelivered.id for this row — report view/interaction
    # tracking against it, and what the lane's own rotation reads.
    delivered_id: Optional[int] = None
    # The same computed reasons the AI nudge is built from (services/
    # nudge_reasons.py), as short card labels — so the WHY is visible
    # before the nudge is expanded, and the two can never disagree.
    reason_chips: list[str] = []
    playtime_minutes: int = 0
    last_played: Optional[datetime] = None
    days_since_played: int = 0
    platforms: list[str] = []
    subscription_sources: Optional[list[str]] = None
    # "playing" | "paused" — matters for the AI nudge's own framing: a
    # paused game was deliberately set aside by the user, not silently
    # neglected, and compute_auto_status() never assigns "paused" itself.
    status: Optional[str] = None
    # Real per-game completion signal (see services/completion.py) — the
    # same number the AI nudge is grounded in, so the card can show it too.
    achievement_unlocked: Optional[int] = None
    achievement_count: Optional[int] = None
    completion_percent: Optional[int] = None
    completion_kind: Optional[str] = None  # "achievements" | "hltb" | "unknown"
    completion_tier: Optional[str] = None
    hltb_progress_ratio: Optional[float] = None
    # Whether IGDB lists any DLC/expansion for this game — never a claim
    # about why anything is locked, just a fact the nudge may hedge with.
    has_dlc: bool = False
    game: Optional[GameRead] = None


# ── Stats ──────────────────────────────────────────────────────

class PlayedGameEntry(BaseModel):
    game_id: int
    name: str
    steam_appid: Optional[int] = None  # Xbox/PSN games have no Steam appid at all
    playtime_minutes: int
    header_image: Optional[str] = None
    igdb_cover_url: Optional[str] = None

class LibraryStats(BaseModel):
    # Library
    total_games: int
    total_playtime_hours: float
    avg_playtime_hours: float
    library_since_year: Optional[int] = None   # year of oldest played game
    recently_active_count: int
    active_count: int = 0
    active_window_days: int = 7

    # Status breakdown
    played_count: int
    playing_count: int
    backlog_count: int
    paused_count: int
    abandoned_count: int

    # Achievements
    total_achievements_unlocked: int
    total_achievements_possible: int
    perfect_games: int
    perfect_games_achievement_count: int
    games_with_achievements: int
    games_no_achievement_system: int   # played games Steam confirms have no achievements
    avg_achievement_completion: float  # mean per-game %; only games with playtime > 0 and achievements
    avg_rarity_score: float            # weighted rarity score (our metric)

    # Playtime
    top_played: List[PlayedGameEntry]            # top 5 all-time
    top_played_this_year: List[PlayedGameEntry]  # top 5 played in current year

    top_genres: List[dict]


# ── LLM ───────────────────────────────────────────────────────

class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    # Empty is allowed: an old thread may hold an empty assistant turn, and
    # one such turn must not make every later message a 422. The server
    # drops empty turns before they reach the model (_trim_history).
    content: str = Field(max_length=2000)

class ChatMessage(BaseModel):
    # An empty message is allowed through validation so the chat can answer it
    # with a friendly reply instead of a raw 422 (see llm.chat_guard).
    message: str = Field(min_length=0, max_length=500)
    context_game_ids: Optional[List[int]] = None
    # Prior turns of the same thread, oldest first, so a follow-up ("which
    # of those have I started?") has something to resolve against. The
    # server trims further (see llm.ollama_client._trim_history); this cap
    # only bounds the request body.
    history: Optional[List[ChatTurn]] = Field(default=None, max_length=10)
    # The saved thread this message belongs to (ChatSession.id), so deleting the
    # thread can also delete the turns kept for it (services.chat_learning).
    thread_id: Optional[str] = Field(default=None, max_length=64)

class ChatGameRef(BaseModel):
    """A library game an answer names, for the card under the answer."""
    game_id: int
    name: str
    status: str
    hours: float
    steam_appid: Optional[int] = None
    header_image: Optional[str] = None
    igdb_cover_url: Optional[str] = None


class ChatChip(BaseModel):
    """A tap-to-answer button under a clarifying question: `label` is shown,
    `message` is what tapping it sends. Both are written by the backend from
    the player's own library."""
    label: str
    message: str


class ChatResponse(BaseModel):
    response: str
    # How the answer was made: "model", "model_checked", "facts_only" or
    # "notice" or "direct" (see llm.ollama_client.ChatReport).
    source: str = "model"
    dropped_sentences: int = 0
    # Up to five library games the answer names (never games it does not).
    games: List[ChatGameRef] = []
    # The saved turn, for thumbs and corrections; None when learning is off.
    turn_id: Optional[int] = None
    # A filter word the chat did not recognise, when the player may teach it.
    suggest_word: Optional[str] = None
    # Up to four answers to offer when the reply is a clarifying question.
    chips: List[ChatChip] = []


class ChatFeedbackIn(BaseModel):
    turn_id: int
    rating: Optional[int] = Field(default=None, ge=-1, le=1)
    correction: Optional[str] = Field(default=None, max_length=500)
    correction_game_id: Optional[int] = None


class ExplainRequest(BaseModel):
    steam_appid: int


class LlmWarmRead(BaseModel):
    """POST /api/llm/warm — the load was scheduled, not finished."""
    status: Literal["warming", "disabled"]


class LlmStatusRead(BaseModel):
    """GET /api/llm/status — whether the chat model is in memory right now."""
    state: Literal["loaded", "unloaded", "unavailable", "disabled"]
    model: str
    expires_at: Optional[str] = None


# ── Tracking Events (Phase 0A) ────────────────────────────────────

class RecommendationDeliveredCreate(BaseModel):
    user_id: int
    game_id: int
    rank_position: int
    recommendation_batch_id: str
    model_version: str
    ranking_config_version: str

class RecommendationDeliveredRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    user_id: int
    game_id: int
    rank_position: int
    recommendation_batch_id: str
    model_version: str
    ranking_config_version: str
    delivered_at: datetime

class RecommendationViewedCreate(BaseModel):
    delivered_id: int

class RecommendationViewedRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    delivered_id: int
    viewed_at: datetime

class RecommendationInteractedCreate(BaseModel):
    delivered_id: int
    interaction_type: str

class RecommendationInteractedRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    delivered_id: int
    interaction_type: str
    interacted_at: datetime


# ── User Preferences (see specs/enhanced-recommendations.md Phase 1) ──

class UserProfileCreate(BaseModel):
    questionnaire_responses: Optional[str] = None
    taste_description: Optional[str] = None

class UserProfileUpdate(BaseModel):
    questionnaire_responses: Optional[str] = None
    taste_description: Optional[str] = None
    exploration_preference: Optional[float] = None
    taste_recency_emphasis: Optional[float] = None
    has_gamepass: Optional[bool] = None
    gamepass_tier: Optional[str] = None  # "console" | "pc" | "ultimate"
    has_ps_plus: Optional[bool] = None
    auto_pause_enabled: Optional[bool] = None
    auto_pause_months: Optional[int] = Field(default=None, ge=1, le=24)
    auto_pause_require_other_game: Optional[bool] = None
    active_window_days: Optional[int] = Field(default=None, ge=1, le=90)
    merge_history_retention_days: Optional[int] = Field(default=None, ge=0, le=3650)

class UserProfileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    user_id: int
    questionnaire_responses: Optional[str] = None
    taste_description: Optional[str] = None
    questionnaire_completed_at: Optional[datetime] = None
    # Matches UserProfile.exploration_preference's own DB default (models.py)
    # and the MMR fallback in recommender/hybrid.py — all three previously
    # disagreed (0.5 here, 0.35 elsewhere), so the API could report a
    # confidence value the ranker never actually used.
    exploration_preference: float = 0.35
    taste_recency_emphasis: float = 0.0
    has_gamepass: bool = False
    gamepass_tier: Optional[str] = None
    has_ps_plus: bool = False
    auto_pause_enabled: bool = False
    auto_pause_months: int = 2
    auto_pause_require_other_game: bool = True
    active_window_days: int = 7
    merge_history_retention_days: int = 90
    created_at: datetime
    updated_at: datetime


class AutoPausePreviewRead(BaseModel):
    would_pause: int
    would_resume: int
    skipped_no_date: int
    active_count: int
    has_recent_other_game: bool

class UserReviewCreate(BaseModel):
    game_id: int
    review_text: str
    rating: Optional[int] = None
    would_recommend: Optional[bool] = None

class UserReviewUpdate(BaseModel):
    review_text: Optional[str] = None
    rating: Optional[int] = None
    would_recommend: Optional[bool] = None

class UserReviewRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    user_id: int
    game_id: int
    review_text: str
    rating: Optional[int] = None
    would_recommend: Optional[bool] = None
    created_at: datetime
    updated_at: datetime
    game: Optional[GameRead] = None

class ReviewImproveRequest(BaseModel):
    review_text: str

class ReviewImproveResponse(BaseModel):
    improved_text: str

class RankingConfigCreate(BaseModel):
    version: str
    content_weight: float
    learned_weight: float
    novelty_weight: float
    created_by: Optional[str] = None
    notes: Optional[str] = None

class RankingConfigRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    version: str
    content_weight: float
    learned_weight: float
    novelty_weight: float
    is_active: bool
    created_at: datetime
    created_by: Optional[str] = None
    notes: Optional[str] = None


# --- Recommendation Feedback Schemas (Phase 0A-v2) ---

class RecommendationFeedbackCreate(BaseModel):
    game_id: int
    feedback_type: str  # 'like' | 'dislike'
    recommendation_id: Optional[int] = None
    rank_position: Optional[int] = None

class RecommendationFeedbackRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    user_id: int
    game_id: int
    recommendation_id: Optional[int] = None
    feedback_type: str
    model_version: Optional[str] = None
    rank_position: Optional[int] = None
    created_at: datetime
    removed_at: Optional[datetime] = None
    game: Optional[GameRead] = None

class GenreCount(BaseModel):
    genre: str
    count: int

class ThemeCount(BaseModel):
    theme: str
    count: int

class DeveloperCount(BaseModel):
    developer: str
    count: int

class FeedbackStatsRead(BaseModel):
    """What actually drove a like/dislike verdict on a recommendation —
    genre, theme, and developer fit. Deliberately no length stat: liking
    a recommendation isn't about how long the game is."""
    liked_genres: list[GenreCount]
    disliked_genres: list[GenreCount]
    liked_themes: list[ThemeCount]
    disliked_themes: list[ThemeCount]
    liked_developers: list[DeveloperCount]
    disliked_developers: list[DeveloperCount]
    total_likes: int
    total_dislikes: int


class RankerQualityStats(BaseModel):
    """From the most recent RankerEvalRun. status="no_data" (every
    numeric field null) whenever no retrain has run yet for this
    account — not a 0.0, which would misleadingly read as "evaluated,
    scored zero"."""
    status: str  # "evaluated" | "no_data"
    last_evaluated_at: Optional[datetime] = None
    ndcg_at_10: Optional[float] = None
    mrr: Optional[float] = None
    baseline_ndcg_at_10: Optional[float] = None
    previous_ndcg_at_10: Optional[float] = None
    n_test: Optional[int] = None
    note: str


class ComparisonQualityStats(BaseModel):
    """Weak-comparison rate over the CURRENT persisted library batch only
    — see hybrid.classify_comparison_strength. Discover isn't included:
    it's live/regenerated on every call, with no stable batch to report
    a rate against."""
    status: str  # "evaluated" | "no_data"
    batch_generated_at: Optional[datetime] = None
    total: int = 0
    strong: int = 0
    weak: int = 0
    ungrounded: int = 0
    weak_rate: Optional[float] = None
    note: str


class ExplanationQualityStats(BaseModel):
    """Mean explanation_grounding_score across the current batch's
    already-generated explanations — most rows won't have one yet (only
    set when a "why you'd like this" is actually opened), so `scored` is
    usually well below the batch size."""
    status: str  # "evaluated" | "no_data"
    scored: int = 0
    mean_grounding_score: Optional[float] = None
    note: str


class RecommendationQualityStats(BaseModel):
    """The app's own recommendation health — see
    specs/enhanced-recommendations.md Phase 4 ("prove it with numbers").
    Every section is independently
    sparse-data-safe; see each section's own docstring."""
    ranker: RankerQualityStats
    comparisons: ComparisonQualityStats
    explanations: ExplanationQualityStats


class TasteProfileGenreExamples(BaseModel):
    """One genre/theme, ranked by its weight in the user's
    playtime/rating/status-derived taste profile (genre_prefs/theme_prefs
    — the weight itself never reaches the client, only the resulting
    order), with the 2-3 real played games that actually earned it that
    rank. A bare number here was confirmed to communicate nothing on its
    own — naming the games behind it does."""
    name: str
    example_games: list[str]


class TasteProfilePlayHistory(BaseModel):
    """The real taste signal the ranker actually scores against —
    genre_prefs/theme_prefs from build_user_profile_dict, weighted by
    playtime, rating, status, and achievements. Deliberately NOT the
    same computation as Stats page's Top Genres (a flat, unweighted
    incidence count across the whole owned library)."""
    top_genres: list[TasteProfileGenreExamples]
    top_themes: list[TasteProfileGenreExamples]
    games_considered: int
    note: str


class RatingsSummaryRead(BaseModel):
    """Personal ratings (UserGame.personal_rating) and written reviews
    (UserReview.would_recommend) — the user's own assessment of games
    they've played, entirely separate from a like/dislike verdict on a
    recommendation. Backs Feedback History's "Ratings & Reviews" section."""
    rated_count: int
    avg_rating: Optional[float] = None
    reviews_written: int
    would_recommend_count: int
    would_not_recommend_count: int
    note: str


class RatedReviewedGameEntry(BaseModel):
    """One game the user has personally rated and/or reviewed — either
    field may be null on its own (a rating with no written review, or a
    review with no numeric rating), but never both."""
    game_id: int
    steam_appid: Optional[int] = None
    name: str
    header_image: Optional[str] = None
    igdb_cover_url: Optional[str] = None
    igdb_artwork_url: Optional[str] = None
    igdb_artwork_width: Optional[int] = None
    igdb_artwork_height: Optional[int] = None
    personal_rating: Optional[int] = None
    review_text: Optional[str] = None
    would_recommend: Optional[bool] = None


class TasteProfileQuestionnaireAnswer(BaseModel):
    """One answered questionnaire question, already formatted for
    display. used_in_matching is False only for q1_gameplay_preference
    and q7_graphics_importance — calculate_questionnaire_match_score
    never reads either (no reliable game data to check them against);
    stating that honestly here, rather than implying every answer
    shapes recommendations, is the whole point of this endpoint."""
    question_id: str
    question_text: str
    answer_display: str
    used_in_matching: bool


class TasteProfileQuestionnaire(BaseModel):
    completed: bool
    completed_at: Optional[datetime] = None
    answers: list[TasteProfileQuestionnaireAnswer]
    note: str


class TasteProfileRead(BaseModel):
    """The system's inferred understanding of this user's taste, built
    from aggregate behavior — not explicit feedback, which lives on
    Feedback History's Likes & Dislikes / Ratings & Reviews sections
    instead (see compute_feedback_stats / build_ratings_summary)."""
    play_history: TasteProfilePlayHistory
    questionnaire: TasteProfileQuestionnaire
    taste_description: Optional[str] = None


# ── Patterns (Insights → Patterns tab) ─────────────────────────────
#
# Data-analyst findings computed from the whole library, per user. Every
# finding carries the same three-way `status`:
#   "found"      — a real pattern; `headline` states it in plain English
#   "no_pattern" — enough data, no meaningful signal; `headline` says so
#   "no_data"    — below the minimum sample; `note` says what's needed
# Headlines are generated server-side from the user's own numbers so the
# frontend never invents a claim. See services/patterns.py.

class PatternBucket(BaseModel):
    """One bar of a bucketed comparison (a length band, a recency band)."""
    label: str
    games: int
    hours: float = 0.0
    finished: int = 0
    finished_pct: Optional[float] = None
    avg_rating: Optional[float] = None


class PatternGameRef(BaseModel):
    """A named example — the thing that makes a finding recognizable."""
    game_id: int
    name: str
    hours: float
    personal_rating: Optional[int] = None


class LengthVsFinishing(BaseModel):
    """Finish rate (status == played) across HowLongToBeat length bands,
    with the average personal rating per band where enough games are
    rated. Answers "does length change whether you finish?"."""
    status: str
    headline: str
    note: str
    buckets: list[PatternBucket] = []


class ShelvedPlaying(BaseModel):
    """Games marked Playing, split by when they were last touched. A
    'Playing' list is often where unfinished games quietly go to sit."""
    status: str
    headline: str
    note: str
    total_playing: int = 0
    buckets: list[PatternBucket] = []
    top_shelved: list[PatternGameRef] = []


class GenreUntouched(BaseModel):
    genre: str
    owned: int
    untouched: int
    untouched_pct: float


class NeverPlayed(BaseModel):
    """Owned but never opened, overall and by genre — what gets bought
    but not played."""
    status: str
    headline: str
    note: str
    owned: int = 0
    untouched: int = 0
    untouched_pct: Optional[float] = None
    by_genre: list[GenreUntouched] = []


class RatingHistogramBar(BaseModel):
    score: int
    count: int


class CriticDisagreement(BaseModel):
    """A game where the user's score and IGDB's differ by a wide margin, in
    either direction — the interesting part of "you vs. critics"."""
    game_id: int
    name: str
    personal_rating: int
    igdb_rating: float
    delta: float  # personal_rating*10 - igdb_rating; positive = you liked it more


class VsCritics(BaseModel):
    """How the user's 1-10 ratings track IGDB's 0-100 score, plus the named
    outliers. Lives inside RatingScale — it's the same rated set."""
    status: str
    headline: str
    note: str
    pairs: int = 0
    correlation: Optional[float] = None
    disagreements: list[CriticDisagreement] = []


class RatingScale(BaseModel):
    """How the user actually uses the 1-10 scale — a histogram, the modal
    score and its share, the median — so an "8" can be read in context."""
    status: str
    headline: str
    note: str
    rated: int = 0
    modal_score: Optional[int] = None
    modal_share_pct: Optional[float] = None
    median: Optional[float] = None
    histogram: list[RatingHistogramBar] = []
    vs_critics: VsCritics


class HoursVsLoveGroup(BaseModel):
    key: str  # loved_and_played | quick_loves | long_hours_cooler
    label: str
    count: int
    examples: list[PatternGameRef] = []


class HoursVsLove(BaseModel):
    """Does time sunk equal love? Correlation between hours (log scale) and
    rating, and three named groups split at the user's own medians. Games
    built to be replayed (roguelikes and the like) are listed, not counted,
    in the long-hours-cooler-rating group — hours there aren't "sunk"."""
    status: str
    headline: str
    note: str
    rated_played: int = 0
    correlation: Optional[float] = None
    median_rating: Optional[float] = None
    median_hours: Optional[float] = None
    groups: list[HoursVsLoveGroup] = []
    run_based: list[PatternGameRef] = []


class RealityCheckRow(BaseModel):
    """One questionnaire answer held up against the library. verdict is
    "matches" / "differs" / "not_judged" — the last when there's no
    reliable game-side data (difficulty, multiplayer) or the answer makes
    no claim ("No preference")."""
    question_id: str
    label: str
    stated: str
    observed: str
    verdict: str
    examples: list[PatternGameRef] = []


class ReplayBreakdown(BaseModel):
    """Games played past their HowLongToBeat completionist time, split by
    what that extra time was for. Run-based games are excluded and named."""
    eligible: int
    over_length: int
    completed_100: int
    still_working: int
    finished_short: int
    run_based_excluded: list[str] = []


class RealityCheck(BaseModel):
    """What you said in the questionnaire vs. what the library shows."""
    status: str
    headline: str
    note: str
    rows: list[RealityCheckRow] = []
    replay: Optional[ReplayBreakdown] = None


class DeveloperLoyalty(BaseModel):
    developer: str
    games: int
    hours: float
    finished: int
    avg_rating: Optional[float] = None
    examples: list[str] = []


class EraBucket(BaseModel):
    label: str
    games: int
    hours: float
    hours_pct: float


class LoyaltyAndEra(BaseModel):
    """Studios the user returns to, and which release era holds their hours."""
    status: str
    headline: str
    note: str
    total_hours: float = 0.0
    developers: list[DeveloperLoyalty] = []
    eras: list[EraBucket] = []


class PatternsRead(BaseModel):
    length_vs_finishing: LengthVsFinishing
    shelved_playing: ShelvedPlaying
    never_played: NeverPlayed
    rating_scale: RatingScale
    hours_vs_love: HoursVsLove
    reality_check: RealityCheck
    loyalty_and_era: LoyaltyAndEra


SyncSourceStatus = Literal["not_connected", "syncing", "synced", "needs_attention"]
SyncSourceAction = Literal["retry", "reconnect"]
DetailsState = Literal["idle", "running", "blocked", "done"]


class SyncSourceRead(BaseModel):
    """One store's sync state on the Library page."""
    platform: str
    label: str
    linked: bool
    status: SyncSourceStatus
    game_count: int = 0
    last_sync_at: Optional[str] = None
    error_code: Optional[str] = None
    # Raw text for logs and support; the UI maps error_code to its own copy.
    error_detail: Optional[str] = None
    action: Optional[SyncSourceAction] = None


class SyncDetailsRead(BaseModel):
    """Library-scoped progress of the background details loading."""
    total_games: int
    details_done: int
    hltb_done: int
    state: DetailsState
    blocked_reason: Optional[str] = None
    last_progress_at: Optional[str] = None



class GlossaryEntryIn(BaseModel):
    phrase: str = Field(max_length=80)
    kind: Literal["genre", "status", "platform", "game"]
    target: Optional[str] = Field(default=None, max_length=60)
    game_id: Optional[int] = None


class GlossaryEntryRead(BaseModel):
    id: int
    phrase: str
    kind: str
    target_label: Optional[str] = None
    state: str


class GlossaryOptions(BaseModel):
    genres: List[str]
    statuses: List[str]
    platforms: List[str]


class ChatLearningIn(BaseModel):
    # StrictBool: "maybe", 1 or null must not silently turn the switch on or off.
    enabled: StrictBool


class ChatLearningRead(BaseModel):
    """The switch and counts only; never any saved text."""
    enabled: bool
    turns: int
    feedback: int
    glossary: int
    retention_months: int


class GlossaryRead(BaseModel):
    enabled: bool
    entries: List[GlossaryEntryRead]
    options: GlossaryOptions


# ── Year wrap-up (specs/year-wrap-up.md) ──────────────────────────────

class WrapUpCard(BaseModel):
    """One wrap-up card. `data` has a different shape per card id; the shapes
    are documented by the builders in services/wrap_up.py."""
    id: str
    # available | partial | no_data | needs_data
    status: Literal["available", "partial", "no_data", "needs_data"]
    note: str
    data: dict = Field(default_factory=dict)
    # games or days behind the card, from the builder; absent when a card measures nothing
    coverage: Optional[dict] = None
    # What the numbers stand on (specs/year-wrap-up-truthful-data.md, Phase 2).
    basis: Literal["measured", "dated_evidence", "lifetime", "none"] = "none"
    # {"need": N, "have": M} for a card with a sample floor, else null
    floor: Optional[dict] = None
    # One plain line saying how the card is counted
    how_counted: str = ""


class WrapUpRead(BaseModel):
    year: int
    platforms: List[str]
    has_activity: bool
    cards: List[WrapUpCard]


# ── NotebookLM export (specs/notebook-export.md) ──────────────────────

class NotebookExportFileMeta(BaseModel):
    filename: str
    size_bytes: int


class NotebookExportSummary(BaseModel):
    generated_at: str
    total_bytes: int
    part_count: int
    files: List[NotebookExportFileMeta]
    game_count: int
    wishlist_count: int
    review_count: int
    note_count: int
    recommendation_count: int
    feedback_count: int
    chat_session_count: int
    chat_message_count: int


class NotebookExportStatusRead(BaseModel):
    status: Literal["idle", "running", "done", "error"]
    progress: int = 0
    step: str = ""
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    error: Optional[str] = None
    summary: Optional[NotebookExportSummary] = None


class NotebookExportFileContent(BaseModel):
    filename: str
    content: str
    size_bytes: int


class NotebookExportPayloadRead(BaseModel):
    generated_at: str
    total_bytes: int
    part_count: int
    files: List[NotebookExportFileContent]


# ── Trophies & Achievements Hub (specs/achievements-hub.md Phase 2) ─────

class PlayStationAchievementSummary(BaseModel):
    trophy_level: Optional[int] = None
    platinum: int = 0
    gold: int = 0
    silver: int = 0
    bronze: int = 0
    total_trophies: int = 0
    dlc_sets_done: int = 0
    game_count: int = 0


class XboxAchievementSummary(BaseModel):
    total_gamerscore: int = 0
    milestone_target: int = 1000
    total_achievements: int = 0
    mythic_count: int = 0
    game_count: int = 0


class SteamAchievementSummary(BaseModel):
    base_100_count: int = 0
    dlc_sets_done: int = 0
    sets_total: int = 0
    rare_count: int = 0
    total_achievements: int = 0
    game_count: int = 0


class AchievementSummaries(BaseModel):
    playstation: PlayStationAchievementSummary
    xbox: XboxAchievementSummary
    steam: SteamAchievementSummary


class AchievementHighlight(BaseModel):
    achievement_id: int
    game_id: int
    game_name: str
    platform: Literal["playstation", "xbox", "steam"]
    name: str
    description: Optional[str] = None
    rarity_pct: Optional[float] = None
    points: Optional[int] = None
    trophy_type: Optional[str] = None
    unlocked_at: Optional[datetime] = None
    icon_url: Optional[str] = None
    header_image: Optional[str] = None
    igdb_cover_url: Optional[str] = None


class AchievementHighlights(BaseModel):
    latest: Optional[AchievementHighlight] = None
    rarest: Optional[AchievementHighlight] = None


class AchievementGameCard(BaseModel):
    game_id: int
    user_game_id: int
    name: str
    steam_appid: Optional[int] = None
    header_image: Optional[str] = None
    igdb_cover_url: Optional[str] = None
    igdb_artwork_url: Optional[str] = None
    igdb_artwork_width: Optional[int] = None
    igdb_artwork_height: Optional[int] = None
    platform: Literal["playstation", "xbox", "steam"]
    console_platform: Optional[str] = None
    achievements_unlocked: int = 0
    achievements_total: int = 0
    completion_pct: float = 0.0
    base_unlocked: int = 0
    base_total: int = 0
    dlc_unlocked: int = 0
    dlc_total: int = 0
    dlc_sets_count: int = 0
    points_earned: Optional[int] = None
    points_total: Optional[int] = None
    mythic_unlocked: bool = False
    platinum: int = 0
    gold: int = 0
    silver: int = 0
    bronze: int = 0
    rare_count: int = 0
    base_100: bool = False
    dlc_sets_done: int = 0
    latest_unlocked_at: Optional[datetime] = None


class ActiveTrophyHunt(BaseModel):
    game_id: int
    user_game_id: int
    name: str
    steam_appid: Optional[int] = None
    header_image: Optional[str] = None
    igdb_cover_url: Optional[str] = None
    platform: Literal["playstation", "xbox", "steam"]
    console_platform: Optional[str] = None
    trophy_hunt_goal: TrophyHuntGoal = "full"
    achievements_unlocked: int = 0
    achievements_total: int = 0
    remaining_count: int = 0
    completion_pct: float = 0.0
    base_unlocked: int = 0
    base_total: int = 0
    dlc_unlocked: int = 0
    dlc_total: int = 0


class AchievementsHubResponse(BaseModel):
    active_platform: Optional[Literal["playstation", "xbox", "steam"]] = None
    summaries: AchievementSummaries
    highlights: AchievementHighlights
    active_hunts: List[ActiveTrophyHunt] = []
    games: List[AchievementGameCard]
    total_games: int
    page: int
    page_size: int


# ── Per-game Achievement Detail (specs/achievements-hub.md Phase 3) ─────

class AchievementRowDetail(BaseModel):
    id: int
    external_key: str
    name: str
    description: Optional[str] = None
    unlocked: bool = False
    unlocked_at: Optional[datetime] = None
    trophy_type: Optional[str] = None
    trophy_group_id: Optional[str] = None
    rarity_pct: Optional[float] = None
    points: Optional[int] = None
    is_rare: Optional[bool] = None
    is_base_game: Optional[bool] = None
    set_id: Optional[str] = None
    set_name: Optional[str] = None
    icon_url: Optional[str] = None


class AchievementSetGroup(BaseModel):
    set_id: str
    set_name: str
    is_base_game: bool = True
    unlocked: int = 0
    total: int = 0
    completion_pct: float = 0.0
    achievements: List[AchievementRowDetail]


class GameAchievementPlatformDetail(BaseModel):
    source_id: int
    platform: Literal["playstation", "xbox", "steam"]
    console_platform: Optional[str] = None
    achievements_unlocked: int = 0
    achievements_total: int = 0
    completion_pct: float = 0.0
    points_earned: Optional[int] = None
    points_total: Optional[int] = None
    mythic_unlocked: bool = False
    mythic_manual: Optional[bool] = None
    mythic_unlocked_at: Optional[datetime] = None
    platinum: int = 0
    gold: int = 0
    silver: int = 0
    bronze: int = 0
    rare_count: int = 0
    base_unlocked: int = 0
    base_total: int = 0
    dlc_unlocked: int = 0
    dlc_total: int = 0
    dlc_sets_count: int = 0
    dlc_sets_done: int = 0
    base_100: bool = False
    latest_achievement: Optional[AchievementRowDetail] = None
    rarest_achievement: Optional[AchievementRowDetail] = None
    has_set_grouping: bool = False
    sets: List[AchievementSetGroup] = []
    achievements: List[AchievementRowDetail] = []


class GameAchievementsDetailResponse(BaseModel):
    game_id: int
    has_achievement_system: bool
    is_switch_only: bool = False
    platforms: List[GameAchievementPlatformDetail] = []


class XboxMythicUpdate(BaseModel):
    mythic_unlocked: Optional[StrictBool] = None


class XboxMythicResponse(BaseModel):
    game_id: int
    mythic_unlocked: bool
    mythic_manual: Optional[bool] = None
    mythic_unlocked_at: Optional[datetime] = None
