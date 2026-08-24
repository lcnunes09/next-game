"""
Review API endpoints (Phase 1).

Allows users to write and manage reviews for games.
"""

import logging
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, joinedload

from database import get_db
from api.deps import current_steam_id
from models import User, Game, UserReview
from schemas import UserReviewCreate, UserReviewUpdate, UserReviewRead

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("", response_model=list[UserReviewRead])
def get_user_reviews(db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """Get all reviews written by the user."""
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    reviews = (
        db.query(UserReview)
        .options(joinedload(UserReview.game))
        .filter(UserReview.user_id == user.id)
        .order_by(UserReview.created_at.desc())
        .all()
    )
    return reviews


@router.get("/game/{game_id}", response_model=UserReviewRead)
def get_review_for_game(game_id: int, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """Get user's review for a specific game."""
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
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
def create_review(payload: UserReviewCreate, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """Create a new review for a game."""
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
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
    db.commit()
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
def update_review(game_id: int, payload: UserReviewUpdate, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """Update an existing review."""
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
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
    if payload.would_recommend is not None:
        review.would_recommend = payload.would_recommend
    
    db.commit()
    db.refresh(review)
    
    # Eager load game for response
    review = (
        db.query(UserReview)
        .options(joinedload(UserReview.game))
        .filter(UserReview.id == review.id)
        .first()
    )
    return review


@router.delete("/game/{game_id}")
def delete_review(game_id: int, db: Session = Depends(get_db), steam_id: str = Depends(current_steam_id)):
    """Delete a review."""
    user = db.query(User).filter(User.steam_id == steam_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    deleted = db.query(UserReview).filter(
        UserReview.user_id == user.id,
        UserReview.game_id == game_id
    ).delete()
    db.commit()
    
    if not deleted:
        raise HTTPException(status_code=404, detail="Review not found")
    
    return {"status": "deleted", "game_id": game_id}
