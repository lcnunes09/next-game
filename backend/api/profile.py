"""
User Profile API endpoints (Phase 1).

Manages user taste profile, questionnaire responses, and feedback.
"""

import logging
import json
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

import subscriptions
from database import get_db
from api.deps import current_steam_id
from api.steam import get_or_create_user_for_session
from models import UserProfile, UserGameFeedback, Game
from schemas import (
    UserProfileRead,
    UserProfileUpdate,
    UserGameFeedbackCreate,
    UserGameFeedbackRead,
)
from services.questionnaire import get_questionnaire, validate_questionnaire_responses
from recommender.hybrid import build_user_profile_dict

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/questionnaire")
def get_questionnaire_definition():
    """Get the taste questionnaire definition."""
    return {"questions": get_questionnaire()}


def _rank_taste_entries(prefs: dict[str, float], top: list[str]) -> list[dict]:
    """All observed genres/themes ranked by inferred score, each flagged
    `suggested` when it's both in the top-N and positively scored — a
    frequent-but-abandoned genre must never get pre-checked just because
    it's frequent."""
    suggested_set = {name for name in top if prefs.get(name, 0) > 0}
    return [
        {"name": name, "score": score, "suggested": name in suggested_set}
        for name, score in sorted(prefs.items(), key=lambda kv: kv[1], reverse=True)
    ]


@router.get("/taste-preview")
def get_taste_preview(db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """
    Inferred genre/theme preferences from playtime/ratings/favorites, for
    the onboarding questionnaire's confirm-not-reask step — playtime alone
    can mislead (a heavily-played but never-favorited/rated game still
    scores nonzero), so this is a starting point for the user to correct,
    not a final answer.
    """
    user = get_or_create_user_for_session(db, steam_id)
    profile = build_user_profile_dict(user, db)
    return {
        "genres": _rank_taste_entries(profile["genre_prefs"], profile["top_genres"]),
        "themes": _rank_taste_entries(profile["theme_prefs"], profile["top_themes"]),
        "has_play_history": profile["total_played_games"] > 0,
    }


@router.get("", response_model=UserProfileRead)
def get_profile(db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """Get user's taste profile."""
    user = get_or_create_user_for_session(db, steam_id)

    profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    if not profile:
        # Create empty profile if it doesn't exist
        profile = UserProfile(user_id=user.id)
        db.add(profile)
        db.commit()
        db.refresh(profile)
    
    return profile


@router.patch("", response_model=UserProfileRead)
def update_profile(payload: UserProfileUpdate, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """Update user's taste profile."""
    user = get_or_create_user_for_session(db, steam_id)

    profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    if not profile:
        profile = UserProfile(user_id=user.id)
        db.add(profile)
    
    # Update fields if provided
    if payload.questionnaire_responses is not None:
        # Validate JSON
        try:
            json.loads(payload.questionnaire_responses)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="Invalid JSON in questionnaire_responses")
        
        profile.questionnaire_responses = payload.questionnaire_responses
        profile.questionnaire_completed_at = datetime.now(timezone.utc)
    
    if payload.taste_description is not None:
        profile.taste_description = payload.taste_description
    
    if payload.exploration_preference is not None:
        # Clamp to valid range [0.0, 1.0]
        profile.exploration_preference = max(0.0, min(1.0, payload.exploration_preference))

    if payload.taste_recency_emphasis is not None:
        profile.taste_recency_emphasis = max(0.0, min(1.0, payload.taste_recency_emphasis))

    if payload.has_gamepass is not None:
        profile.has_gamepass = payload.has_gamepass

    if payload.gamepass_tier is not None:
        if payload.gamepass_tier not in subscriptions.GAMEPASS_TIERS:
            raise HTTPException(
                status_code=400,
                detail=f"gamepass_tier must be one of {subscriptions.GAMEPASS_TIERS}",
            )
        profile.gamepass_tier = payload.gamepass_tier

    if payload.has_ps_plus is not None:
        profile.has_ps_plus = payload.has_ps_plus

    profile.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(profile)
    return profile


@router.post("/questionnaire", response_model=UserProfileRead)
def submit_questionnaire(responses: dict, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """
    Submit questionnaire responses.
    Expected format: {"question_id": "answer", ...}
    """
    user = get_or_create_user_for_session(db, steam_id)

    # Validate responses structure
    if not isinstance(responses, dict):
        raise HTTPException(status_code=400, detail="Responses must be a dictionary")
    
    # Validate responses against questionnaire schema
    try:
        validate_questionnaire_responses(responses)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    
    # Get or create profile
    profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    if not profile:
        profile = UserProfile(user_id=user.id)
        db.add(profile)
    
    # Store responses as JSON string
    profile.questionnaire_responses = json.dumps(responses)
    profile.questionnaire_completed_at = datetime.now(timezone.utc)
    
    db.commit()
    db.refresh(profile)
    return profile


@router.post("/feedback", response_model=UserGameFeedbackRead)
def submit_feedback(payload: UserGameFeedbackCreate, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """
    Submit explicit feedback for a game.
    Feedback types: thumbs_up, thumbs_down, dismiss, save
    """
    user = get_or_create_user_for_session(db, steam_id)

    # Check if game exists
    game = db.query(Game).filter(Game.id == payload.game_id).first()
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    
    # Validate feedback_type
    valid_types = {"thumbs_up", "thumbs_down", "dismiss", "save"}
    if payload.feedback_type not in valid_types:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid feedback_type. Must be one of: {valid_types}"
        )
    
    # Check if feedback already exists (upsert behavior)
    existing = db.query(UserGameFeedback).filter(
        UserGameFeedback.user_id == user.id,
        UserGameFeedback.game_id == payload.game_id
    ).first()
    
    if existing:
        # Update existing feedback
        existing.feedback_type = payload.feedback_type
        db.commit()
        db.refresh(existing)
        return existing
    else:
        # Create new feedback
        feedback = UserGameFeedback(
            user_id=user.id,
            game_id=payload.game_id,
            feedback_type=payload.feedback_type,
        )
        db.add(feedback)
        db.commit()
        db.refresh(feedback)
        return feedback


@router.get("/feedback", response_model=list[UserGameFeedbackRead])
def get_all_feedback(db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """Get all feedback submitted by the user."""
    user = get_or_create_user_for_session(db, steam_id)

    feedback = (
        db.query(UserGameFeedback)
        .filter(UserGameFeedback.user_id == user.id)
        .order_by(UserGameFeedback.created_at.desc())
        .all()
    )
    return feedback
