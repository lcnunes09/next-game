from sqlalchemy import (
    Column, Integer, String, Float, Text, DateTime, Date, Boolean,
    ForeignKey, UniqueConstraint, Index, ARRAY, LargeBinary, JSON, text
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, relationship
from datetime import datetime, timezone

from services.token_crypto import EncryptedText


def json_column():
    """
    Plain JSON on every dialect except Postgres, where it becomes JSONB:
    plain Postgres `json` has no equality operator, so any query doing
    `SELECT DISTINCT` over a row that includes a plain-JSON column fails
    outright (psycopg2.errors.UndefinedFunction) — this silently breaks
    three separate hourly Celery tasks' tiered-priority queries
    (games_needing_embeddings, games_needing_steam_features,
    games_needing_reviews). Never caught by the test suite, which runs
    entirely against SQLite, whose JSON compiler is unaffected either
    way but can't render `postgresql.JSONB` directly (hence needing the
    portable with_variant form here, not a bare JSONB import).
    """
    return JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    # No platform identifiers here: a user's id on any service lives on
    # PlatformAccount. See services/sync_state.py.
    display_name = Column(String(100))
    avatar_url = Column(String(500))
    profile_url = Column(String(500))
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    # Whether the AI chat keeps its turns on this machine (see ChatTurn). On by
    # default; `next-game data chat off` turns it off.
    chat_learning = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    # IANA zone the wrap-up cuts play days in; stored times are UTC (services/time_zone.py).
    time_zone = Column(String(64), nullable=False, default="UTC", server_default=text("'UTC'"))
    # Days to keep merge_history snapshots (0 = never prune).
    merge_history_retention_days = Column(Integer, nullable=False, default=90, server_default="90")
    # Sync state lives on PlatformAccount — see services/sync_state.py. It is
    # per-account by necessity: one platform failing must not mark another stale.

    user_games = relationship("UserGame", back_populates="user", cascade="all, delete-orphan")
    recommendations = relationship("Recommendation", back_populates="user", cascade="all, delete-orphan")
    chat_sessions = relationship("ChatSession", back_populates="user", cascade="all, delete-orphan")
    wishlist = relationship("UserWishlist", back_populates="user", cascade="all, delete-orphan")
    profile = relationship("UserProfile", back_populates="user", uselist=False, cascade="all, delete-orphan")
    platform_accounts = relationship("PlatformAccount", back_populates="user", cascade="all, delete-orphan")


class Game(Base):
    __tablename__ = "games"

    # Declared here rather than only in the migration so the test database
    # enforces them too: a merge that let two rows hold one steam_appid for the
    # duration of a flush passed every test and then failed in production.
    __table_args__ = (
        Index(
            "ix_games_steam_appid", "steam_appid", unique=True,
            postgresql_where=text("steam_appid IS NOT NULL"),
            sqlite_where=text("steam_appid IS NOT NULL"),
        ),
        Index(
            "ix_games_igdb_id", "igdb_id", unique=True,
            postgresql_where=text("igdb_id IS NOT NULL"),
            sqlite_where=text("igdb_id IS NOT NULL"),
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    steam_appid = Column(Integer, nullable=True)  # nullable for catalog-only (IGDB) games
    igdb_id = Column(Integer, nullable=True)  # nullable for Steam games not yet matched
    name = Column(String(200), nullable=False)
    header_image = Column(String(500))
    capsule_image = Column(String(500))
    description = Column(Text)
    # IGDB's portrait box art (t_cover_big, ~2:3) — the fallback for
    # GameCard's portrait grid (Library/Catalog, every real caller renders
    # it with usePortraitCover=true) when a game has no steam_appid to
    # derive steamLibraryCoverUrl from. Deliberately its own field, never
    # header_image: this data briefly living in header_image (a landscape-
    # shaped field) once made every landscape consumer force-crop it —
    # see igdb_artwork_url's own comment below for that history.
    # Populated by
    # services.igdb_match.cover_image_url.
    igdb_cover_url = Column(String(500), nullable=True)
    # IGDB's widescreen artwork (~16:9) — Steam's own header_image is already
    # a real banner, but Xbox/PlayStation titles often have no landscape
    # header_image of their own (a platform tile, not a banner). This is the
    # one genuinely universal wide image across all three platforms, once a
    # game is IGDB-matched. header_image is never populated from IGDB's
    # cover (portrait box art, igdb_cover_url above) — see
    # services/igdb_match.py — so this field is the only IGDB-sourced hero
    # image candidate; the modal hero prefers it when present and falls
    # back to header_image/placeholder otherwise.
    igdb_artwork_url = Column(String(500), nullable=True)
    # The chosen candidate's real pixel dimensions, from IGDB's own
    # artworks.width/height — persisted instead of discarded after
    # selection (see services.igdb_match.select_artwork_candidates) so a
    # low-resolution pick can be identified without re-fetching the image,
    # and so the frontend can avoid force-cropping a shape it was never
    # meant for.
    igdb_artwork_width = Column(Integer, nullable=True)
    igdb_artwork_height = Column(Integer, nullable=True)
    # Runner-up landscape candidates that cleared the resolution floor but
    # weren't the top pick — [{"url", "width", "height"}, ...], newest-
    # ingest order. Lets the hourly validator (services/image_validation.py)
    # promote a real next option when the current pick turns out corrupted
    # or badly composed, instead of nulling out to header_image/placeholder
    # (a strictly worse fallback than trying another real candidate).
    igdb_artwork_candidates = Column(json_column(), nullable=True)
    # When igdb_artwork_url was last pixel-checked for being a corrupted/
    # blank asset (services/image_validation.py) — null until the first
    # check. IGDB's own artworks field can contain a genuine, valid-JPEG,
    # 200-OK image that is nonetheless entirely solid black — no existing
    # signal (HTTP status, content-type, width/height) catches this, only
    # the actual pixels do.
    # Lets validate_artwork_task converge over the catalog once instead of
    # re-checking an already-validated URL on every run.
    igdb_artwork_validated_at = Column(DateTime, nullable=True)

    # IGDB enrichment
    genres = Column(ARRAY(String), default=[])
    themes = Column(ARRAY(String), default=[])
    game_modes = Column(ARRAY(String), default=[])
    player_perspectives = Column(ARRAY(String), default=[])
    developer = Column(String(200))
    publisher = Column(String(200))
    release_year = Column(Integer)
    igdb_rating = Column(Float)
    igdb_rating_count = Column(Integer)
    igdb_aggregated_rating = Column(Float)
    category = Column(Integer, nullable=True)  # 0=main_game, 1=dlc_addon, 2=expansion, etc.
    # IGDB's own release-status enum: 0=released, 2=alpha, 3=beta,
    # 4=early_access, 5=offline, 6=cancelled, 7=rumored, 8=delisted. Not
    # backfilled onto existing rows — NULL means "never checked," treated
    # permissively (same reasoning as first_release_date's own migration).
    # Relying on first_release_date alone can let a wrong/early IGDB date
    # mislabel an unreleased game as "Released N days ago" in New
    # Releases — this is the real cross-check that catches it.
    igdb_status = Column(Integer, nullable=True)
    # IGDB's first_release_date, in full — release_year above is a derived
    # display scalar truncated from this at ingest time. Populated only by
    # ingest paths written after this column existed (the new-releases lane);
    # not backfilled onto the existing catalog, since a game old enough to
    # have been ingested via the rating-gated path is by construction no
    # longer "new" and doesn't need date precision.
    first_release_date = Column(DateTime, nullable=True)
    age_ratings = Column(ARRAY(Integer), nullable=True)  # ESRB/PEGI rating IDs
    # IGDB id of the base game this is an edition/version of (e.g. NieR:Automata's
    # "Become as Gods Edition" -> NieR:Automata's own igdb_id). Null for the base
    # game itself and for anything IGDB doesn't track a version relationship for.
    # Precise, not fuzzy — unlike title matching, distinguishes an edition from a
    # sequel ("God of War" is never a version_parent of "God of War Ragnarök").
    # Used to keep an owned game's other editions out of discover.
    igdb_version_parent = Column(Integer, nullable=True)
    # IGDB ids of this game's own DLC/expansion entries (IGDB's `dlcs` +
    # `expansions` fields) — a different question from igdb_version_parent
    # above (alternate editions of the same release, not add-on content).
    # Whether the user owns any of them is a separate, unanswered question
    # — this only answers "does DLC exist for this game at all", used to
    # soften a completion-based nudge into an honest hedge, never a claim.
    igdb_dlc_ids = Column(ARRAY(Integer), nullable=True)
    # IGDB's `platforms.name` for this release — "where can I get this" /
    # "is this a platform exclusive". A different question from
    # UserGame.platforms (which platform THIS USER already owns it on) —
    # this is catalog-wide availability, not ownership. Nullable, no
    # backfill by the column's own migration; see
    # services/igdb_catalog.backfill_platforms for the one-time catch-up.
    igdb_platforms = Column(ARRAY(String), nullable=True)

    # HowLongToBeat
    hltb_main = Column(Float)
    hltb_extra = Column(Float)
    hltb_completionist = Column(Float)
    # A co-op/multiplayer game's time, separate from the single-player
    # fields above — a co-op/multiplayer game (an MMO, say) can have
    # main_story/main_extra/completionist all 0 on HLTB, but real hours
    # under "Co-Op" (howlongtobeatpy's coop_time/mp_time), which nothing
    # here read before this column existed (see 0041_game_hltb_coop.py).
    hltb_coop = Column(Float)
    # True when HLTB has a confident title match but no completion times
    # have been submitted for it yet — distinct from "no match at all"
    # (see 0040_game_hltb_listed_no_data.py). Null until the first check
    # that actually reaches a confident-match decision either way.
    hltb_listed_no_data = Column(Boolean, nullable=True)

    # How this game was matched to its IGDB record. Steam games match by app id
    # and are exact; anything else matches by name, where a wrong match is
    # silent — see services/igdb_match.py.
    igdb_match_confidence = Column(Float, nullable=True)
    igdb_match_method = Column(String(20), nullable=True)  # steam_appid|name_exact|name_fuzzy|manual|conflict|ignored|none

    # Enrichment timestamps
    igdb_enriched_at = Column(DateTime, nullable=True)
    hltb_enriched_at = Column(DateTime, nullable=True)
    # Whether IGDB's external_games mapping has been checked for a Steam
    # appid, separate from igdb_enriched_at — a game IGDB has no Steam
    # listing for stays permanently unmatched, and without its own "already
    # tried" marker this lookup was the one enrichment step with no
    # such marker: it re-ran on every single call to the on-demand
    # enrichment endpoint, unlike every other step here, which is exactly
    # what caused a confirmed-in-production loop of 2,000+ real IGDB
    # requests for one game.
    steam_appid_checked_at = Column(DateTime, nullable=True)
    # Set once a Steam review fetch returns fewer than
    # REVIEWS_PER_GAME_TARGET reviews — Steam genuinely has fewer than the
    # target for this game, not "hasn't been enriched enough yet". Same
    # class of gap as steam_appid_checked_at above: a batch of small/niche
    # owned titles (a handful of real reviews on Steam, nowhere near 25)
    # can keep being re-selected by every single enrichment run forever,
    # since a count that can never reach the target never
    # satisfies "has enough reviews" — starving every other game in the
    # library that hadn't been reached at all yet.
    reviews_exhausted_at = Column(DateTime, nullable=True)

    # Failed IGDB / HowLongToBeat lookups (a raised error, not a "no match"):
    # how many in a row, when the next try is allowed, and the exception CLASS
    # of the last one (never its message). The fifth failure stamps the lookup
    # as attempted so nothing retries it again by itself. See
    # services/enrichment_state.py and specs/enrichment-retry.md.
    igdb_attempts = Column(Integer, nullable=False, default=0, server_default="0")
    hltb_attempts = Column(Integer, nullable=False, default=0, server_default="0")
    igdb_next_attempt_at = Column(DateTime, nullable=True)
    hltb_next_attempt_at = Column(DateTime, nullable=True)
    igdb_last_error = Column(String(100), nullable=True)
    hltb_last_error = Column(String(100), nullable=True)

    # Enhanced features for recommendation system (Phase 0A)
    steam_tags = Column(ARRAY(String), nullable=True)
    popularity_score = Column(Float, nullable=True)
    review_sentiment_score = Column(Float, nullable=True)
    
    # Semantic embeddings for similarity matching
    metadata_embedding = Column(LargeBinary, nullable=True)  # 384-dim float32 vector
    metadata_embedding_version = Column(String(20), nullable=True)  # e.g., "v1_minilm"
    metadata_embedded_at = Column(DateTime, nullable=True)

    user_games = relationship("UserGame", back_populates="game")
    recommendations = relationship("Recommendation", back_populates="game", foreign_keys="Recommendation.game_id")
    wishlist = relationship("UserWishlist", back_populates="game")
    platform_refs = relationship("GamePlatformRef", back_populates="game", cascade="all, delete-orphan")
    subscription_entries = relationship("SubscriptionCatalogEntry", back_populates="game", cascade="all, delete-orphan")


class UserGame(Base):
    __tablename__ = "user_games"
    __table_args__ = (
        UniqueConstraint("user_id", "game_id", name="uq_user_game"),
        Index("ix_user_games_user_id", "user_id"),
        Index("ix_user_games_game_id", "game_id"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    game_id = Column(Integer, ForeignKey("games.id"), nullable=False)

    playtime_minutes = Column(Integer, default=0)
    playtime_2weeks = Column(Integer, default=0)
    achievement_count = Column(Integer, default=0)
    achievement_unlocked = Column(Integer, default=0)
    # Despite the name, NOT a rarity weighting — no rarity data (e.g. Steam's
    # GetGlobalAchievementPercentagesForApp) is fetched anywhere in this
    # codebase. library_rollup.recompute() computes this as
    # Σ(completion_pct_i * total_i) / Σ(total_i) across a game's sources,
    # and since completion_pct is itself plain unlocked/total*100 per
    # source, this reduces to the plain aggregate completion percentage —
    # see services/completion.py, which deliberately grounds continue-
    # playing nudges by using achievement_unlocked/achievement_count
    # directly instead of this field, for a second reason: it's summed
    # across sources, so a game owned on two platforms double-counts here.
    achievement_score = Column(Float, default=0.0)

    # backlog | playing | played (auto-assigned by sync)
    # paused | abandoned (manually set by user — sync will not override)
    status = Column(String(20), default="backlog")
    status_locked = Column(Boolean, default=False)  # True when user manually set status
    # When status was last explicitly set — lets a merge of two locked rows
    # for the same game pick whichever side is actually more recent, instead
    # of always keeping the survivor's. Null for rows never manually set.
    status_updated_at = Column(DateTime, nullable=True)
    hidden = Column(Boolean, default=False)          # excluded from library view
    is_favorite = Column(Boolean, default=False)
    trophy_hunting = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    trophy_hunt_goal = Column(String(16), nullable=True)  # "base" | "full" | None
    personal_rating = Column(Integer, nullable=True)  # 1-10
    notes = Column(Text, nullable=True)
    last_played = Column(DateTime, nullable=True)
    # The real date this game first reached 100% achievement/trophy
    # completion, derived from the platform's own per-achievement unlock
    # timestamps — never a fabricated "today" date. Set once by
    # services/completion_capture.py and never overwritten afterward, so it
    # always reflects the true first completion, not the most recent sync.
    # Null both for a game that hasn't reached 100% and for one that has but
    # whose real date couldn't be derived (e.g. a PSN fetch blocked by rate
    # limits) — the two are distinguished by achievement_score, not by this
    # field alone.
    completed_at = Column(DateTime, nullable=True)

    user = relationship("User", back_populates="user_games")
    game = relationship("Game", back_populates="user_games")
    sources = relationship("UserGameSource", back_populates="user_game", cascade="all, delete-orphan")

    @property
    def platforms(self) -> list[str]:
        """
        Where this entry came from, for display and filtering.

        Sorted so the order is stable between requests — an unstable list makes
        a card's badges reshuffle on every poll.
        """
        return sorted({source.platform for source in self.sources})


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    id = Column(String(64), primary_key=True)          # client-generated UUID
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    title = Column(String(200), default="New chat")
    messages = Column(Text, default="[]")              # JSON array of {role, content}
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    user = relationship("User", back_populates="chat_sessions")


class ChatTurn(Base):
    """One question and answer of the AI chat, kept on this machine so quality
    can be measured and the golden set can grow (specs/chat-visible-grounding.md,
    L1). Written only while the user's `chat_learning` switch is on, removed
    with its thread, and pruned after the retention period."""
    __tablename__ = "chat_turns"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    thread_id = Column(String(64), nullable=True, index=True)   # ChatSession.id, when the page sent one
    question = Column(Text, nullable=False)
    answer = Column(Text, nullable=False)
    source = Column(String(20), nullable=False, default="model")
    dropped_sentences = Column(Integer, nullable=False, default=0)
    selectors = Column(String(300), nullable=False, default="")  # which fact selectors fired, comma separated
    model_ms = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), index=True)

    feedback = relationship("ChatFeedback", back_populates="turn", cascade="all, delete-orphan")


class ChatFeedback(Base):
    """A thumbs up or down, and an optional "this is wrong" note, on one turn."""
    __tablename__ = "chat_feedback"

    id = Column(Integer, primary_key=True, index=True)
    turn_id = Column(Integer, ForeignKey("chat_turns.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    rating = Column(Integer, nullable=True)                     # 1 or -1
    correction = Column(Text, nullable=True)
    correction_game_id = Column(Integer, ForeignKey("games.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))

    turn = relationship("ChatTurn", back_populates="feedback")


class ChatGlossaryEntry(Base):
    """A phrase the player uses, mapped to one fixed thing the chat already
    understands (specs/chat-visible-grounding.md, L2). The target is a library
    genre or tag, a status, a platform, or one game; never free text, and the
    phrase is only compared with the question, never put in a prompt."""
    __tablename__ = "chat_glossary"
    __table_args__ = (UniqueConstraint("user_id", "phrase", name="uq_chat_glossary_user_phrase"),)

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    phrase = Column(String(40), nullable=False)
    kind = Column(String(10), nullable=False)              # genre | status | platform | game
    target = Column(String(60), nullable=True)             # genre term, status or platform key
    game_id = Column(Integer, ForeignKey("games.id", ondelete="CASCADE"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class GameReview(Base):
    """
    Stores Steam community reviews used to build the LLM training dataset.
    Source can be 'library' (user's own games) or 'expanded' (popular games).
    """
    __tablename__ = "game_reviews"
    __table_args__ = (
        Index("ix_game_reviews_steam_appid", "steam_appid"),
        Index("ix_game_reviews_source", "source"),
    )

    id = Column(Integer, primary_key=True, index=True)
    steam_appid = Column(Integer, nullable=False)
    game_name = Column(String(200), nullable=False)
    review_id = Column(String(50), unique=True, nullable=False)
    review_text = Column(Text, nullable=False)
    voted_up = Column(Boolean, default=True)      # positive or negative review
    votes_helpful = Column(Integer, default=0)
    author_playtime_hours = Column(Float, default=0.0)
    language = Column(String(20), default="english")
    source = Column(String(20), default="library") # "library" | "expanded"
    fetched_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    # Training pair fields (generated from review text + game metadata)
    training_input = Column(Text, nullable=True)   # prompt fed to the model
    training_output = Column(Text, nullable=True)  # ideal model response

    # Semantic embedding (serialised float32 numpy array, 384-dim all-MiniLM-L6-v2)
    embedding = Column(LargeBinary, nullable=True)


class Recommendation(Base):
    __tablename__ = "recommendations"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    game_id = Column(Integer, ForeignKey("games.id"), nullable=True)
    # Nullable: a recommended game can come from Xbox or PSN, which have no
    # Steam appid at all — this column used to be every game's only identity
    # before game_id existed, and stayed NOT NULL after multi-platform games
    # joined the recommendable pool.
    steam_appid = Column(Integer, nullable=True, index=True)
    name = Column(String(200))
    header_image = Column(String(500))

    score = Column(Float, default=0.0)
    als_score = Column(Float, default=0.0)
    content_score = Column(Float, default=0.0)
    learned_score = Column(Float, nullable=True)
    # Computed but previously discarded — novelty fed into `score` but
    # never reached the persisted row, so the display layer had no way to
    # show it. quality_prior_score replaced the saturated learned
    # ranker's share of the blend (see hybrid.py's
    # RankingWeights). Nullable: existing rows predate both.
    novelty_score = Column(Float, nullable=True)
    quality_prior_score = Column(Float, nullable=True)
    using_learned_ranker = Column(Boolean, default=False)
    diversity_badge = Column(String(50), nullable=True)
    diversity_score = Column(Float, nullable=True)  # Semantic similarity score (0-1)
    explanation_text = Column(Text, nullable=True)
    # See specs/enhanced-recommendations.md Phase 4: fraction of
    # explanation_text's own sentences that survived both grounding
    # checks (llm.ollama_client.generate_grounded_explanation —
    # cross-attribution + unverified numeric claims) unmodified.
    # Nullable: existing rows predate this, and only set when
    # an explanation is actually (re)generated, not backfilled.
    explanation_grounding_score = Column(Float, nullable=True)
    generated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    # Shared by every row from one save_recommendations() call — lets
    # GET /recommendations log a RecommendationDelivered batch once per
    # actual regeneration instead of once per page load. Minting a fresh
    # batch_id on every GET would give every game the exact same
    # delivery_count across repeated refreshes of an unchanged list, so
    # _repeat_delivery_penalties' uniform subtraction would change no
    # relative ordering at all — the rotation mechanism would be inert
    # precisely when it mattered. Nullable: existing rows predate this.
    generation_batch_id = Column(String(36), nullable=True)
    # See specs/enhanced-recommendations.md Phase 4: how good the "most
    # similar to X" comparison this rec would cite actually is — strong /
    # weak / ungrounded, graded on raw theme
    # Jaccard overlap (see hybrid.classify_comparison_strength's own
    # docstring for why raw Jaccard, not the blended TF-IDF+semantic score
    # most_similar_seed_games_blended returns). Nullable: existing rows
    # predate this, and a row with no seed games at all has nothing to
    # compare against.
    comparison_strength = Column(String(12), nullable=True)
    top_similar_game_id = Column(Integer, ForeignKey("games.id"), nullable=True)

    user = relationship("User", back_populates="recommendations")
    game = relationship("Game", back_populates="recommendations", foreign_keys=[game_id])
    top_similar_game = relationship("Game", foreign_keys=[top_similar_game_id])

    __table_args__ = (
        Index("ix_recommendations_user_id", "user_id"),
    )


class UserWishlist(Base):
    """Discover games the user has pinned/added to wishlist (persisted)."""
    __tablename__ = "user_wishlist"
    __table_args__ = (
        UniqueConstraint("user_id", "game_id", name="uq_user_wishlist"),
        Index("ix_user_wishlist_user_id", "user_id"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    game_id = Column(Integer, ForeignKey("games.id"), nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    # Which platform the user intends to play this on once they get it —
    # null means not decided yet. Same string-column-validated-in-Python
    # convention as UserGameSource.platform (see platforms.is_valid_source).
    intended_platform = Column(String(20), nullable=True)

    user = relationship("User", back_populates="wishlist")
    game = relationship("Game", back_populates="wishlist")


class RecommendationDelivered(Base):
    """
    Backend returned item in ranked list (API response).
    Semantic: recommendation was computed and sent to frontend.
    """
    __tablename__ = "recommendation_delivered"
    __table_args__ = (
        Index("ix_rec_delivered_user_id", "user_id"),
        Index("ix_rec_delivered_batch_id", "recommendation_batch_id"),
        Index("ix_rec_delivered_user_context", "user_id", "context"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    game_id = Column(Integer, ForeignKey("games.id"), nullable=False)
    rank_position = Column(Integer, nullable=False)
    recommendation_batch_id = Column(String(64), nullable=False, index=True)
    # Strength score (0-100) the user was shown, saved once at delivery so
    # calibration compares outcomes with what was actually displayed. Null for
    # rows delivered before this column existed.
    strength_score = Column(Float, nullable=True)
    model_version = Column(String(32), nullable=False)
    ranking_config_version = Column(String(32), nullable=False)
    # Which lane delivered this row ("continue_playing", ...). NULL for the
    # legacy shared stream (library/discover/new-releases), which
    # _repeat_delivery_penalties' 5-batch rotation window reads by default
    # — so a lane that writes its own context rotates against its own
    # history only, and never crowds the other lanes out of their window.
    context = Column(String(32), nullable=True)
    # The chat thread that made this row (ChatSession.id), for context "chat"
    # only. NULL for every other lane and for chat rows made before the link
    # existed, which stay as unlinked rows (specs/grounded-chat-picks.md).
    chat_thread_id = Column(String(64), nullable=True, index=True)
    delivered_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    user = relationship("User")
    game = relationship("Game")


class RecommendationViewed(Base):
    """
    Frontend confirmed viewport visibility threshold met (≥500ms).
    Semantic: user actually saw this recommendation card.
    Logged once per delivered item to prevent scroll jitter duplicates.
    """
    __tablename__ = "recommendation_viewed"
    __table_args__ = (
        UniqueConstraint("delivered_id", name="uq_rec_viewed_delivered"),
        Index("ix_rec_viewed_delivered_id", "delivered_id"),
    )

    id = Column(Integer, primary_key=True, index=True)
    delivered_id = Column(Integer, ForeignKey("recommendation_delivered.id"), nullable=False)
    viewed_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    delivered = relationship("RecommendationDelivered")


class RecommendationInteracted(Base):
    """
    User took action on a recommendation.
    Interaction types: click (opened details), dismiss (not interested), save (wishlist).
    """
    __tablename__ = "recommendation_interacted"
    __table_args__ = (
        Index("ix_rec_interacted_delivered_id", "delivered_id"),
        Index("ix_rec_interacted_type", "interaction_type"),
    )

    id = Column(Integer, primary_key=True, index=True)
    delivered_id = Column(Integer, ForeignKey("recommendation_delivered.id"), nullable=False)
    interaction_type = Column(String(20), nullable=False)
    interacted_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    delivered = relationship("RecommendationDelivered")


class RecommendationOutcome(Base):
    """
    What the user did with a delivered recommendation (see
    specs/enhanced-recommendations.md Phase 5). One row per delivered item.
    A null flag means that question's time window is still open.
    """
    __tablename__ = "recommendation_outcomes"
    __table_args__ = (
        UniqueConstraint("delivered_id", name="uq_rec_outcome_delivered"),
        Index("ix_rec_outcome_user_id", "user_id"),
    )

    id = Column(Integer, primary_key=True, index=True)
    delivered_id = Column(Integer, ForeignKey("recommendation_delivered.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    game_id = Column(Integer, ForeignKey("games.id"), nullable=False)
    played_within_7d = Column(Boolean, nullable=True)
    finished_within_30d = Column(Boolean, nullable=True)
    measured_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    delivered = relationship("RecommendationDelivered")


class PlaytimeSnapshot(Base):
    """
    One platform's lifetime playtime for one game, as of one week
    (specs/playtime-snapshots.md). Platforms only report lifetime totals, so a
    history can only be built by recording them as time passes; two snapshots
    give the minutes played between them.

    playtime_minutes is null when the platform reports none (and always for
    Switch): null is "not known", never zero. week_start is the Monday of the
    week in UTC, which makes "this week's row" a plain key and a rerun an
    update. Holds ids, minutes and dates only.
    """
    __tablename__ = "playtime_snapshots"
    __table_args__ = (
        UniqueConstraint("user_id", "game_id", "platform", "week_start", name="uq_playtime_snapshot_week"),
        Index("ix_playtime_snapshots_user_week", "user_id", "week_start"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    game_id = Column(Integer, ForeignKey("games.id", ondelete="CASCADE"), nullable=False)
    platform = Column(String(20), nullable=False)
    week_start = Column(Date, nullable=False)
    playtime_minutes = Column(Integer, nullable=True)
    playtime_2weeks = Column(Integer, nullable=True)
    last_played = Column(DateTime, nullable=True)
    synced_at = Column(DateTime, nullable=True)
    recorded_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class PlayChange(Base):
    """
    One growth in a game's lifetime minutes seen after a platform sync
    (specs/year-wrap-up-truthful-data.md, play-change log).

    minutes_gained is the growth since that game's previous check, and
    window_start is when that check happened, so the play lies between
    window_start and recorded_at. days_since_check is that window in whole days,
    rounded up; a short window places the play on its observed day, a long one
    only between two dates. observed_on is a UTC date; recorded_at is kept so
    days can be recomputed in another time zone. Holds ids, minutes and dates
    only, and is never back-filled.
    """
    __tablename__ = "play_changes"
    __table_args__ = (Index("ix_play_changes_user_observed", "user_id", "observed_on"),)

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    game_id = Column(Integer, ForeignKey("games.id", ondelete="CASCADE"), nullable=False)
    platform = Column(String(20), nullable=False)
    observed_on = Column(Date, nullable=False)
    minutes_gained = Column(Integer, nullable=False)
    window_start = Column(DateTime, nullable=False)
    days_since_check = Column(Integer, nullable=False)
    recorded_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class PlayBaseline(Base):
    """
    The highest lifetime minutes seen for one game on one platform after a sync,
    and when it was last checked: what the next sync compares against. Only a
    higher total moves it, so a dip and recovery is never counted as play. A game
    seen for the first time sets a baseline and logs nothing.
    """
    __tablename__ = "play_baselines"
    __table_args__ = (UniqueConstraint("user_id", "game_id", "platform", name="uq_play_baseline"),)

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    game_id = Column(Integer, ForeignKey("games.id", ondelete="CASCADE"), nullable=False)
    platform = Column(String(20), nullable=False)
    minutes = Column(Integer, nullable=False)
    checked_at = Column(DateTime, nullable=False)


class SwitchPlayDay(Base):
    """
    One day a Switch game was played (specs/playtime-snapshots.md, Phase 3).

    Holds no minutes by design: Switch hours stay out of the wrap-up (owner
    decision), but the days feed its calendar and streaks. Days are only ever
    added, because the Switch service may stop returning older ones. Ids and
    dates only.
    """
    __tablename__ = "switch_play_days"
    __table_args__ = (
        UniqueConstraint("user_id", "game_id", "play_date", name="uq_switch_play_day"),
        Index("ix_switch_play_days_user_date", "user_id", "play_date"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    game_id = Column(Integer, ForeignKey("games.id", ondelete="CASCADE"), nullable=False)
    play_date = Column(Date, nullable=False)
    recorded_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class UnlockBackfillState(Base):
    """
    Where the slow background fetch of Steam and PlayStation unlock dates
    stands for one user (specs/playtime-snapshots.md, Phase 4). status is
    idle | running | paused | stopped | done. Holds a state word, a quiet-hours
    switch, timestamps and a short fixed note; never a token or a game name.
    """
    __tablename__ = "unlock_backfill_state"

    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    status = Column(String(10), nullable=False, default="idle")
    anytime = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    started_at = Column(DateTime, nullable=True)
    last_run_at = Column(DateTime, nullable=True)
    last_note = Column(String(200), nullable=True)


class UnlockBackfillMark(Base):
    """
    One game copy the unlock-date fetch has dealt with: outcome "done" (dates
    stored) or "failed" (nothing came back; attempts counts the tries). The
    marks are what make the fetch resumable: a game with a "done" mark, or a
    "failed" one at the attempt limit, is never asked for again.
    """
    __tablename__ = "unlock_backfill_marks"

    user_game_source_id = Column(Integer, ForeignKey("user_game_sources.id", ondelete="CASCADE"), primary_key=True)
    outcome = Column(String(10), nullable=False)
    attempts = Column(Integer, nullable=False, default=1)
    checked_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class ModelPerformance(Base):
    """
    One fitted measurement of how well a score matches real outcomes
    (specs/enhanced-recommendations.md Phase 5). Rows are history: a new fit adds
    a row so a later retrain can compare against, or roll back to, an earlier one.
    """
    __tablename__ = "model_performance"
    __table_args__ = (Index("ix_model_performance_user_metric", "user_id", "metric_name"),)

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    metric_name = Column(String(64), nullable=False)
    sample_count = Column(Integer, nullable=False)
    ece = Column(Float, nullable=True)  # expected calibration error, 0 = perfect
    calibration_curve = Column(Text, nullable=True)  # JSON list of [strength, rate]
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class UserProfile(Base):
    """
    User taste profile and preferences (see specs/enhanced-recommendations.md Phase 1).
    Stores questionnaire responses as raw JSON and optional taste description.
    """
    __tablename__ = "user_profile"
    __table_args__ = (
        Index("ix_user_profile_user_id", "user_id"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, unique=True)
    questionnaire_responses = Column(Text, nullable=True)
    taste_description = Column(Text, nullable=True)
    questionnaire_completed_at = Column(DateTime, nullable=True)
    # Leans slightly toward diversity by default — a candidate pool this
    # narrow (backlog-sized, not a full catalog) has little room to trade
    # relevance for diversity, so starting past dead-center gives MMR
    # something to work with before the user has told us anything.
    exploration_preference = Column(Float, default=0.35, nullable=False)
    # 0 = taste signals use playtime/implicit only (default); 1 = emphasize recently played games.
    taste_recency_emphasis = Column(Float, default=0.0, nullable=False)
    # Xbox Game Pass's catalog is generic per tier, not account-specific, so
    # the tier has to be told to us — unlike PS Plus below, whose catalog
    # already reflects whatever the linked account's own npsso grants.
    has_gamepass = Column(Boolean, default=False, nullable=False)
    gamepass_tier = Column(String(10), nullable=True)  # "console" | "pc" | "ultimate"
    has_ps_plus = Column(Boolean, default=False, nullable=False)
    # Activity window & opt-in auto-pause settings (specs/active-status.md).
    # Defaults stay conservative for new installs/forks: auto-pause is off.
    auto_pause_enabled = Column(Boolean, default=False, server_default=text("false"), nullable=False)
    auto_pause_months = Column(Integer, default=2, server_default="2", nullable=False)
    auto_pause_require_other_game = Column(Boolean, default=True, server_default=text("true"), nullable=False)
    active_window_days = Column(Integer, default=7, server_default="7", nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    user = relationship("User", back_populates="profile")


class UserReview(Base):
    """
    User-written reviews for games (see specs/enhanced-recommendations.md Phase 1).
    Explicit feedback for recommendation learning.
    """
    __tablename__ = "user_review"
    __table_args__ = (
        UniqueConstraint("user_id", "game_id", name="uq_user_review"),
        Index("ix_user_review_user_id", "user_id"),
        Index("ix_user_review_game_id", "game_id"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    game_id = Column(Integer, ForeignKey("games.id"), nullable=False)
    review_text = Column(Text, nullable=False)
    rating = Column(Integer, nullable=True)
    would_recommend = Column(Boolean, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    user = relationship("User")
    game = relationship("Game")


class RecommendationFeedback(Base):
    """
    Explicit user feedback on recommendations (Phase 0A-v2).
    Like/Dislike signals for learning what types of recommendations work.
    Replaces passive viewport tracking with intentional user actions.
    """
    __tablename__ = "recommendation_feedback"
    __table_args__ = (
        # Per feedback_type, not just per game — dismiss ("don't show me
        # this again") and like/dislike (a taste signal) are different
        # axes and must be able to coexist on the same game (0049).
        UniqueConstraint("user_id", "game_id", "feedback_type", name="uq_user_game_type_rec_feedback"),
        Index("ix_rec_feedback_user_game", "user_id", "game_id"),
        Index("ix_rec_feedback_type", "feedback_type"),
        Index("ix_rec_feedback_removed", "removed_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    game_id = Column(Integer, ForeignKey("games.id"), nullable=False)
    recommendation_id = Column(Integer, ForeignKey("recommendations.id"), nullable=True)
    
    feedback_type = Column(String(20), nullable=False)  # 'like' | 'dislike'
    
    # Context for analysis
    model_version = Column(String(50), nullable=True)
    rank_position = Column(Integer, nullable=True)
    
    # Soft delete (allows undo)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    removed_at = Column(DateTime, nullable=True)
    
    # Relationships
    user = relationship("User")
    game = relationship("Game")
    recommendation = relationship("Recommendation")


class RankingConfig(Base):
    """
    Versioned ranking weight configurations (see specs/enhanced-recommendations.md Phase 2).
    Allows A/B testing and rollback of ranking parameters.
    """
    __tablename__ = "ranking_config"
    __table_args__ = (
        Index("ix_ranking_config_is_active", "is_active"),
        Index("ix_ranking_config_created_at", "created_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    version = Column(String(32), nullable=False, unique=True)
    content_weight = Column(Float, nullable=False)
    learned_weight = Column(Float, nullable=False)
    # The learned ranker's replacement share — IGDB rating
    # (vote-count shrunk), review sentiment, and length-fit, promoted from
    # the display-only "Strength %" into actual ranking. Deliberately
    # excludes popularity/niche, which novelty_weight already covers from
    # the opposite direction.
    quality_weight = Column(Float, nullable=False, server_default="0.0")
    novelty_weight = Column(Float, nullable=False)
    is_active = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    created_by = Column(String(64), nullable=True)
    notes = Column(Text, nullable=True)

    def __repr__(self):
        return f"<RankingConfig(version={self.version}, active={self.is_active})>"


class RankerEvalRun(Base):
    """
    One row per retrain_models() attempt at training a user's learned
    ranker (see specs/enhanced-recommendations.md Phase 4) — whether or
    not the candidate was actually accepted.
    RANKER_MODEL_PATH is a single fixed path overwritten in place, so this
    table is the only history of what happened at each retrain: a
    rejected candidate never writes a pickle at all, and even an accepted
    one leaves no earlier generation to compare a later swap against.
    """
    __tablename__ = "ranker_eval_runs"
    __table_args__ = (
        Index("ix_ranker_eval_runs_user_id", "user_id"),
        Index("ix_ranker_eval_runs_created_at", "created_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    # accepted | rejected_baseline | rejected_regression |
    # skipped_insufficient_data | skipped_degenerate_split |
    # skipped_candidate_failed
    outcome = Column(String(32), nullable=False)
    n_samples = Column(Integer, nullable=True)
    n_train = Column(Integer, nullable=True)
    n_test = Column(Integer, nullable=True)
    candidate_ndcg_10 = Column(Float, nullable=True)
    baseline_ndcg_10 = Column(Float, nullable=True)
    previous_ndcg_10 = Column(Float, nullable=True)
    candidate_mrr = Column(Float, nullable=True)
    # What triggered this retrain — cron | catalog_ingest | feedback_signal | unknown.
    trigger = Column(String(20), nullable=False, default="unknown")

    user = relationship("User")

    def __repr__(self):
        return f"<RankerEvalRun(user_id={self.user_id}, outcome={self.outcome})>"


# ── Multi-platform ────────────────────────────────────────────────────────────
# Steam was the only platform for a long time, so its identifiers sit directly on
# users and games. The tables below generalise that: a platform is a value, never
# a column name, so adding PlayStation is a constant in platforms.py rather than
# a schema change. The legacy Steam columns still exist and are still read — see
# the 0027 migration, which backfills these from them.


class PlatformAccount(Base):
    """A linked account on one platform. One row per user per platform."""
    __tablename__ = "platform_accounts"
    __table_args__ = (
        UniqueConstraint("user_id", "platform", name="uq_platform_account_user_platform"),
        UniqueConstraint("platform", "platform_user_id", name="uq_platform_account_identity"),
        Index("ix_platform_accounts_user_id", "user_id"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    platform = Column(String(20), nullable=False)      # platforms.STEAM | XBOX | PLAYSTATION
    platform_user_id = Column(String(64), nullable=False)  # steamID64 / XUID / PSN account id

    display_name = Column(String(100))
    avatar_url = Column(String(500))
    profile_url = Column(String(500))

    # OAuth credentials for platforms that need per-user authorisation. Steam
    # does not (one server-side API key plus a public SteamID); Xbox and
    # PlayStation do. Holds the serialised token set, refresh token included,
    # so a background sync can run without the user signing in again.
    # Encrypted at rest (services/token_crypto.py); reads as a plain string, or
    # as the falsy UNREADABLE when the key is lost.
    oauth_token = Column(EncryptedText, nullable=True)
    oauth_expires_at = Column(DateTime, nullable=True)

    # Sync state is per-account: one platform failing must not mark the others stale.
    linked_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    last_sync_at = Column(DateTime, nullable=True)
    sync_started_at = Column(DateTime, nullable=True)
    # Set when Sync is pressed, cleared when a worker starts; see sync_state.QUEUE_GRACE.
    sync_queued_at = Column(DateTime, nullable=True)
    sync_last_error = Column(Text, nullable=True)
    # How the last sync ended: ok, partial, throttled, paused, sign_in_failed or error
    # (services/sync_state.OUTCOMES). Only sign_in_failed asks for a new sign-in.
    sync_outcome = Column(String(16), nullable=True)
    # PSN account trophy level (populated during psn_sync when available).
    trophy_level = Column(Integer, nullable=True)

    user = relationship("User", back_populates="platform_accounts")

    def __repr__(self):
        return f"<PlatformAccount({self.platform}:{self.platform_user_id})>"


class GamePlatformRef(Base):
    """
    A game's identifier on one platform — Steam appid, Xbox titleId, PSN title id.

    Kept as a child table rather than a column per platform so that identifying a
    game on a new service costs a row, not a migration.
    """
    __tablename__ = "game_platform_refs"
    __table_args__ = (
        UniqueConstraint("platform", "platform_game_id", name="uq_game_platform_ref_identity"),
        Index("ix_game_platform_refs_game_id", "game_id"),
    )

    id = Column(Integer, primary_key=True, index=True)
    game_id = Column(Integer, ForeignKey("games.id", ondelete="CASCADE"), nullable=False)
    platform = Column(String(20), nullable=False)
    platform_game_id = Column(String(64), nullable=False)

    game = relationship("Game", back_populates="platform_refs")

    def __repr__(self):
        return f"<GamePlatformRef({self.platform}:{self.platform_game_id})>"


class SubscriptionCatalogEntry(Base):
    """
    A game's membership in a subscription catalog — Game Pass Console/PC/EA
    Play, PlayStation Plus.

    Deliberately its own table rather than a GamePlatformRef row: catalog
    membership is time-varying (games enter and leave monthly) and a game can
    hold several sources at once (an Xbox Ultimate subscriber gets Console,
    PC and EA Play simultaneously), neither of which fits GamePlatformRef's
    static one-row-per-identity shape. See subscriptions.py.

    user_id is nullable and means two different things depending on source:
    Game Pass's catalog is genuinely global (the same for every subscriber in
    a market), so those rows carry no user_id. PS Plus's catalog reflects
    whatever tier the specific linked account's own npsso grants — a fact
    about that account, not the world — so those rows are scoped to the
    account's user_id. Two partial unique indexes enforce this per kind
    rather than one constraint that would either double-count PS Plus rows
    (if user_id were required) or let two users silently share Game Pass rows
    incorrectly if this were ever a genuinely multi-tenant deployment
    (if user_id were ignored).

    No removed_at / soft-delete: a sync simply upserts what it still finds and
    deletes what it no longer does. Nothing downstream needs to know *when* a
    title left a catalog, only that it's gone now.
    """
    __tablename__ = "subscription_catalog_entries"
    __table_args__ = (
        Index(
            "uq_subscription_catalog_entry_global", "game_id", "source", unique=True,
            postgresql_where=text("user_id IS NULL"),
            sqlite_where=text("user_id IS NULL"),
        ),
        Index(
            "uq_subscription_catalog_entry_per_user", "game_id", "source", "user_id", unique=True,
            postgresql_where=text("user_id IS NOT NULL"),
            sqlite_where=text("user_id IS NOT NULL"),
        ),
        Index("ix_subscription_catalog_entries_source", "source"),
    )

    id = Column(Integer, primary_key=True, index=True)
    game_id = Column(Integer, ForeignKey("games.id", ondelete="CASCADE"), nullable=False)
    source = Column(String(20), nullable=False)  # one of subscriptions.ALL
    # Null for global sources (Game Pass); set for account-scoped ones (PS Plus).
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    first_seen_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    last_seen_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))

    game = relationship("Game", back_populates="subscription_entries")

    def __repr__(self):
        return f"<SubscriptionCatalogEntry({self.source}:game_id={self.game_id})>"


class UserGameSource(Base):
    """
    What one platform knows about one of the user's games.

    A UserGame stays the single library entry; this holds the per-platform
    evidence behind it, so a game owned twice does not become two cards.

    playtime_minutes is deliberately nullable. Null means "played, duration
    unknown" — some Xbox titles report no MinutesPlayed at all. Storing 0 there
    would assert the game was never touched, and the recommender would learn it.
    """
    __tablename__ = "user_game_sources"
    __table_args__ = (
        UniqueConstraint("user_game_id", "platform", "format", name="uq_user_game_source_platform_format"),
        Index("ix_user_game_sources_user_game_id", "user_game_id"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_game_id = Column(Integer, ForeignKey("user_games.id", ondelete="CASCADE"), nullable=False)
    platform = Column(String(20), nullable=False)
    # "digital" | "physical" — an independent axis from platform: the same
    # title can be owned on one console digitally and another physically (a
    # PS4 disc alongside a PS5 digital copy), or even the same console both
    # ways. No sync provider can report this on its own (PSN's API in
    # particular has no purchase-format field at all) — every sync writes
    # "digital" and it stays user-correctable from there. See 0042.
    format = Column(String(10), nullable=False, server_default="digital")
    platform_game_id = Column(String(64), nullable=True)

    # A user-set override for which source is "the one I'm playing" — see
    # 0043. Without this, "currently playing" could only ever be inferred
    # from last_played, which a manually recorded copy never has (nothing
    # synced it), leaving a physical-only game with no way to be marked as
    # played at all. At most one source per UserGame should carry this;
    # enforced by set_source_current always clearing siblings first, not by
    # a DB constraint (see that migration's docstring for why).
    is_current = Column(Boolean, nullable=False, default=False, server_default="false")

    playtime_minutes = Column(Integer, nullable=True)   # null != 0 — see docstring
    last_played = Column(DateTime, nullable=True)

    achievements_unlocked = Column(Integer, nullable=True)
    achievements_total = Column(Integer, nullable=True)
    completion_pct = Column(Float, nullable=True)

    # The platform's own scoring: Xbox gamerscore, PlayStation trophy points.
    # Null on Steam, which has no equivalent. See platforms.POINTS_LABELS.
    points_earned = Column(Integer, nullable=True)
    points_total = Column(Integer, nullable=True)

    # Anything genuinely specific to one platform belongs here, not in a new
    # column — that is what keeps this table platform-neutral.
    platform_extra = Column(json_column(), nullable=True)

    synced_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    user_game = relationship("UserGame", back_populates="sources")
    achievements = relationship("UserGameAchievement", back_populates="user_game_source", cascade="all, delete-orphan")

    def __repr__(self):
        return f"<UserGameSource({self.platform}, {self.playtime_minutes}m)>"


class UserGameAchievement(Base):
    """
    One specific achievement/trophy on one platform's copy of a game —
    name, description, and whether it's actually unlocked. UserGameSource's
    achievements_unlocked/achievements_total/completion_pct are aggregate
    counts only; no per-achievement detail survives past them anywhere else
    in this schema, which is exactly why a "Continue Playing" nudge could
    never say anything more specific than a bare percentage.

    Keyed off UserGameSource, not UserGame directly — detail is inherently
    per-platform (a Steam and an Xbox copy of the same game have different
    achievement lists, unlocked independently).

    Deliberately NOT backfilled for the whole library — fetched lazily, on
    demand, only for whatever game a Continue Playing explanation is
    actually asked to explain (see services/achievement_detail.py). Steam
    needs a whole extra API call per game (GetSchemaForGame) and PSN's
    per-trophy fetch doubles its own request count, both against tight
    rate budgets — a full-library backfill would be expensive for detail
    most of the library will never actually need.
    """
    __tablename__ = "user_game_achievements"
    __table_args__ = (
        UniqueConstraint("user_game_source_id", "external_key", name="uq_user_game_achievement"),
        Index("ix_user_game_achievements_source_id", "user_game_source_id"),
        Index("ix_user_game_achievements_unlocked_at", "unlocked_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_game_source_id = Column(Integer, ForeignKey("user_game_sources.id", ondelete="CASCADE"), nullable=False)
    # Steam apiname | Xbox achievement id | PSN trophy_id — whatever that
    # platform uses to identify one specific achievement, stable across syncs.
    external_key = Column(String(200), nullable=False)
    name = Column(String(300), nullable=True)
    description = Column(Text, nullable=True)
    unlocked = Column(Boolean, nullable=False, default=False)
    unlocked_at = Column(DateTime, nullable=True)
    # PSN only — which trophy group this belongs to. "default" is the base
    # game; "001"/"002"/... are a specific DLC/expansion's own group. PSN is
    # the one platform whose API actually tells us which content an
    # achievement belongs to (Steam/Xbox schemas carry no such link at all).
    trophy_group_id = Column(String(20), nullable=True)
    # PSN only — bronze | silver | gold | platinum. Lets completion capture
    # (services/completion_capture.py) read the Platinum trophy's own earned
    # date directly instead of approximating with the latest of everything.
    trophy_type = Column(String(20), nullable=True)
    # Unified achievement metadata (specs/achievements-hub.md Phase 1).
    rarity_pct = Column(Float, nullable=True)
    points = Column(Integer, nullable=True)
    is_rare = Column(Boolean, nullable=True)
    is_base_game = Column(Boolean, nullable=True)
    set_id = Column(String(64), nullable=True)
    set_name = Column(String(200), nullable=True)
    icon_url = Column(String(500), nullable=True)
    fetched_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    user_game_source = relationship("UserGameSource", back_populates="achievements")

    def __repr__(self):
        return f"<UserGameAchievement({self.external_key}, unlocked={self.unlocked})>"


class PlatformFetchLog(Base):
    """
    When a platform sync last read one item (for example one Xbox title).

    A capped run reads only part of a large library; the next run starts with
    the items never read and then the oldest (services/fetch_log.py).
    """
    __tablename__ = "platform_fetch_log"
    __table_args__ = (
        UniqueConstraint("user_id", "service", "item_key", name="uq_platform_fetch_log_item"),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    service = Column(String(20), nullable=False)
    item_key = Column(String(64), nullable=False)
    fetched_at = Column(DateTime(timezone=True), nullable=False)


class MergeHistory(Base):
    """
    Restorable snapshot of a game merge (see specs/merge-safety-and-undo.md Phase 3).
    winner_game_id and loser_game_id are plain integers so history survives
    deletion or subsequent merges of either Game row.
    """
    __tablename__ = "merge_history"
    __table_args__ = (
        Index("ix_merge_history_user_id", "user_id"),
        Index("ix_merge_history_created_at", "created_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    winner_game_id = Column(Integer, nullable=False)
    loser_game_id = Column(Integer, nullable=False)
    winner_name = Column(String(200), nullable=False)
    loser_name = Column(String(200), nullable=False)
    merge_source = Column(String(20), nullable=False, default="manual", server_default="manual")
    snapshot_json = Column(json_column(), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    undone_at = Column(DateTime(timezone=True), nullable=True)

    user = relationship("User")
