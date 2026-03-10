from sqlalchemy import (
    Column, Integer, String, Float, Text, DateTime, Boolean,
    ForeignKey, UniqueConstraint, Index, ARRAY
)
from sqlalchemy.orm import DeclarativeBase, relationship
from datetime import datetime


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    steam_id = Column(String(20), unique=True, nullable=False, index=True)
    display_name = Column(String(100))
    avatar_url = Column(String(500))
    profile_url = Column(String(500))
    created_at = Column(DateTime, default=datetime.utcnow)
    last_sync_at = Column(DateTime, nullable=True)

    user_games = relationship("UserGame", back_populates="user", cascade="all, delete-orphan")
    recommendations = relationship("Recommendation", back_populates="user", cascade="all, delete-orphan")


class Game(Base):
    __tablename__ = "games"

    id = Column(Integer, primary_key=True, index=True)
    steam_appid = Column(Integer, unique=True, nullable=False, index=True)
    igdb_id = Column(Integer, nullable=True)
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

    # HowLongToBeat
    hltb_main = Column(Float)
    hltb_extra = Column(Float)
    hltb_completionist = Column(Float)

    # Enrichment timestamps
    igdb_enriched_at = Column(DateTime, nullable=True)
    hltb_enriched_at = Column(DateTime, nullable=True)

    user_games = relationship("UserGame", back_populates="game")
    recommendations = relationship("Recommendation", back_populates="game")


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

    status = Column(String(20), default="backlog")  # backlog | playing | played
    personal_rating = Column(Integer, nullable=True)  # 1-10
    notes = Column(Text, nullable=True)
    last_played = Column(DateTime, nullable=True)

    user = relationship("User", back_populates="user_games")
    game = relationship("Game", back_populates="user_games")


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
    generated_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="recommendations")
    game = relationship("Game", back_populates="recommendations")

    __table_args__ = (
        Index("ix_recommendations_user_id", "user_id"),
    )
