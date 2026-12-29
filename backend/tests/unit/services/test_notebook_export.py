"""Unit tests for services.notebook_export (see specs/notebook-export.md)."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from models import (
    ChatFeedback,
    ChatGlossaryEntry,
    ChatSession,
    ChatTurn,
    Game,
    PlatformAccount,
    RankingConfig,
    Recommendation,
    RecommendationDelivered,
    RecommendationFeedback,
    RecommendationInteracted,
    RecommendationOutcome,
    UserGameSource,
    UserProfile,
    UserReview,
    UserWishlist,
)
from services.notebook_export import (
    build_notebook_export,
    sanitize_export_text,
    split_markdown_parts,
)
from tests.conftest import make_game, make_user, make_user_game


def test_exports_all_five_sections_and_preserves_verbatim_prose(db):
    user = make_user(db, steam_id="76561198123456789", name="PlayerOne")
    db.add(
        PlatformAccount(
            user_id=user.id,
            platform="playstation",
            platform_user_id="psn-secret-id-999",
            oauth_token="super-secret-oauth-token-value",
            last_sync_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        )
    )
    db.add(
        RankingConfig(
            version="v2.1.0",
            content_weight=0.55,
            learned_weight=0.0,
            quality_weight=0.35,
            novelty_weight=0.10,
            is_active=True,
        )
    )
    db.add(
        UserProfile(
            user_id=user.id,
            taste_description="I love tightly paced action RPGs with unforgettable music.",
            questionnaire_responses=json.dumps({
                "q1_gameplay_preference": ["Story-driven and narrative-focused"],
                "q2_game_length": "Medium (5-20 hours) - A good weekend game",
                "q5_genres": ["Role-playing (RPG)"],
                "q7_graphics_importance": 4,
            }),
            questionnaire_completed_at=datetime(2026, 11, 15, tzinfo=timezone.utc),
            exploration_preference=0.4,
            taste_recency_emphasis=0.2,
            has_gamepass=True,
            gamepass_tier="ultimate",
            has_ps_plus=True,
        )
    )

    g_loved = make_game(
        db,
        steam_appid=1001,
        name="Chrono Echoes",
        genres=["Role-playing (RPG)", "Adventure"],
        themes=["Science fiction"],
        hltb_main=18.5,
        igdb_rating=92.0,
    )
    g_dropped = make_game(
        db,
        steam_appid=1002,
        name="Grind Quest",
        genres=["Action"],
        themes=["Fantasy"],
        hltb_main=80.0,
        igdb_rating=65.0,
    )
    g_wish = make_game(
        db,
        steam_appid=1003,
        name="Starlight Tactics",
        genres=["Strategy"],
        themes=["Science fiction"],
        hltb_main=25.0,
        igdb_rating=88.0,
    )
    g_rec = make_game(
        db,
        steam_appid=1004,
        name="Quiet Harbor",
        genres=["Adventure"],
        themes=["Mystery"],
        hltb_main=10.0,
        igdb_rating=84.0,
    )

    ug1 = make_user_game(
        db,
        user,
        g_loved,
        playtime_minutes=1200,
        status="played",
        personal_rating=9,
        is_favorite=True,
    )
    ug1.notes = "Line one of my personal note.\nLine two keeps my exact voice — not flattened!"
    ug1.last_played = datetime(2026, 12, 10, tzinfo=timezone.utc)
    ug1.achievement_count = 20
    ug1.achievement_unlocked = 20
    ug1.achievement_score = 100.0
    db.flush()
    db.add(
        UserGameSource(
            user_game_id=ug1.id,
            platform="ps5",
            format="physical",
            playtime_minutes=1200,
            points_earned=1200,
            points_total=1200,
        )
    )
    ug2 = make_user_game(
        db,
        user,
        g_dropped,
        playtime_minutes=120,
        status="abandoned",
        personal_rating=4,
    )
    db.add(
        UserGameSource(
            user_game_id=ug2.id,
            platform="xbox",
            format="digital",
            playtime_minutes=120,
            points_earned=50,
            points_total=1000,
        )
    )
    db.add(
        UserReview(
            user_id=user.id,
            game_id=g_loved.id,
            review_text="Best ending I have played all year.\nZero filler.",
            rating=9,
            would_recommend=True,
        )
    )
    db.add(
        UserWishlist(
            user_id=user.id,
            game_id=g_wish.id,
            intended_platform="switch",
        )
    )
    db.add(
        ChatGlossaryEntry(
            user_id=user.id,
            phrase="cozy night",
            kind="genre",
            target="Adventure",
        )
    )
    db.add(
        Recommendation(
            user_id=user.id,
            game_id=g_rec.id,
            name="Quiet Harbor",
            score=0.812,
            content_score=0.79,
            quality_prior_score=0.86,
            novelty_score=0.72,
            diversity_badge="Familiar",
            comparison_strength="strong",
            top_similar_game_id=g_loved.id,
            explanation_text="Matches your taste for focused narrative adventures.",
        )
    )
    db.add(
        RecommendationFeedback(
            user_id=user.id,
            game_id=g_dropped.id,
            feedback_type="dislike",
            rank_position=3,
            model_version="v2.1.0",
        )
    )
    delivered = RecommendationDelivered(
        user_id=user.id,
        game_id=g_rec.id,
        rank_position=1,
        recommendation_batch_id="batch-1",
        model_version="v2.1.0",
        ranking_config_version="v2.1.0",
    )
    db.add(delivered)
    db.flush()
    db.add(
        RecommendationInteracted(
            delivered_id=delivered.id,
            interaction_type="save",
        )
    )
    db.add(
        RecommendationOutcome(
            delivered_id=delivered.id,
            user_id=user.id,
            game_id=g_rec.id,
            played_within_7d=True,
            finished_within_30d=False,
        )
    )

    session = ChatSession(
        id="thread-abc",
        user_id=user.id,
        title="Weekend Picks",
        messages=json.dumps([
            {"role": "user", "content": "What should I play this rainy weekend?"},
            {"role": "assistant", "content": "Try Quiet Harbor — around 10 hours."},
        ]),
        created_at=datetime(2026, 12, 20, tzinfo=timezone.utc),
    )
    db.add(session)
    turn = ChatTurn(
        user_id=user.id,
        thread_id="thread-abc",
        question="What should I play this rainy weekend?",
        answer="Try Quiet Harbor — around 10 hours.",
        source="model",
    )
    db.add(turn)
    db.flush()
    db.add(
        ChatFeedback(
            turn_id=turn.id,
            user_id=user.id,
            rating=1,
            correction="Spot on recommendation length.",
        )
    )
    db.commit()

    progress_events: list[tuple[int, str]] = []
    result = build_notebook_export(
        user=user,
        db=db,
        progress_cb=lambda pct, step: progress_events.append((pct, step)),
    )

    assert len(result.files) == 1
    assert result.files[0].filename == "next-game-notebook-export.md"
    md = result.files[0].content

    for heading in (
        "## 1. Project Overview & Site Content",
        "## 2. My Gaming Library & Play History (All Platforms)",
        "## 3. Taste Profile & Preferences",
        "## 4. Recommendation History & Feedback",
        "## 5. Chat History (My Gaming Conversations)",
    ):
        assert heading in md

    assert "v2.1.0" in md
    assert "Chrono Echoes" in md
    assert "PS5 (phys)" in md
    assert "1200/1200pts" in md
    assert "Grind Quest" in md
    assert "50/1000G" in md
    assert "Starlight Tactics" in md
    assert "Nintendo Switch" in md
    assert "Line one of my personal note.\nLine two keeps my exact voice — not flattened!" in md
    assert "Best ending I have played all year.\nZero filler." in md
    assert "I love tightly paced action RPGs with unforgettable music." in md
    assert "cozy night" in md
    assert "Quiet Harbor" in md
    assert "What should I play this rainy weekend?" in md
    assert "Try Quiet Harbor — around 10 hours." in md
    assert "Spot on recommendation length." in md

    # Account IDs and OAuth tokens must never appear.
    assert "76561198123456789" not in md
    assert "psn-secret-id-999" not in md
    assert "super-secret-oauth-token-value" not in md

    assert result.stats.game_count == 2
    assert result.stats.wishlist_count == 1
    assert result.stats.review_count == 1
    assert result.stats.note_count == 1
    assert result.stats.recommendation_count == 1
    assert result.stats.feedback_count == 1
    assert result.stats.chat_session_count == 1
    assert result.stats.chat_message_count == 2

    pcts = [p for p, _ in progress_events]
    assert pcts == sorted(pcts)
    assert pcts[-1] == 100


def test_sanitizer_redacts_secrets_tokens_urls_and_emails():
    fake_key = "-".join(["synthetic", "test", "key", "123456"])
    fake_jwt = ".".join(["eyJhbGciOiJIUzI1NiJ9", "eyJzdWIiOiIxMjM0NTY3ODkwIn0", "signaturevalue12345"])
    fake_bearer = "Bearer " + "x" * 32
    fake_db = "postgresql://" + "user:pass@localhost:5432/nextgame"
    raw = (
        f"Key={fake_key} "
        f"DB={fake_db} "
        "Ref=op://Personal/NextGame/API_KEY "
        f"Auth={fake_bearer} "
        f"JWT={fake_jwt} "
        "Profile=https://steamcommunity.com/profiles/76561198000000099 "
        "Email=player@example.com "
        "ID=76561198000000099 "
        "Keep my game note: loved Elden Ring (9/10)!"
    )
    cleaned = sanitize_export_text(
        raw,
        exact_secrets={fake_key},
        account_ids={"76561198000000099"},
    )

    assert fake_key not in cleaned
    assert "postgresql://" not in cleaned
    assert "op://Personal" not in cleaned
    assert "x" * 32 not in cleaned
    assert "eyJhbGciOiJIUzI1NiJ9" not in cleaned
    assert "steamcommunity.com/profiles/" not in cleaned
    assert "player@example.com" not in cleaned
    assert "76561198000000099" not in cleaned
    assert "loved Elden Ring (9/10)!" in cleaned


def test_split_markdown_parts_splits_large_export_cleanly():
    big_chat = "\n".join(
        f"### Thread {i}\n\n**User:** Message {i} " + ("gaming " * 80) + f"\n\n**Assistant:** Reply {i}\n"
        for i in range(12)
    )
    markdown = "# NextGame — Personal Gaming Profile & Knowledge Base\n\n## 5. Chat History\n\n" + big_chat

    files = split_markdown_parts(markdown, max_part_bytes=4096)

    assert len(files) >= 2
    assert files[0].filename == "next-game-notebook-export-part1.md"
    assert files[1].filename == "next-game-notebook-export-part2.md"
    assert all(f.size_bytes <= 4096 for f in files)
    joined = "\n".join(f.content for f in files)
    for i in range(12):
        assert f"### Thread {i}" in joined
        assert f"Reply {i}" in joined
    assert "(Part 1 of " in files[0].content
    assert "(Part 2 of " in files[1].content
