# Spec: Explicit Recommendation Feedback System

> **Status**: `done`
> **Area**: `full-stack`
> **Last updated**: 2026-03-15

---

## 1. Problem / motivation

The current recommendation system logs "Delivered" events but has no frontend tracking for user engagement. The original plan called for passive viewport tracking (IntersectionObserver logging when cards are visible ≥500ms), but this approach has significant drawbacks:

**Problems with viewport tracking**:
- Ambiguous signal: scrolled past ≠ interested
- No user control: passive tracking feels invasive
- Noisy data: scroll jitter, accidental views
- Weak learning signal: presence ≠ preference
- No transparency: users don't know what's being tracked

**What should happen**: Users explicitly signal interest with Like/Dislike buttons, can review and manage their feedback, and understand exactly how their actions influence recommendations.

---

## 2. Requirements

### Must-have
- [x] `RecommendationFeedback` table for explicit like/dislike signals
- [x] Feedback CRUD API endpoints
- [x] Like/Dislike buttons on recommendation cards (always visible)
- [x] New "Insights" top-level page with 3 tabs
- [x] Tab 1: Feedback History (view/remove likes and dislikes)
- [x] Tab 2: What I've Learned (genre/developer/length preferences from feedback)
- [x] Tab 3: How It Works (moved from Settings + action impact table)
- [x] Optimistic UI updates (instant feedback without waiting for API)
- [x] Toast notifications with undo option
- [x] Feedback integrated into feature engineering for ranker training

### Nice-to-have
- [ ] Feedback stats visualization (charts showing genre preferences over time)
- [ ] Export feedback data as JSON
- [ ] Bulk feedback actions (like/dislike multiple games at once)

### Out of scope
- Viewport tracking (replaced by explicit feedback)
- Time-based engagement metrics (session duration, scroll depth)
- A/B testing different feedback UIs

---

## 3. Architectural considerations

| Decision | Option A | Option B | Chosen | Reason |
|----------|----------|----------|--------|--------|
| Like + Wishlist | Independent (can do both) | Wishlist auto-implies Like | A | More granular data; user might wishlist for reasons other than recommendation quality |
| Keep Viewed tracking? | Remove entirely | Keep for product metrics only | B | Useful for CTR calculation, but don't use for ML training |
| Dislike behavior | Hide card immediately | Just mark it | A with undo | Cleaner UX, but allow undo for mistakes |
| Action button placement | Always visible | Appear on hover | A | Discoverability > minimalism for feedback |
| Feedback stats | Show in Insights | Hide | A | Helps users understand what system learned |
| Feedback storage | Soft delete (removed_at) | Hard delete | A | Allows undo and historical analysis |
| Page structure | Settings tab | New top-level page | B | Feedback/insights need visibility, Settings is for configuration |

---

## 4. Implementation plan

### Phase 0A-v2 — Explicit Feedback System

**Goal**: Replace passive viewport tracking with explicit Like/Dislike feedback, create Insights page for transparency and control.

**Changes**:

**Backend**:
- `backend/models.py` — add `RecommendationFeedback` table
- `backend/schemas.py` — add `RecommendationFeedbackCreate`, `RecommendationFeedbackRead`, `FeedbackStatsRead`
- `backend/api/recommendations.py` — add feedback endpoints (POST, DELETE, GET)
- `backend/recommender/features.py` — add feedback-based features (liked_genre_overlap, disliked_genre_overlap, etc.)
- `backend/recommender/hybrid.py` — integrate feedback into training data generation

**Frontend**:
- `frontend/app/insights/page.tsx` — new top-level page with 3 tabs
- `frontend/components/FeedbackHistoryTab.tsx` — Tab 1: list of likes/dislikes with remove option
- `frontend/components/LearnedPreferencesTab.tsx` — Tab 2: genre/dev/length stats from feedback
- `frontend/components/HowItWorksTab.tsx` — Tab 3: moved from Settings + action impact
- `frontend/components/RecommendationCard.tsx` — add Like/Dislike/Wishlist action bar
- `frontend/components/DiscoverCard.tsx` — add Like/Dislike/Wishlist action bar
- `frontend/lib/api.ts` — add feedback API functions
- `frontend/app/settings/page.tsx` — remove "How It Works" section (moved to Insights)
- `frontend/components/NavBar.tsx` — add "Insights" link

**Test plan**:
- Unit: feedback CRUD, genre preference aggregation, feature engineering with feedback
- Integration: feedback endpoints, feedback in training pipeline
- Frontend: action bar interactions, optimistic updates, undo functionality
- E2E: like/dislike flow, feedback history management, insights page navigation

**Migration**: Yes — migration 0016 adds RecommendationFeedback table

---

## 5. Database schema

