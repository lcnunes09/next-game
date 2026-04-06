from sqlalchemy import (
    Column, Integer, String, Float, Text, DateTime, Boolean,
    ForeignKey, UniqueConstraint, Index, ARRAY, LargeBinary
)
from sqlalchemy.orm import DeclarativeBase, relationship
from datetime import datetime, timezone


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    steam_id = Column(String(20), unique=True, nullable=False, index=True)
    display_name = Column(String(100))
    avatar_url = Column(String(500))
    profile_url = Column(String(500))
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    last_sync_at = Column(DateTime, nullable=True)
    # Non-null while a library sync is running; cleared on completion (or when considered stale).
    library_sync_started_at = Column(DateTime, nullable=True)
    library_sync_last_error = Column(Text, nullable=True)

    user_games = relationship("UserGame", back_populates="user", cascade="all, delete-orphan")
    recommendations = relationship("Recommendation", back_populates="user", cascade="all, delete-orphan")
    chat_sessions = relationship("ChatSession", back_populates="user", cascade="all, delete-orphan")
    wishlist = relationship("UserWishlist", back_populates="user", cascade="all, delete-orphan")


class Game(Base):
    __tablename__ = "games"

    id = Column(Integer, primary_key=True, index=True)
    steam_appid = Column(Integer, nullable=True, index=True)  # nullable for catalog-only (IGDB) games; unique when not null (see migration)
    igdb_id = Column(Integer, nullable=True, index=True)  # unique when not null for catalog games (see migration)
    name = Column(String(200), nullable=False)
    header_image = Column(String(500))
    capsule_image = Column(String(500))
    description = Column(Text)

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
    age_ratings = Column(ARRAY(Integer), nullable=True)  # ESRB/PEGI rating IDs

    # HowLongToBeat
    hltb_main = Column(Float)
    hltb_extra = Column(Float)
    hltb_completionist = Column(Float)

    # Enrichment timestamps
    igdb_enriched_at = Column(DateTime, nullable=True)
    hltb_enriched_at = Column(DateTime, nullable=True)

    user_games = relationship("UserGame", back_populates="game")
    recommendations = relationship("Recommendation", back_populates="game")
    wishlist = relationship("UserWishlist", back_populates="game")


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
    # Weighted rarity score (higher = rarer achievements unlocked)
    achievement_score = Column(Float, default=0.0)

    # backlog | playing | played (auto-assigned by sync)
    # paused | abandoned (manually set by user — sync will not override)
    status = Column(String(20), default="backlog")
    status_locked = Column(Boolean, default=False)  # True when user manually set status
    hidden = Column(Boolean, default=False)          # excluded from library view
    is_favorite = Column(Boolean, default=False)
    personal_rating = Column(Integer, nullable=True)  # 1-10
    notes = Column(Text, nullable=True)
    last_played = Column(DateTime, nullable=True)

    user = relationship("User", back_populates="user_games")
    game = relationship("Game", back_populates="user_games")


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    id = Column(String(64), primary_key=True)          # client-generated UUID
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    title = Column(String(200), default="New chat")
    messages = Column(Text, default="[]")              # JSON array of {role, content}
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    user = relationship("User", back_populates="chat_sessions")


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
    steam_appid = Column(Integer, nullable=False, index=True)
    name = Column(String(200))
    header_image = Column(String(500))

    score = Column(Float, default=0.0)
    als_score = Column(Float, default=0.0)
    content_score = Column(Float, default=0.0)
    explanation_text = Column(Text, nullable=True)
    generated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    user = relationship("User", back_populates="recommendations")
    game = relationship("Game", back_populates="recommendations")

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

    user = relationship("User", back_populates="wishlist")
    game = relationship("Game", back_populates="wishlist")
