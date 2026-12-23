"""
Review API endpoints (see specs/enhanced-recommendations.md Phase 1).

Allows users to write and manage reviews for games.
"""

import logging
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, joinedload

from database import get_db
from api.deps import current_steam_id, current_user
from models import User, Game, UserReview, UserGame
from schemas import UserReviewCreate, UserReviewUpdate, UserReviewRead, ReviewImproveRequest, ReviewImproveResponse
from llm.ollama_client import improve_review_text
from api.llm_router import require_ai_enabled

router = APIRouter()
logger = logging.getLogger(__name__)


def _mirror_rating_to_library(db: Session, user_id: int, game_id: int, rating: int | None) -> None:
    """
    A review's own 1-10 rating only ever reached this table, not
    UserGame.personal_rating — the field the recommender actually reads
    (calculate_implicit_score, get_seed_game_ids' rated-games branch, the
    learned ranker's training labels). A user could write a glowing 10/10
    review and it would have zero effect on their recommendations, the
    same number typed directly on the library card would. Mirrored here
    so writing a review is never a no-op for taste signal.
    """
    if rating is None:
        return
    user_game = db.query(UserGame).filter(
        UserGame.user_id == user_id, UserGame.game_id == game_id
    ).first()
    if user_game is not None:
        user_game.personal_rating = rating


@router.get("", response_model=list[UserReviewRead])
def get_user_reviews(db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id), user: User = Depends(current_user)):
    """Get all reviews written by the user."""
    
    reviews = (
        db.query(UserReview)
        .options(joinedload(UserReview.game))
        .filter(UserReview.user_id == user.id)
        .order_by(UserReview.created_at.desc())
        .all()
    )
    return reviews


@router.get("/game/{game_id}", response_model=UserReviewRead)
def get_review_for_game(game_id: int, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id), user: User = Depends(current_user)):
    """Get user's review for a specific game."""
    
    review = (
        db.query(UserReview)
        .options(joinedload(UserReview.game))
        .filter(UserReview.user_id == user.id, UserReview.game_id == game_id)
        .first()
    )
    if not review:
        raise HTTPException(status_code=404, detail="Review not found")
    
    return review


@router.post("", response_model=UserReviewRead)
def create_review(payload: UserReviewCreate, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id), user: User = Depends(current_user)):
    """Create a new review for a game."""
    
    # Check if game exists
    game = db.query(Game).filter(Game.id == payload.game_id).first()
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    
    # Check if review already exists
    existing = db.query(UserReview).filter(
        UserReview.user_id == user.id,
        UserReview.game_id == payload.game_id
    ).first()
    if existing:
        raise HTTPException(status_code=400, detail="Review already exists for this game")
    
    # Validate rating if provided
    if payload.rating is not None and (payload.rating < 1 or payload.rating > 10):
        raise HTTPException(status_code=400, detail="Rating must be between 1 and 10")
    
    review = UserReview(
        user_id=user.id,
        game_id=payload.game_id,
        review_text=payload.review_text,
        rating=payload.rating,
        would_recommend=payload.would_recommend,
    )
    db.add(review)
    _mirror_rating_to_library(db, user.id, payload.game_id, payload.rating)
    db.commit()
    from services.library_cache import library_changed

    # The rating is mirrored onto the library entry, which Patterns reads.
    library_changed(user.id)
    db.refresh(review)
    
    # Eager load game for response
    review = (
        db.query(UserReview)
        .options(joinedload(UserReview.game))
        .filter(UserReview.id == review.id)
        .first()
    )
    return review


@router.patch("/game/{game_id}", response_model=UserReviewRead)
def update_review(game_id: int, payload: UserReviewUpdate, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id), user: User = Depends(current_user)):
    """Update an existing review."""
    
    review = db.query(UserReview).filter(
        UserReview.user_id == user.id,
        UserReview.game_id == game_id
    ).first()
    if not review:
        raise HTTPException(status_code=404, detail="Review not found")
    
    # Update fields if provided
    if payload.review_text is not None:
        review.review_text = payload.review_text
    if payload.rating is not None:
        if payload.rating < 1 or payload.rating > 10:
            raise HTTPException(status_code=400, detail="Rating must be between 1 and 10")
        review.rating = payload.rating
        _mirror_rating_to_library(db, user.id, game_id, payload.rating)
    if payload.would_recommend is not None:
        review.would_recommend = payload.would_recommend

    db.commit()
    from services.library_cache import library_changed

    # The rating is mirrored onto the library entry, which Patterns reads.
    library_changed(user.id)
    db.refresh(review)
    
    # Eager load game for response
    review = (
        db.query(UserReview)
        .options(joinedload(UserReview.game))
        .filter(UserReview.id == review.id)
        .first()
    )
    return review


@router.post("/improve", response_model=ReviewImproveResponse)
def improve_review(payload: ReviewImproveRequest, steam_id: str = Depends(current_steam_id), user: User = Depends(current_user)):
    """Grammar/clarity pass on the user's in-progress review text via the local LLM."""

    text = payload.review_text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Review text is empty")

    require_ai_enabled()
    try:
        improved = improve_review_text(text)
    except Exception:
        logger.warning("Review improve request failed", exc_info=True)
        raise HTTPException(status_code=503, detail="Couldn't reach the AI assistant. Try again in a moment.")

    return ReviewImproveResponse(improved_text=improved)


@router.delete("/game/{game_id}")
def delete_review(game_id: int, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id), user: User = Depends(current_user)):
    """Delete a review."""
    
    deleted = db.query(UserReview).filter(
        UserReview.user_id == user.id,
        UserReview.game_id == game_id
    ).delete()
    db.commit()
    
    if not deleted:
        raise HTTPException(status_code=404, detail="Review not found")
    
    return {"status": "deleted", "game_id": game_id}