```python
class RecommendationFeedback(Base):
    __tablename__ = "recommendation_feedback"
    
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    game_id = Column(Integer, ForeignKey("games.id"), nullable=False)
    recommendation_id = Column(Integer, ForeignKey("recommendations.id"), nullable=True)
    
    feedback_type = Column(String, nullable=False)  # 'like' | 'dislike'
    
    # Context (for analysis)
    model_version = Column(String, nullable=True)
    rank_position = Column(Integer, nullable=True)
    
    # Soft delete (allows undo)
    created_at = Column(DateTime, default=datetime.utcnow)
    removed_at = Column(DateTime, nullable=True)
    
    # Relationships
    user = relationship("User", back_populates="recommendation_feedbacks")
    game = relationship("Game")
    recommendation = relationship("Recommendation")
    
    __table_args__ = (
        UniqueConstraint("user_id", "game_id", name="uq_user_game_feedback"),
        Index("ix_rec_feedback_user_game", "user_id", "game_id"),
        Index("ix_rec_feedback_type", "feedback_type"),
        Index("ix_rec_feedback_removed", "removed_at"),
    )
```

---

## 6. API endpoints

```python
# Give or update feedback
POST /api/recommendations/{steam_id}/feedback
Body: { game_id: int, feedback_type: 'like' | 'dislike', recommendation_id?: int, rank_position?: int }
Response: RecommendationFeedbackRead

# Remove feedback (soft delete)
DELETE /api/recommendations/{steam_id}/feedback/{game_id}
Response: 204 No Content

# Get feedback history
GET /api/recommendations/{steam_id}/feedback?type=like|dislike|all&include_removed=false
Response: List[RecommendationFeedbackRead]

# Get learned preferences (aggregated stats)
GET /api/recommendations/{steam_id}/feedback/stats
Response: {
  liked_genres: [{ genre: str, count: int }],
  disliked_genres: [{ genre: str, count: int }],
  liked_developers: [{ developer: str, count: int }],
  disliked_developers: [{ developer: str, count: int }],
  avg_liked_length: float,
  total_likes: int,
  total_dislikes: int
}
```

---

## 7. Feedback weights (for training)

```python
FEEDBACK_WEIGHTS = {
    # Explicit feedback (Phase 0A-v2)
    'like': +5,
    'dislike': -5,
    'wishlist': +8,
    'review_positive': +10,  # Rating ≥ 8
    'review_negative': -8,   # Rating ≤ 4
    
    # Implicit feedback (existing)
    'played_60min': +3,
    'finished': +10,
    'abandoned': -5,
    'paused': -3,
}
```

---

## 8. Feature engineering enhancements

New features for `build_feature_vector()`:

```python
def extract_feedback_features(user_id, candidate_game, db):
    """Extract features based on user's like/dislike history."""
    
    # Get user's feedback
    likes = get_active_feedback(user_id, 'like', db)
    dislikes = get_active_feedback(user_id, 'dislike', db)
    
    # Genre overlap
    liked_genres = extract_genres(likes)
    disliked_genres = extract_genres(dislikes)
    
    liked_genre_overlap = jaccard(candidate_game.genres, liked_genres)
    disliked_genre_overlap = jaccard(candidate_game.genres, disliked_genres)
    
    # Developer match
    liked_same_dev = 1 if candidate_game.developer in extract_developers(likes) else 0
    disliked_same_dev = 1 if candidate_game.developer in extract_developers(dislikes) else 0
    
    return {
        'liked_genre_overlap': liked_genre_overlap,
        'disliked_genre_overlap': disliked_genre_overlap,
        'liked_same_dev': liked_same_dev,
        'disliked_same_dev': disliked_same_dev,
    }
```

---

## 9. UX flows

### **Flow 1: Like a recommendation**
1. User clicks 👍 Like button on card
2. Button fills with purple, shows glow
3. Toast appears: "Liked! We'll recommend more like this. [Undo]"
4. Backend logs feedback with context (rank_position, model_version)
5. Card state updates immediately (optimistic)

### **Flow 2: Dislike a recommendation**
1. User clicks 👎 Dislike button on card
2. Button fills with red, card fades out and slides away
3. Toast appears: "Disliked. We'll recommend less like this. [Undo]"
4. If undo: card slides back in, feedback removed
5. If not undone: card removed from view after 3s

### **Flow 3: View feedback history**
1. User navigates to Insights page
2. Sees tabs: Feedback History | What I've Learned | How It Works
3. Feedback History shows all likes/dislikes with game cards
4. Click "Remove Feedback" to undo
5. Feedback removed, card updates immediately

### **Flow 4: Understand learned preferences**
1. User clicks "What I've Learned" tab
2. Sees aggregated stats: liked genres, disliked genres, developers, length preferences
3. Understands why certain games are being recommended
4. Can go to Feedback History to adjust if needed

---

## 10. Open questions

- [x] Should Like/Dislike be mutually exclusive with Wishlist? **Answered**: No, independent signals
- [x] Should we keep Viewed tracking? **Answered**: Yes for metrics, no for ML
- [x] Should Dislike hide the card? **Answered**: Yes with undo toast
- [x] Where should action buttons live? **Answered**: Always visible on card
- [x] Should we show feedback stats? **Answered**: Yes in Insights page
- [ ] Should feedback affect recommendations immediately or only after retrain? **Proposed**: Only after retrain (weekly)
- [ ] Should we show "X users liked this" (social proof)? **Proposed**: No, single-user system

---

## 11. Change log

| Date | Change | Author |
|------|--------|--------|
| 2026-03-15 | Initial spec for explicit feedback system | AI Agent |
| 2026-04-07 | Status `approved` → `done` (requirements fully implemented). | — |
