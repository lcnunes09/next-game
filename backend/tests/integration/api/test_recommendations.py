"""
Integration tests for /api/recommendations/* endpoints.

Covers list/refresh/explanation flows, discover + wishlist + embedding stats,
explicit feedback filtering (dismiss), and Celery queue behaviour for discover refresh.
Unknown-user cases use `UNKNOWN_STEAM_ID` from `tests.conftest`.
"""
import json
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from httpx import AsyncClient
from datetime import datetime, timezone

from models import Recommendation, RecommendationFeedback, UserProfile
from llm.ollama_client import GroundedExplanation
import platforms
from services import sync_state

from tests.conftest import UNKNOWN_STEAM_ID, make_user, make_game, make_user_game, make_user_game_source, make_wishlist, make_recommendation_delivered, test_engine

import re

from sqlalchemy import event as sa_event


STEAM_ID = "76561198000000001"


class _QueryCounter:
    """Counts SELECT statements against a given table, executed on
    test_engine's shared connection, for the lifetime of a `with` block —
    a regression guard against N+1s: a batched lookup issues one SELECT
    regardless of how many rows it returns; a per-row loop issues one per
    row. Matches the table name as a whole identifier (`\bgames\b`), not a
    substring — plain substring matching also catches `user_games`,
    `game_reviews`, etc."""

    def __init__(self, table: str):
        self._pattern = re.compile(rf"\b{re.escape(table)}\b")
        self.count = 0

    def __enter__(self):
        def _before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
            lowered = statement.lower()
            if lowered.lstrip().startswith("select") and self._pattern.search(lowered):
                self.count += 1
        self._listener = _before_cursor_execute
        sa_event.listen(test_engine, "before_cursor_execute", self._listener)
        return self

    def __exit__(self, *exc):
        sa_event.remove(test_engine, "before_cursor_execute", self._listener)



def _grounded(text: str) -> GroundedExplanation:
    """Test helper: a trivially-grounded GroundedExplanation wrapping the
    given text, for mocking generate_grounded_explanation in tests that
    only care about the resulting explanation text."""
    return GroundedExplanation(text=text, grounding_score=1.0, sentences_total=0, sentences_dropped=0)


def _make_recommendation(db, user, game, score=0.85):
    rec = Recommendation(
        user_id=user.id,
        game_id=game.id,
        steam_appid=game.steam_appid,
        name=game.name,
        score=score,
        content_score=score,
        als_score=0.0,
        generated_at=datetime.now(timezone.utc),
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return rec


@pytest.mark.asyncio
class TestGetRecommendations:
    async def test_returns_empty_list_before_first_sync(self, client: AsyncClient, db):
        from models import User

        assert sync_state.get_by_identity(db, platforms.STEAM, UNKNOWN_STEAM_ID) is None
        response = await client.get(f"/api/recommendations")
        assert response.status_code == 200
        assert response.json() == []

    async def test_returns_empty_list_for_user_with_no_recs(self, client: AsyncClient, db):
        make_user(db)
        response = await client.get(f"/api/recommendations")
        assert response.status_code == 200
        assert response.json() == []

    async def test_returns_stored_recommendations(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570, name="Dota 2")
        _make_recommendation(db, user, game, score=0.9)
        response = await client.get(f"/api/recommendations")
        assert response.status_code == 200
        recs = response.json()
        assert len(recs) == 1
        assert recs[0]["steam_appid"] == 570
        assert recs[0]["score"] == pytest.approx(0.9, abs=0.001)

    async def test_returns_a_recommendation_with_no_steam_appid(self, client: AsyncClient, db):
        """Xbox/PSN games have no Steam appid at all. RecommendationRead used
        to require steam_appid as a non-optional int, so a recommendation for
        one of these games 500'd on serialization — the GET the frontend
        polls after every refresh, so this silently broke recommendations
        for any account with non-Steam games in its backlog."""
        user = make_user(db)
        game = make_game(db, steam_appid=None, name="An Xbox Exclusive")
        _make_recommendation(db, user, game, score=0.7)

        response = await client.get(f"/api/recommendations")

        assert response.status_code == 200
        recs = response.json()
        assert len(recs) == 1
        assert recs[0]["steam_appid"] is None
        assert recs[0]["name"] == "An Xbox Exclusive"

    async def test_recommendations_ordered_by_score_desc(self, client: AsyncClient, db):
        user = make_user(db)
        games_scores = [(100, 0.6), (200, 0.9), (300, 0.75)]
        for appid, score in games_scores:
            game = make_game(db, steam_appid=appid)
            _make_recommendation(db, user, game, score=score)
        response = await client.get(f"/api/recommendations")
        scores = [r["score"] for r in response.json()]
        assert scores == sorted(scores, reverse=True)

    async def test_limit_parameter_respected(self, client: AsyncClient, db):
        user = make_user(db)
        for i in range(10):
            game = make_game(db, steam_appid=1000 + i)
            _make_recommendation(db, user, game, score=round(0.5 + i * 0.04, 4))
        response = await client.get(f"/api/recommendations?limit=5")
        assert response.status_code == 200
        assert len(response.json()) <= 5

    async def test_reports_all_owned_platforms(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570, name="Owned On Two")
        ug = make_user_game(db, user, game, playtime_minutes=60)
        make_user_game_source(db, ug, "steam")
        make_user_game_source(db, ug, "xbox")
        _make_recommendation(db, user, game)

        response = await client.get(f"/api/recommendations")
        assert response.json()[0]["platforms"] == ["steam", "xbox"]

    async def test_reports_subscription_availability_for_an_owned_game(self, client: AsyncClient, db):
        from models import SubscriptionCatalogEntry
        import subscriptions

        user = make_user(db)
        game = make_game(db, steam_appid=570, name="Also On Game Pass")
        make_user_game(db, user, game, playtime_minutes=60)
        db.add(SubscriptionCatalogEntry(game_id=game.id, source=subscriptions.GAMEPASS_CONSOLE))
        db.commit()
        _make_recommendation(db, user, game)

        response = await client.get(f"/api/recommendations")
        assert response.json()[0]["subscription_sources"] == [subscriptions.GAMEPASS_CONSOLE]

    async def test_omits_subscription_sources_when_not_on_any_subscription(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570, name="Steam Only")
        make_user_game(db, user, game, playtime_minutes=60)
        _make_recommendation(db, user, game)

        response = await client.get(f"/api/recommendations")
        assert response.json()[0]["subscription_sources"] is None

    async def test_questionnaire_match_is_wired_into_strength_factors(self, client: AsyncClient, db):
        """calculate_strength_score used to be called with
        questionnaire_match=None (a TODO) for every recommendation — a
        completed questionnaire never affected the displayed "Preference
        Match" factor at all. It's now a real computed score whenever the
        user has a profile with responses."""
        user = make_user(db)
        game = make_game(db, steam_appid=570, name="Dota 2", genres=["Action"], themes=["Fantasy"])
        make_user_game(db, user, game, playtime_minutes=60)
        db.add(UserProfile(
            user_id=user.id,
            questionnaire_responses=json.dumps({
                "q5_genres": ["Action"],
                "q6_themes": ["Fantasy"],
            }),
        ))
        db.commit()
        _make_recommendation(db, user, game)

        response = await client.get(f"/api/recommendations")
        assert response.status_code == 200
        assert "Preference Match" in response.json()[0]["strength_factors"]

    async def test_questionnaire_match_is_zero_without_a_profile(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=571, name="No Profile Game")
        _make_recommendation(db, user, game)

        response = await client.get(f"/api/recommendations")
        assert response.json()[0]["strength_factors"]["Preference Match"] == "0%"

    async def test_exposes_novelty_and_quality_prior_scores(self, client: AsyncClient, db):
        """These were computed per-candidate and folded into `score` but
        never reached the persisted row or the API response at all —
        the display layer had no way to show what actually
        contributed to the ranking."""
        user = make_user(db)
        game = make_game(db, steam_appid=570, name="Scored Game")
        rec = _make_recommendation(db, user, game)
        rec.novelty_score = 0.42
        rec.quality_prior_score = 0.73
        db.commit()

        response = await client.get(f"/api/recommendations")
        assert response.json()[0]["novelty_score"] == 0.42
        assert response.json()[0]["quality_prior_score"] == 0.73

    async def test_returns_empty_platforms_when_no_source_evidence(self, client: AsyncClient, db):
        """A UserGame with no UserGameSource rows (e.g. created before that
        table existed) must not 500 — it just has nothing to show."""
        user = make_user(db)
        game = make_game(db, steam_appid=570, name="No Source Evidence")
        make_user_game(db, user, game, playtime_minutes=60)
        _make_recommendation(db, user, game)

        response = await client.get(f"/api/recommendations")
        assert response.json()[0]["platforms"] == []

    async def test_exposes_a_delivered_id_for_tracking(self, client: AsyncClient, db):
        """delivered_id is what the frontend reports view/interaction
        tracking events against — it didn't exist on this response at all
        before, so there was nothing to report against."""
        user = make_user(db)
        game = make_game(db, steam_appid=570, name="Trackable Game")
        _make_recommendation(db, user, game)

        response = await client.get(f"/api/recommendations")
        assert response.json()[0]["delivered_id"] is not None

    async def test_reuses_the_same_delivered_id_across_repeated_page_loads(self, client: AsyncClient, db):
        """The delivery-logging loop only inserts once per batch — repeated
        GETs of the same unchanged batch must keep returning the same
        delivered_id, not a fresh one each time. Needs a real
        generation_batch_id (unlike _make_recommendation's default None) —
        dedup only ever kicks in for an actual shared batch, by design."""
        import uuid as _uuid

        user = make_user(db)
        game = make_game(db, steam_appid=570, name="Same Delivery")
        rec = _make_recommendation(db, user, game)
        rec.generation_batch_id = str(_uuid.uuid4())
        db.commit()

        first = (await client.get(f"/api/recommendations")).json()[0]["delivered_id"]
        second = (await client.get(f"/api/recommendations")).json()[0]["delivered_id"]
        assert first == second


@pytest.mark.asyncio
class TestDiscoverRecommendations:
    async def test_discover_returns_200_empty_when_no_seeds(self, client: AsyncClient, db):
        from models import User

        assert sync_state.get_by_identity(db, platforms.STEAM, UNKNOWN_STEAM_ID) is None
        with patch("recommender.hybrid.generate_discover_recommendations", return_value=[]):
            response = await client.get(f"/api/recommendations/discover")
        assert response.status_code == 200
        assert response.json() == []

    async def test_discover_returns_200_and_list(self, client: AsyncClient, db):
        user = make_user(db)
        seed = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed, playtime_minutes=60)
        catalog = make_game(db, steam_appid=None, igdb_id=100, name="Catalog Game", genres=["Action"], igdb_rating=80.0)
        with patch("recommender.hybrid.generate_discover_recommendations", return_value=[
            {"game_id": catalog.id, "steam_appid": None, "name": catalog.name, "header_image": None, "score": 0.85, "als_score": 0.0, "content_score": 0.85}
        ]):
            response = await client.get(f"/api/recommendations/discover?limit=10")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        if data:
            assert "game_id" in data[0] and "score" in data[0]
            assert data[0].get("steam_appid") is None

    async def test_discover_reports_which_subscription_grants_a_game(self, client: AsyncClient, db):
        from models import SubscriptionCatalogEntry
        import subscriptions

        user = make_user(db)
        seed = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed, playtime_minutes=60)
        gp_game = make_game(db, steam_appid=None, igdb_id=100, name="On Game Pass", genres=["Action"])
        db.add(SubscriptionCatalogEntry(game_id=gp_game.id, source=subscriptions.GAMEPASS_CONSOLE))
        db.commit()

        with patch("recommender.hybrid.generate_discover_recommendations", return_value=[
            {"game_id": gp_game.id, "steam_appid": None, "name": gp_game.name, "header_image": None,
             "score": 0.7, "als_score": 0.0, "content_score": 0.7}
        ]):
            response = await client.get(f"/api/recommendations/discover?limit=10")

        data = response.json()
        assert data[0]["subscription_sources"] == [subscriptions.GAMEPASS_CONSOLE]

    async def test_discover_omits_subscription_sources_for_a_plain_catalog_game(self, client: AsyncClient, db):
        user = make_user(db)
        seed = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed, playtime_minutes=60)
        catalog = make_game(db, steam_appid=None, igdb_id=101, name="Not On Any Subscription", genres=["Action"])

        with patch("recommender.hybrid.generate_discover_recommendations", return_value=[
            {"game_id": catalog.id, "steam_appid": None, "name": catalog.name, "header_image": None,
             "score": 0.6, "als_score": 0.0, "content_score": 0.6}
        ]):
            response = await client.get(f"/api/recommendations/discover?limit=10")

        data = response.json()
        assert data[0]["subscription_sources"] is None

    async def test_discover_does_not_leak_another_users_ps_plus_entry(self, client: AsyncClient, db):
        from models import SubscriptionCatalogEntry
        import subscriptions

        user = make_user(db)
        other_user = make_user(db, steam_id="99999999", name="Someone Else")
        seed = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed, playtime_minutes=60)
        game = make_game(db, steam_appid=None, igdb_id=102, name="Someone Else's PS Plus Game", genres=["Action"])
        db.add(SubscriptionCatalogEntry(game_id=game.id, source=subscriptions.PS_PLUS, user_id=other_user.id))
        db.commit()

        with patch("recommender.hybrid.generate_discover_recommendations", return_value=[
            {"game_id": game.id, "steam_appid": None, "name": game.name, "header_image": None,
             "score": 0.6, "als_score": 0.0, "content_score": 0.6}
        ]):
            response = await client.get(f"/api/recommendations/discover?limit=10")

        data = response.json()
        assert data[0]["subscription_sources"] is None

    async def test_discover_exposes_a_delivered_id_for_tracking(self, client: AsyncClient, db):
        """Discover recs are live, not persisted — they had no
        RecommendationDelivered logging at all before, so there was no
        delivered_id to report tracking events against."""
        user = make_user(db)
        seed = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed, playtime_minutes=60)
        catalog = make_game(db, steam_appid=None, igdb_id=100, name="Catalog Game", genres=["Action"])

        with patch("recommender.hybrid.generate_discover_recommendations", return_value=[
            {"game_id": catalog.id, "steam_appid": None, "name": catalog.name, "header_image": None,
             "score": 0.85, "als_score": 0.0, "content_score": 0.85}
        ]):
            response = await client.get(f"/api/recommendations/discover?limit=10")

        assert response.json()[0]["delivered_id"] is not None

    async def test_discover_logs_a_fresh_delivered_id_on_each_call(self, client: AsyncClient, db):
        """Unlike the persisted library batch, discover has no stable batch
        identity to dedupe against — every live call is a genuinely fresh
        delivery and gets its own delivered_id."""
        user = make_user(db)
        seed = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed, playtime_minutes=60)
        catalog = make_game(db, steam_appid=None, igdb_id=100, name="Catalog Game", genres=["Action"])
        candidate = {
            "game_id": catalog.id, "steam_appid": None, "name": catalog.name, "header_image": None,
            "score": 0.85, "als_score": 0.0, "content_score": 0.85,
        }

        with patch("recommender.hybrid.generate_discover_recommendations", return_value=[dict(candidate)]):
            first = (await client.get(f"/api/recommendations/discover?limit=10")).json()[0]["delivered_id"]
        with patch("recommender.hybrid.generate_discover_recommendations", return_value=[dict(candidate)]):
            second = (await client.get(f"/api/recommendations/discover?limit=10")).json()[0]["delivered_id"]

        assert first != second

    async def test_discover_looks_up_games_in_one_batch_not_per_row(self, client: AsyncClient, db):
        """Regression guard: the per-row loop building the response used to
        run one `Game` SELECT per recommended game. Three candidates prove
        the difference a single one couldn't — batched is 1 query (+1 for
        the separate Steam-tags lazy-load step, unrelated to this fix);
        a reintroduced per-row loop would be 3 (+1)."""
        user = make_user(db)
        seed = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed, playtime_minutes=60)
        games = [
            make_game(db, steam_appid=None, igdb_id=200 + i, name=f"Catalog Game {i}", genres=["Action"])
            for i in range(3)
        ]
        candidates = [
            {"game_id": g.id, "steam_appid": None, "name": g.name, "header_image": None,
             "score": 0.8, "als_score": 0.0, "content_score": 0.8}
            for g in games
        ]

        with patch("recommender.hybrid.generate_discover_recommendations", return_value=candidates):
            with _QueryCounter("games") as counter:
                response = await client.get(f"/api/recommendations/discover?limit=10")

        assert response.status_code == 200
        assert len(response.json()) == 3
        assert counter.count <= 2, f"expected a batched lookup (<=2 SELECTs on games), got {counter.count}"


@pytest.mark.asyncio
class TestNewReleasesRecommendations:
    async def test_new_releases_returns_200_empty_when_no_seeds(self, client: AsyncClient, db):
        with patch("recommender.hybrid.generate_new_releases_recommendations", return_value=[]):
            response = await client.get(f"/api/recommendations/new-releases")
        assert response.status_code == 200
        assert response.json() == []

    async def test_new_releases_returns_200_and_list(self, client: AsyncClient, db):
        user = make_user(db)
        seed = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed, playtime_minutes=60)
        new_game = make_game(db, steam_appid=None, igdb_id=100, name="Fresh Release", genres=["Action"])
        with patch("recommender.hybrid.generate_new_releases_recommendations", return_value=[
            {"game_id": new_game.id, "steam_appid": None, "name": new_game.name, "header_image": None,
             "score": 0.7, "als_score": 0.0, "content_score": 0.7}
        ]):
            response = await client.get(f"/api/recommendations/new-releases?limit=10")
        assert response.status_code == 200
        data = response.json()
        assert data[0]["game_id"] == new_game.id

    async def test_new_releases_exposes_a_delivered_id_for_tracking(self, client: AsyncClient, db):
        """Same requirement as discover: DiscoverCard reads delivered_id
        unconditionally, and _repeat_delivery_penalties needs delivered rows
        to rotate the lane at all — without this the lane would look frozen
        day to day."""
        user = make_user(db)
        seed = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed, playtime_minutes=60)
        new_game = make_game(db, steam_appid=None, igdb_id=100, name="Fresh Release", genres=["Action"])

        with patch("recommender.hybrid.generate_new_releases_recommendations", return_value=[
            {"game_id": new_game.id, "steam_appid": None, "name": new_game.name, "header_image": None,
             "score": 0.7, "als_score": 0.0, "content_score": 0.7}
        ]):
            response = await client.get(f"/api/recommendations/new-releases?limit=10")

        assert response.json()[0]["delivered_id"] is not None

    async def test_new_releases_looks_up_games_in_one_batch_not_per_row(self, client: AsyncClient, db):
        """Regression guard, mirrors discover's own — new-releases has no
        Steam-tags lazy-load step, so a batched lookup here is exactly 1
        SELECT on games regardless of candidate count; a reintroduced
        per-row loop would be 3 for these 3 candidates."""
        user = make_user(db)
        seed = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed, playtime_minutes=60)
        games = [
            make_game(db, steam_appid=None, igdb_id=300 + i, name=f"Fresh Release {i}", genres=["Action"])
            for i in range(3)
        ]
        candidates = [
            {"game_id": g.id, "steam_appid": None, "name": g.name, "header_image": None,
             "score": 0.7, "als_score": 0.0, "content_score": 0.7}
            for g in games
        ]

        with patch("recommender.hybrid.generate_new_releases_recommendations", return_value=candidates):
            with _QueryCounter("games") as counter:
                response = await client.get(f"/api/recommendations/new-releases?limit=10")

        assert response.status_code == 200
        assert len(response.json()) == 3
        assert counter.count == 1, f"expected exactly 1 batched SELECT on games, got {counter.count}"

    async def test_new_releases_logs_a_fresh_delivered_id_on_each_call(self, client: AsyncClient, db):
        user = make_user(db)
        seed = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed, playtime_minutes=60)
        new_game = make_game(db, steam_appid=None, igdb_id=100, name="Fresh Release", genres=["Action"])
        candidate = {
            "game_id": new_game.id, "steam_appid": None, "name": new_game.name, "header_image": None,
            "score": 0.7, "als_score": 0.0, "content_score": 0.7,
        }

        with patch("recommender.hybrid.generate_new_releases_recommendations", return_value=[dict(candidate)]):
            first = (await client.get(f"/api/recommendations/new-releases?limit=10")).json()[0]["delivered_id"]
        with patch("recommender.hybrid.generate_new_releases_recommendations", return_value=[dict(candidate)]):
            second = (await client.get(f"/api/recommendations/new-releases?limit=10")).json()[0]["delivered_id"]

        assert first != second

    async def test_new_releases_reports_subscription_source(self, client: AsyncClient, db):
        from models import SubscriptionCatalogEntry
        import subscriptions

        user = make_user(db)
        seed = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed, playtime_minutes=60)
        gp_game = make_game(db, steam_appid=None, igdb_id=100, name="On Game Pass, Also New", genres=["Action"])
        db.add(SubscriptionCatalogEntry(game_id=gp_game.id, source=subscriptions.GAMEPASS_CONSOLE))
        db.commit()

        with patch("recommender.hybrid.generate_new_releases_recommendations", return_value=[
            {"game_id": gp_game.id, "steam_appid": None, "name": gp_game.name, "header_image": None,
             "score": 0.7, "als_score": 0.0, "content_score": 0.7}
        ]):
            response = await client.get(f"/api/recommendations/new-releases?limit=10")

        assert response.json()[0]["subscription_sources"] == [subscriptions.GAMEPASS_CONSOLE]


class TestUpcomingReleasesRecommendations:
    """Mirrors TestNewReleasesRecommendations closely — the one real
    difference is the RecommendationDelivered context stamped on each row
    (see UPCOMING_RELEASES_DELIVERY_CONTEXT)."""

    async def test_upcoming_releases_returns_200_empty_when_no_seeds(self, client: AsyncClient, db):
        with patch("recommender.hybrid.generate_upcoming_releases_recommendations", return_value=[]):
            response = await client.get(f"/api/recommendations/upcoming-releases")
        assert response.status_code == 200
        assert response.json() == []

    async def test_upcoming_releases_returns_200_and_list(self, client: AsyncClient, db):
        user = make_user(db)
        seed = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed, playtime_minutes=60)
        upcoming_game = make_game(db, steam_appid=None, igdb_id=100, name="Not Out Yet", genres=["Action"])
        with patch("recommender.hybrid.generate_upcoming_releases_recommendations", return_value=[
            {"game_id": upcoming_game.id, "steam_appid": None, "name": upcoming_game.name, "header_image": None,
             "score": 0.7, "als_score": 0.0, "content_score": 0.7}
        ]):
            response = await client.get(f"/api/recommendations/upcoming-releases?limit=10")
        assert response.status_code == 200
        data = response.json()
        assert data[0]["game_id"] == upcoming_game.id

    async def test_upcoming_releases_exposes_a_delivered_id_for_tracking(self, client: AsyncClient, db):
        user = make_user(db)
        seed = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed, playtime_minutes=60)
        upcoming_game = make_game(db, steam_appid=None, igdb_id=100, name="Not Out Yet", genres=["Action"])

        with patch("recommender.hybrid.generate_upcoming_releases_recommendations", return_value=[
            {"game_id": upcoming_game.id, "steam_appid": None, "name": upcoming_game.name, "header_image": None,
             "score": 0.7, "als_score": 0.0, "content_score": 0.7}
        ]):
            response = await client.get(f"/api/recommendations/upcoming-releases?limit=10")

        assert response.json()[0]["delivered_id"] is not None

    async def test_upcoming_releases_stamps_its_own_delivered_context(self, client: AsyncClient, db):
        """The one real code difference from new-releases' delivery
        logging — keeps this lane's rotation isolated from Discover/
        New-Releases' shared, un-contextualized stream."""
        from models import RecommendationDelivered
        from recommender.hybrid import UPCOMING_RELEASES_DELIVERY_CONTEXT

        user = make_user(db)
        seed = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed, playtime_minutes=60)
        upcoming_game = make_game(db, steam_appid=None, igdb_id=100, name="Not Out Yet", genres=["Action"])

        with patch("recommender.hybrid.generate_upcoming_releases_recommendations", return_value=[
            {"game_id": upcoming_game.id, "steam_appid": None, "name": upcoming_game.name, "header_image": None,
             "score": 0.7, "als_score": 0.0, "content_score": 0.7}
        ]):
            await client.get(f"/api/recommendations/upcoming-releases?limit=10")

        row = db.query(RecommendationDelivered).filter(
            RecommendationDelivered.user_id == user.id,
            RecommendationDelivered.game_id == upcoming_game.id,
        ).first()
        assert row is not None
        assert row.context == UPCOMING_RELEASES_DELIVERY_CONTEXT

    async def test_upcoming_releases_looks_up_games_in_one_batch_not_per_row(self, client: AsyncClient, db):
        user = make_user(db)
        seed = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed, playtime_minutes=60)
        games = [
            make_game(db, steam_appid=None, igdb_id=300 + i, name=f"Not Out Yet {i}", genres=["Action"])
            for i in range(3)
        ]
        candidates = [
            {"game_id": g.id, "steam_appid": None, "name": g.name, "header_image": None,
             "score": 0.7, "als_score": 0.0, "content_score": 0.7}
            for g in games
        ]

        with patch("recommender.hybrid.generate_upcoming_releases_recommendations", return_value=candidates):
            with _QueryCounter("games") as counter:
                response = await client.get(f"/api/recommendations/upcoming-releases?limit=10")

        assert response.status_code == 200
        assert len(response.json()) == 3
        assert counter.count == 1, f"expected exactly 1 batched SELECT on games, got {counter.count}"


@pytest.mark.asyncio
class TestDiscoverAndNewReleasesCaching:
    """Discover/New-Releases run the full hybrid pipeline uncached on every
    GET (~10-11s live) — same Redis-backed per-user cache pattern already
    shipped for Continue Playing (see TestContinuePlaying's own caching
    tests). See specs/enhanced-recommendations.md Phase 8."""

    def _fake_redis(self):
        import fakeredis

        return fakeredis.FakeRedis(decode_responses=True)

    def _seed_discoverable_game(self, db):
        user = make_user(db)
        seed = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed, playtime_minutes=60)
        catalog = make_game(db, steam_appid=None, igdb_id=100, name="Cacheable Game", genres=["Action"])
        candidate = {
            "game_id": catalog.id, "steam_appid": None, "name": catalog.name, "header_image": None,
            "score": 0.85, "als_score": 0.0, "content_score": 0.85,
        }
        return user, catalog, candidate

    async def test_discover_second_call_with_same_limit_is_served_from_cache(self, client: AsyncClient, db):
        user, catalog, candidate = self._seed_discoverable_game(db)

        with (
            patch("api.recommendations._discover_redis", return_value=self._fake_redis()),
            patch("recommender.hybrid.generate_discover_recommendations", return_value=[dict(candidate)]) as mock_gen,
        ):
            first = (await client.get(f"/api/recommendations/discover?limit=10")).json()
            second = (await client.get(f"/api/recommendations/discover?limit=10")).json()

        assert second == first
        mock_gen.assert_called_once()

    async def test_discover_a_different_limit_is_a_cache_miss(self, client: AsyncClient, db):
        _, _, candidate = self._seed_discoverable_game(db)

        with (
            patch("api.recommendations._discover_redis", return_value=self._fake_redis()),
            patch("recommender.hybrid.generate_discover_recommendations", return_value=[dict(candidate)]) as mock_gen,
        ):
            await client.get(f"/api/recommendations/discover?limit=10")
            await client.get(f"/api/recommendations/discover?limit=20")

        assert mock_gen.call_count == 2

    async def test_discover_a_redis_read_error_falls_through_to_a_live_response(self, client: AsyncClient, db):
        _, _, candidate = self._seed_discoverable_game(db)

        fake = self._fake_redis()
        with (
            patch.object(fake, "get", side_effect=Exception("boom")),
            patch("api.recommendations._discover_redis", return_value=fake),
            patch("recommender.hybrid.generate_discover_recommendations", return_value=[dict(candidate)]),
        ):
            response = await client.get(f"/api/recommendations/discover?limit=10")

        assert response.status_code == 200
        assert response.json()[0]["game_id"] == candidate["game_id"]

    async def test_discover_a_redis_write_error_still_returns_a_live_response(self, client: AsyncClient, db):
        _, _, candidate = self._seed_discoverable_game(db)

        fake = self._fake_redis()
        with (
            patch.object(fake, "setex", side_effect=Exception("boom")),
            patch("api.recommendations._discover_redis", return_value=fake),
            patch("recommender.hybrid.generate_discover_recommendations", return_value=[dict(candidate)]),
        ):
            response = await client.get(f"/api/recommendations/discover?limit=10")

        assert response.status_code == 200
        assert response.json()[0]["game_id"] == candidate["game_id"]

    async def test_new_releases_second_call_with_same_limit_is_served_from_cache(self, client: AsyncClient, db):
        user = make_user(db)
        seed = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed, playtime_minutes=60)
        new_game = make_game(db, steam_appid=None, igdb_id=100, name="Fresh Release", genres=["Action"])
        candidate = {
            "game_id": new_game.id, "steam_appid": None, "name": new_game.name, "header_image": None,
            "score": 0.7, "als_score": 0.0, "content_score": 0.7,
        }

        with (
            patch("api.recommendations._new_releases_redis", return_value=self._fake_redis()),
            patch("recommender.hybrid.generate_new_releases_recommendations", return_value=[dict(candidate)]) as mock_gen,
        ):
            first = (await client.get(f"/api/recommendations/new-releases?limit=10")).json()
            second = (await client.get(f"/api/recommendations/new-releases?limit=10")).json()

        assert second == first
        mock_gen.assert_called_once()

    async def test_discover_and_new_releases_caches_are_independent(self, client: AsyncClient, db):
        """Same user, same limit — a warm Discover cache must not serve a
        Discover response out of the New Releases endpoint or vice versa."""
        user = make_user(db)
        seed = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed, playtime_minutes=60)
        discover_game = make_game(db, steam_appid=None, igdb_id=100, name="Discover Pick", genres=["Action"])
        new_game = make_game(db, steam_appid=None, igdb_id=101, name="New Release Pick", genres=["Action"])

        with (
            patch("api.recommendations._discover_redis", return_value=self._fake_redis()),
            patch("api.recommendations._new_releases_redis", return_value=self._fake_redis()),
            patch("recommender.hybrid.generate_discover_recommendations", return_value=[
                {"game_id": discover_game.id, "steam_appid": None, "name": discover_game.name,
                 "header_image": None, "score": 0.85, "als_score": 0.0, "content_score": 0.85},
            ]),
            patch("recommender.hybrid.generate_new_releases_recommendations", return_value=[
                {"game_id": new_game.id, "steam_appid": None, "name": new_game.name,
                 "header_image": None, "score": 0.7, "als_score": 0.0, "content_score": 0.7},
            ]),
        ):
            discover_resp = (await client.get(f"/api/recommendations/discover?limit=10")).json()
            new_releases_resp = (await client.get(f"/api/recommendations/new-releases?limit=10")).json()

        assert discover_resp[0]["game_id"] == discover_game.id
        assert new_releases_resp[0]["game_id"] == new_game.id

    async def test_dislike_feedback_invalidates_the_discover_cache(self, client: AsyncClient, db):
        user, catalog, candidate = self._seed_discoverable_game(db)
        fake = self._fake_redis()

        with (
            patch("api.recommendations._discover_redis", return_value=fake),
            patch("recommender.hybrid.generate_discover_recommendations", return_value=[dict(candidate)]) as mock_gen,
        ):
            await client.get(f"/api/recommendations/discover?limit=10")
            feedback_resp = await client.post(
                "/api/recommendations/feedback",
                json={"game_id": catalog.id, "feedback_type": "dislike"},
            )
            assert feedback_resp.status_code in (200, 201)
            await client.get(f"/api/recommendations/discover?limit=10")

        assert mock_gen.call_count == 2

    async def test_status_patch_invalidates_the_discover_cache(self, client: AsyncClient, db):
        user, catalog, candidate = self._seed_discoverable_game(db)
        make_user_game(db, user, catalog, status="backlog")
        fake = self._fake_redis()

        with (
            patch("api.recommendations._discover_redis", return_value=fake),
            patch("recommender.hybrid.generate_discover_recommendations", return_value=[dict(candidate)]) as mock_gen,
        ):
            await client.get(f"/api/recommendations/discover?limit=10")
            patched = await client.patch(f"/api/library/game/{catalog.id}", json={"hidden": True})
            assert patched.status_code == 200
            await client.get(f"/api/recommendations/discover?limit=10")

        assert mock_gen.call_count == 2

    async def test_profile_update_invalidates_the_discover_cache(self, client: AsyncClient, db):
        _, _, candidate = self._seed_discoverable_game(db)
        fake = self._fake_redis()

        with (
            patch("api.recommendations._discover_redis", return_value=fake),
            patch("recommender.hybrid.generate_discover_recommendations", return_value=[dict(candidate)]) as mock_gen,
        ):
            await client.get(f"/api/recommendations/discover?limit=10")
            profile_resp = await client.patch("/api/profile", json={"taste_description": "cozy farming sims"})
            assert profile_resp.status_code == 200
            await client.get(f"/api/recommendations/discover?limit=10")

        assert mock_gen.call_count == 2

    async def test_upcoming_releases_second_call_with_same_limit_is_served_from_cache(self, client: AsyncClient, db):
        user, catalog, candidate = self._seed_discoverable_game(db)

        with (
            patch("api.recommendations._upcoming_releases_redis", return_value=self._fake_redis()),
            patch("recommender.hybrid.generate_upcoming_releases_recommendations", return_value=[dict(candidate)]) as mock_gen,
        ):
            first = (await client.get(f"/api/recommendations/upcoming-releases?limit=10")).json()
            second = (await client.get(f"/api/recommendations/upcoming-releases?limit=10")).json()

        assert second == first
        mock_gen.assert_called_once()

    async def test_profile_update_invalidates_the_upcoming_releases_cache(self, client: AsyncClient, db):
        """invalidate_discover_batches now clears all three prefixes
        (discover, new-releases, upcoming-releases) from one call site —
        confirms upcoming-releases genuinely participates, not just the
        two lanes with existing coverage."""
        user, catalog, candidate = self._seed_discoverable_game(db)
        fake = self._fake_redis()

        with (
            patch("api.recommendations._upcoming_releases_redis", return_value=fake),
            patch("recommender.hybrid.generate_upcoming_releases_recommendations", return_value=[dict(candidate)]) as mock_gen,
        ):
            await client.get(f"/api/recommendations/upcoming-releases?limit=10")
            profile_resp = await client.patch("/api/profile", json={"taste_description": "cozy farming sims"})
            assert profile_resp.status_code == 200
            await client.get(f"/api/recommendations/upcoming-releases?limit=10")

        assert mock_gen.call_count == 2

    async def test_upcoming_releases_cache_is_independent_of_discover_and_new_releases(self, client: AsyncClient, db):
        user = make_user(db)
        seed = make_game(db, steam_appid=1, genres=["Action"])
        make_user_game(db, user, seed, playtime_minutes=60)
        discover_game = make_game(db, steam_appid=None, igdb_id=100, name="Discover Pick", genres=["Action"])
        upcoming_game = make_game(db, steam_appid=None, igdb_id=101, name="Upcoming Pick", genres=["Action"])

        with (
            patch("api.recommendations._discover_redis", return_value=self._fake_redis()),
            patch("api.recommendations._upcoming_releases_redis", return_value=self._fake_redis()),
            patch("recommender.hybrid.generate_discover_recommendations", return_value=[
                {"game_id": discover_game.id, "steam_appid": None, "name": discover_game.name,
                 "header_image": None, "score": 0.85, "als_score": 0.0, "content_score": 0.85},
            ]),
            patch("recommender.hybrid.generate_upcoming_releases_recommendations", return_value=[
                {"game_id": upcoming_game.id, "steam_appid": None, "name": upcoming_game.name,
                 "header_image": None, "score": 0.7, "als_score": 0.0, "content_score": 0.7},
            ]),
        ):
            discover_resp = (await client.get(f"/api/recommendations/discover?limit=10")).json()
            upcoming_resp = (await client.get(f"/api/recommendations/upcoming-releases?limit=10")).json()

        assert discover_resp[0]["game_id"] == discover_game.id
        assert upcoming_resp[0]["game_id"] == upcoming_game.id


@pytest.mark.asyncio
class TestWishlist:
    async def test_wishlist_empty_by_default(self, client: AsyncClient, db):
        make_user(db)
        response = await client.get(f"/api/recommendations/discover/wishlist")
        assert response.status_code == 200
        assert response.json() == []

    async def test_add_and_remove_from_wishlist(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Wishlist Game")
        response_add = await client.post(f"/api/recommendations/discover/wishlist/{game.id}")
        assert response_add.status_code == 200
        assert response_add.json()["status"] in ("added", "already_in_wishlist")
        response_list = await client.get(f"/api/recommendations/discover/wishlist")
        assert response_list.status_code == 200
        assert len(response_list.json()) == 1
        row = response_list.json()[0]
        assert row["game_id"] == game.id
        assert "game" in row and row["game"]["name"] == "Wishlist Game"
        assert "score" in row and "content_score" in row
        response_remove = await client.delete(f"/api/recommendations/discover/wishlist/{game.id}")
        assert response_remove.status_code == 200
        assert (await client.get(f"/api/recommendations/discover/wishlist")).json() == []

    async def test_add_to_wishlist_404_for_unknown_game(self, client: AsyncClient, db):
        make_user(db)
        response = await client.post(f"/api/recommendations/discover/wishlist/99999")
        assert response.status_code == 404
        assert response.json()["detail"] == "Game not found"

    async def test_wishlist_row_reports_no_intended_platform_by_default(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Undecided Game")
        make_wishlist(db, user, game)
        response = await client.get(f"/api/recommendations/discover/wishlist")
        assert response.json()[0]["intended_platform"] is None

    async def test_set_wishlist_platform(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=100, name="PS5 Game")
        make_wishlist(db, user, game)

        response = await client.patch(
            f"/api/recommendations/discover/wishlist/{game.id}/platform",
            json={"platform": platforms.PS5},
        )
        assert response.status_code == 200
        assert response.json() == {"game_id": game.id, "intended_platform": platforms.PS5}

        listed = await client.get(f"/api/recommendations/discover/wishlist")
        assert listed.json()[0]["intended_platform"] == platforms.PS5

    async def test_clear_wishlist_platform_back_to_not_set(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Reconsidering")
        make_wishlist(db, user, game, intended_platform=platforms.STEAM)

        response = await client.patch(
            f"/api/recommendations/discover/wishlist/{game.id}/platform",
            json={"platform": None},
        )
        assert response.status_code == 200
        assert response.json()["intended_platform"] is None

        listed = await client.get(f"/api/recommendations/discover/wishlist")
        assert listed.json()[0]["intended_platform"] is None

    async def test_set_wishlist_platform_rejects_generic_playstation(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=100)
        make_wishlist(db, user, game)

        response = await client.patch(
            f"/api/recommendations/discover/wishlist/{game.id}/platform",
            json={"platform": platforms.PLAYSTATION},
        )
        assert response.status_code == 400

    async def test_set_wishlist_platform_rejects_invalid_value(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=100)
        make_wishlist(db, user, game)

        response = await client.patch(
            f"/api/recommendations/discover/wishlist/{game.id}/platform",
            json={"platform": "nintendo"},
        )
        assert response.status_code == 400

    async def test_set_wishlist_platform_404_when_not_in_wishlist(self, client: AsyncClient, db):
        make_user(db)
        game = make_game(db, steam_appid=100)
        response = await client.patch(
            f"/api/recommendations/discover/wishlist/{game.id}/platform",
            json={"platform": platforms.STEAM},
        )
        assert response.status_code == 404


@pytest.mark.asyncio
class TestContinuePlaying:
    async def test_empty_when_no_stale_playing_games(self, client: AsyncClient, db):
        make_user(db)
        response = await client.get(f"/api/recommendations/continue-playing")
        assert response.status_code == 200
        assert response.json() == []

    async def test_returns_a_stale_playing_game(self, client: AsyncClient, db):
        from datetime import timedelta

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Clair Obscur: Expedition 33")
        ug = make_user_game(db, user, game, playtime_minutes=1200, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=90)
        db.commit()

        response = await client.get(f"/api/recommendations/continue-playing")
        assert response.status_code == 200
        recs = response.json()
        assert len(recs) == 1
        assert recs[0]["game_id"] == game.id
        assert recs[0]["days_since_played"] == 90
        assert recs[0]["playtime_minutes"] == 1200
        assert recs[0]["game"]["name"] == "Clair Obscur: Expedition 33"

    async def test_limit_parameter_respected(self, client: AsyncClient, db):
        from datetime import timedelta

        user = make_user(db)
        for i in range(5):
            g = make_game(db, steam_appid=100 + i)
            ug = make_user_game(db, user, g, playtime_minutes=300, status="playing")
            ug.last_played = datetime.now(timezone.utc) - timedelta(days=60)
        db.commit()

        response = await client.get(f"/api/recommendations/continue-playing?limit=2")
        assert response.status_code == 200
        assert len(response.json()) == 2

    async def test_reports_all_owned_platforms(self, client: AsyncClient, db):
        from datetime import timedelta

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Owned On Two")
        ug = make_user_game(db, user, game, playtime_minutes=300, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=60)
        db.commit()
        make_user_game_source(db, ug, "steam")
        make_user_game_source(db, ug, "playstation")

        response = await client.get(f"/api/recommendations/continue-playing")
        assert response.json()[0]["platforms"] == ["playstation", "steam"]

    async def test_reports_subscription_availability(self, client: AsyncClient, db):
        from datetime import timedelta
        from models import SubscriptionCatalogEntry
        import subscriptions

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Also On PS Plus")
        ug = make_user_game(db, user, game, playtime_minutes=300, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=60)
        db.add(SubscriptionCatalogEntry(game_id=game.id, source=subscriptions.PS_PLUS))
        db.commit()

        response = await client.get(f"/api/recommendations/continue-playing")
        assert response.json()[0]["subscription_sources"] == [subscriptions.PS_PLUS]

    async def test_serializes_status_and_completion_fields(self, client: AsyncClient, db):
        """Pydantic v2's extra="ignore" means a schema field the recommender
        dict computes but the response model never declares fails silently,
        not loudly — this asserts the fields actually reach the wire, not
        just the internal dict."""
        from datetime import timedelta

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Indiana Jones and the Great Circle")
        ug = make_user_game(db, user, game, playtime_minutes=600, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=510)
        ug.achievement_count = 51
        ug.achievement_unlocked = 47
        db.commit()

        response = await client.get(f"/api/recommendations/continue-playing")
        assert response.status_code == 200
        item = response.json()[0]
        assert item["status"] == "playing"
        assert item["achievement_unlocked"] == 47
        assert item["achievement_count"] == 51
        assert item["completion_percent"] == 92
        assert item["completion_kind"] == "achievements"
        assert item["completion_tier"] == "edge_of_done"
        assert item["has_dlc"] is False

    async def test_serializes_paused_status(self, client: AsyncClient, db):
        from datetime import timedelta

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Paused Game")
        ug = make_user_game(db, user, game, playtime_minutes=300, status="paused")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=60)
        db.commit()

        response = await client.get(f"/api/recommendations/continue-playing")
        assert response.json()[0]["status"] == "paused"

    async def test_serializes_has_dlc(self, client: AsyncClient, db):
        from datetime import timedelta

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Has DLC", igdb_dlc_ids=[111, 222])
        ug = make_user_game(db, user, game, playtime_minutes=300, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=60)
        db.commit()

        response = await client.get(f"/api/recommendations/continue-playing")
        assert response.json()[0]["has_dlc"] is True

    # ── See specs/enhanced-recommendations.md Phase 7 Round 3: per-lane
    # delivery logging + ranking fields ───────────────────────────────

    async def test_logs_delivered_rows_with_lane_context_and_returns_delivered_id(self, client: AsyncClient, db):
        from datetime import timedelta
        from models import RecommendationDelivered

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Rotates")
        ug = make_user_game(db, user, game, playtime_minutes=300, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=60)
        db.commit()

        response = await client.get(f"/api/recommendations/continue-playing")
        item = response.json()[0]
        rows = db.query(RecommendationDelivered).filter(RecommendationDelivered.user_id == user.id).all()
        assert len(rows) == 1
        assert rows[0].context == "continue_playing"
        assert rows[0].game_id == game.id
        assert item["delivered_id"] == rows[0].id

    async def test_each_call_mints_its_own_batch(self, client: AsyncClient, db):
        from datetime import timedelta
        from models import RecommendationDelivered

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Rotates")
        ug = make_user_game(db, user, game, playtime_minutes=300, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=60)
        db.commit()

        await client.get(f"/api/recommendations/continue-playing")
        await client.get(f"/api/recommendations/continue-playing")
        batch_ids = {
            row[0] for row in db.query(RecommendationDelivered.recommendation_batch_id)
            .filter(RecommendationDelivered.user_id == user.id).all()
        }
        assert len(batch_ids) == 2

    async def test_serializes_ranking_terms_and_barely_started(self, client: AsyncClient, db):
        from datetime import timedelta

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Barely Opened")
        ug = make_user_game(db, user, game, playtime_minutes=30, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=60)
        db.commit()

        response = await client.get(f"/api/recommendations/continue-playing")
        item = response.json()[0]
        assert item["barely_started"] is True
        assert "investment_score" in item
        assert "quality_score" in item

    async def test_serializes_reason_chips_from_the_same_reasons_the_nudge_uses(self, client: AsyncClient, db):
        from datetime import timedelta

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Indiana Jones and the Great Circle", igdb_rating=88.0)
        ug = make_user_game(db, user, game, playtime_minutes=3540, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=510)
        ug.achievement_count = 55
        ug.achievement_unlocked = 45
        db.commit()
        # make_game's default rating count is None — set one above the floor.
        game.igdb_rating_count = 216
        db.commit()

        response = await client.get(f"/api/recommendations/continue-playing")
        item = response.json()[0]
        assert "88/100" in item["reason_chips"]
        # Never an achievement chip — 81% of achievements is not "81% of the game".
        assert not any("done" in chip or "achievement" in chip.lower() for chip in item["reason_chips"])
        assert len(item["reason_chips"]) <= 3

    # ── A stable batch: rotates on Refresh, not on coming back to the tab ─

    def _fake_redis(self):
        import fakeredis

        return fakeredis.FakeRedis(decode_responses=True)

    async def test_coming_back_returns_the_same_batch_without_a_new_delivery(self, client: AsyncClient, db):
        from datetime import timedelta
        from models import RecommendationDelivered

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Stable")
        ug = make_user_game(db, user, game, playtime_minutes=300, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=60)
        db.commit()

        with patch("api.recommendations._continue_playing_redis", return_value=self._fake_redis()):
            first = (await client.get(f"/api/recommendations/continue-playing")).json()
            second = (await client.get(f"/api/recommendations/continue-playing")).json()

        assert second == first
        assert second[0]["delivered_id"] == first[0]["delivered_id"]
        assert db.query(RecommendationDelivered).filter(RecommendationDelivered.user_id == user.id).count() == 1

    async def test_refresh_mints_a_new_batch(self, client: AsyncClient, db):
        from datetime import timedelta
        from models import RecommendationDelivered

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Stable")
        ug = make_user_game(db, user, game, playtime_minutes=300, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=60)
        db.commit()

        with patch("api.recommendations._continue_playing_redis", return_value=self._fake_redis()):
            first = (await client.get(f"/api/recommendations/continue-playing")).json()
            refreshed = (await client.get(f"/api/recommendations/continue-playing?refresh=1")).json()
            again = (await client.get(f"/api/recommendations/continue-playing")).json()

        assert refreshed[0]["delivered_id"] != first[0]["delivered_id"]
        assert again == refreshed  # the refreshed batch is the new cached one
        assert db.query(RecommendationDelivered).filter(RecommendationDelivered.user_id == user.id).count() == 2

    async def test_without_redis_every_call_is_live(self, client: AsyncClient, db):
        """No cache backend (tests, no-Redis setups) — behaviour as before."""
        from datetime import timedelta
        from models import RecommendationDelivered

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Live")
        ug = make_user_game(db, user, game, playtime_minutes=300, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=60)
        db.commit()

        await client.get(f"/api/recommendations/continue-playing")
        await client.get(f"/api/recommendations/continue-playing")
        assert db.query(RecommendationDelivered).filter(RecommendationDelivered.user_id == user.id).count() == 2

    async def test_marking_a_game_played_drops_it_from_the_cached_batch(self, client: AsyncClient, db):
        """"Finished it? Mark as played" on the card — the game must not come
        back from the cache on the next visit."""
        from datetime import timedelta

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Done With It")
        ug = make_user_game(db, user, game, playtime_minutes=300, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=60)
        db.commit()

        fake = self._fake_redis()
        with patch("api.recommendations._continue_playing_redis", return_value=fake):
            first = (await client.get(f"/api/recommendations/continue-playing")).json()
            assert [g["game_id"] for g in first] == [game.id]
            patched = await client.patch(f"/api/library/game/{game.id}", json={"status": "played", "status_locked": True})
            assert patched.status_code == 200
            after = (await client.get(f"/api/recommendations/continue-playing")).json()

        assert after == []


class TestContinuePlayingExplanation:
    async def test_404_for_unknown_game(self, client: AsyncClient, db):
        make_user(db)
        response = await client.get(f"/api/recommendations/continue-playing/999999/explanation")
        assert response.status_code == 404
        assert response.json()["detail"] == "Game not found"

    async def test_404_when_no_play_history(self, client: AsyncClient, db):
        make_user(db)
        game = make_game(db, steam_appid=100, name="Never Played")
        response = await client.get(f"/api/recommendations/continue-playing/{game.id}/explanation")
        assert response.status_code == 404
        assert response.json()["detail"] == "No play history for this game"

    async def test_returns_generated_nudge(self, client: AsyncClient, db):
        from datetime import timedelta

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Clair Obscur: Expedition 33")
        ug = make_user_game(db, user, game, playtime_minutes=1200, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=90)
        ug.achievement_count = 51
        ug.achievement_unlocked = 47
        db.commit()

        with patch("llm.ollama_client.generate_continue_playing_nudge", return_value="Get back to it!") as mock_nudge:
            response = await client.get(f"/api/recommendations/continue-playing/{game.id}/explanation")

        assert response.status_code == 200
        body = response.json()
        assert body["explanation"] == "Get back to it!"
        assert body["game_id"] == game.id
        mock_nudge.assert_called_once()
        assert mock_nudge.call_args.kwargs["playtime_minutes"] == 1200
        assert mock_nudge.call_args.kwargs["days_since_played"] == 90
        assert mock_nudge.call_args.kwargs["status"] == "playing"
        assert "has_dlc" not in mock_nudge.call_args.kwargs
        completion = mock_nudge.call_args.kwargs["completion"]
        assert completion.kind == "achievements"
        assert completion.unlocked == 47
        assert completion.total == 51

    async def test_a_deep_tier_game_gets_no_achievement_reason_and_licenses_no_counts(self, client: AsyncClient, db):
        """User: "focusing in achievement completion, and I don't want that
        AT ALL" — 82% of achievements says nothing about the game."""
        from datetime import timedelta

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Assassin's Creed Mirage", igdb_rating=78.0)
        game.igdb_rating_count = 300
        ug = make_user_game(db, user, game, playtime_minutes=1200, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=90)
        ug.achievement_count = 60
        ug.achievement_unlocked = 49
        db.commit()

        captured = {}

        def _capture(**kwargs):
            captured["reasons"] = kwargs.get("reasons")
            return "Get back to it!"

        with (
            patch("llm.ollama_client.generate_continue_playing_nudge", side_effect=_capture),
            patch("services.rag.retrieve_relevant_reviews", return_value=[]),
        ):
            await client.get(f"/api/recommendations/continue-playing/{game.id}/explanation")

        from services.nudge_reasons import licensed_numbers

        assert all(r.kind != "progress" for r in captured["reasons"])
        assert all("achievement" not in r.text.lower() for r in captured["reasons"])
        _, _, counts = licensed_numbers(captured["reasons"])
        assert counts == set()

    async def test_passes_paused_status_through(self, client: AsyncClient, db):
        from datetime import timedelta

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Paused Game")
        ug = make_user_game(db, user, game, playtime_minutes=1200, status="paused")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=90)
        db.commit()

        with patch("llm.ollama_client.generate_continue_playing_nudge", return_value="Get back to it!") as mock_nudge:
            await client.get(f"/api/recommendations/continue-playing/{game.id}/explanation")

        assert mock_nudge.call_args.kwargs["status"] == "paused"

    async def test_a_weak_comparison_never_reaches_the_nudge(self, client: AsyncClient, db):
        """The exact confirmed non-sequitur fix: a comparison too weak to
        be worth showing is dropped entirely, not passed through anyway."""
        from datetime import timedelta

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Indiana Jones and the Great Circle")
        other = make_game(db, steam_appid=101, name="Assassin's Creed Shadows")
        ug = make_user_game(db, user, game, playtime_minutes=1200, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=90)
        make_user_game(db, user, other, playtime_minutes=12000, status="played")
        db.commit()

        with (
            patch("llm.ollama_client.generate_continue_playing_nudge", return_value="Get back to it!") as mock_nudge,
            patch("recommender.nudge_inputs.most_similar_seed_games_blended", return_value=[(other.id, 0.5)]),
            patch("recommender.nudge_inputs.classify_comparison_strength", return_value="weak"),
        ):
            await client.get(f"/api/recommendations/continue-playing/{game.id}/explanation")

        assert mock_nudge.call_args.kwargs["named_games"] == []
        assert not any(r.kind == "taste_match" for r in mock_nudge.call_args.kwargs["reasons"])

    async def test_a_strong_comparison_reaches_the_nudge(self, client: AsyncClient, db):
        from datetime import timedelta

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Indiana Jones and the Great Circle")
        other = make_game(db, steam_appid=101, name="Uncharted 4")
        ug = make_user_game(db, user, game, playtime_minutes=1200, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=90)
        make_user_game(db, user, other, playtime_minutes=12000, status="played")
        other_id = other.id
        db.commit()

        # Captured inside the mock call itself, while the request's own DB
        # session is still open/attached — reading `.id`/`.name` off these
        # objects AFTER the request completes hits a closed, expired
        # session (DetachedInstanceError), since the endpoint's own earlier
        # achievement-detail commit expires prior attributes on next access.
        captured = {}

        def _capture(*, named_games, reasons, **kwargs):
            captured["ids"] = [g.id for g in named_games]
            captured["reasons"] = reasons
            return "Get back to it!"

        with (
            patch("llm.ollama_client.generate_continue_playing_nudge", side_effect=_capture),
            patch("recommender.nudge_inputs.most_similar_seed_games_blended", return_value=[(other_id, 0.9)]),
            patch("recommender.nudge_inputs.classify_comparison_strength", return_value="strong"),
        ):
            await client.get(f"/api/recommendations/continue-playing/{game.id}/explanation")

        assert captured["ids"] == [other_id]
        taste = next(r for r in captured["reasons"] if r.kind == "taste_match")
        assert taste.named_game == "Uncharted 4"

    async def test_a_favorite_comparison_is_stated_as_one(self, client: AsyncClient, db):
        from datetime import timedelta

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Momodora", genres=["Platform"], themes=["Fantasy"])
        other = make_game(db, steam_appid=101, name="Hades II", genres=["Platform"], themes=["Fantasy"])
        ug = make_user_game(db, user, game, playtime_minutes=1200, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=90)
        make_user_game(db, user, other, playtime_minutes=12000, status="played", is_favorite=True)
        other_id = other.id
        db.commit()

        captured = {}

        def _capture(*, reasons, **kwargs):
            captured["reasons"] = reasons
            return "Get back to it!"

        with (
            patch("llm.ollama_client.generate_continue_playing_nudge", side_effect=_capture),
            patch("recommender.nudge_inputs.most_similar_seed_games_blended", return_value=[(other_id, 0.9)]),
            patch("recommender.nudge_inputs.classify_comparison_strength", return_value="strong"),
        ):
            await client.get(f"/api/recommendations/continue-playing/{game.id}/explanation")

        taste = next(r for r in captured["reasons"] if r.kind == "taste_match")
        assert taste.text == "It shares Fantasy and Platform with Hades II, one of your favorites."

    async def test_fallback_on_llm_error(self, client: AsyncClient, db):
        from datetime import timedelta

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Clair Obscur: Expedition 33")
        ug = make_user_game(db, user, game, playtime_minutes=1200, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=90)
        db.commit()

        with patch("llm.ollama_client.generate_continue_playing_nudge", side_effect=RuntimeError("down")):
            response = await client.get(f"/api/recommendations/continue-playing/{game.id}/explanation")

        assert response.status_code == 200
        assert "Clair Obscur: Expedition 33" in response.json()["explanation"]

    async def test_fetches_achievement_detail_for_a_source_that_needs_it(self, client: AsyncClient, db):
        """Confirms the endpoint actually triggers the lazy fetch and
        persists it — the nudge itself now also cites this data (see
        test_returns_generated_nudge's completion assertions)."""
        from datetime import timedelta
        from models import UserGameAchievement
        from tests.conftest import make_user_game_source

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Clair Obscur: Expedition 33")
        ug = make_user_game(db, user, game, playtime_minutes=1200, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=90)
        db.commit()
        make_user_game_source(db, ug, "steam", platform_game_id="100")

        with (
            patch("llm.ollama_client.generate_continue_playing_nudge", return_value="Get back to it!"),
            patch("api.steam.fetch_achievement_detail", new_callable=AsyncMock) as mock_fetch,
        ):
            mock_fetch.return_value = [{"external_key": "ACH_1", "name": "First Steps", "unlocked": True}]
            response = await client.get(f"/api/recommendations/continue-playing/{game.id}/explanation")

        assert response.status_code == 200
        mock_fetch.assert_awaited_once()
        assert db.query(UserGameAchievement).count() == 1

    async def test_a_failed_achievement_detail_fetch_does_not_block_the_nudge(self, client: AsyncClient, db):
        from datetime import timedelta
        from tests.conftest import make_user_game_source

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Clair Obscur: Expedition 33")
        ug = make_user_game(db, user, game, playtime_minutes=1200, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=90)
        db.commit()
        make_user_game_source(db, ug, "steam", platform_game_id="100")

        with (
            patch("llm.ollama_client.generate_continue_playing_nudge", return_value="Get back to it!"),
            patch("api.steam.fetch_achievement_detail", new_callable=AsyncMock) as mock_fetch,
        ):
            mock_fetch.side_effect = RuntimeError("Steam is down")
            response = await client.get(f"/api/recommendations/continue-playing/{game.id}/explanation")

        assert response.status_code == 200
        assert response.json()["explanation"] == "Get back to it!"

    # ── The blocking LLM call must not stall the event loop ────────────────

    async def test_a_slow_nudge_generation_does_not_block_the_event_loop(self, client: AsyncClient, db):
        """generate_continue_playing_nudge is a plain sync function wrapping
        a blocking Ollama call. This endpoint is `async def` (it genuinely
        awaits fetch_and_persist_achievement_detail above) — calling a slow
        sync function directly here would block the whole event loop for the
        call's entire duration, stalling any other concurrent coroutine.

        Measured directly at the coroutine level (not through the HTTP
        client/ASGI transport, which has its own internal await points and
        would make the timing noisy): a "ticker" coroutine records a
        timestamp on a tight async loop while the explanation coroutine runs
        alongside it via asyncio.gather. If the event loop was blocked for
        the mocked call's duration, the ticker will show one large gap
        roughly that size; if not, every gap stays tiny."""
        import asyncio
        import time
        from datetime import timedelta
        from api.recommendations import get_continue_playing_explanation
        from tests.conftest import DEFAULT_STEAM_ID

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Slow To Generate")
        ug = make_user_game(db, user, game, playtime_minutes=1200, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=90)
        db.commit()

        BLOCKING_DURATION = 0.4

        def _slow_nudge(**kwargs):
            time.sleep(BLOCKING_DURATION)
            return "Get back to it!"

        async def _ticker(gaps: list):
            last = time.monotonic()
            while True:
                await asyncio.sleep(0.01)
                now = time.monotonic()
                gaps.append(now - last)
                last = now

        gaps: list = []
        ticker_task = asyncio.ensure_future(_ticker(gaps))
        with patch("llm.ollama_client.generate_continue_playing_nudge", side_effect=_slow_nudge):
            result = await get_continue_playing_explanation(game_id=game.id, db=db, steam_id=DEFAULT_STEAM_ID)
        ticker_task.cancel()

        assert result["explanation"] == "Get back to it!"
        # A blocked loop means the ticker gets no chance to run at all
        # during the call (zero ticks) or shows one big gap close to
        # BLOCKING_DURATION; a non-blocked loop ticks steadily throughout.
        assert len(gaps) >= 3, f"only {len(gaps)} ticks recorded — event loop was blocked"
        assert max(gaps) < BLOCKING_DURATION / 2, (
            f"largest gap between ticks was {max(gaps):.3f}s — event loop was blocked"
        )

    # ── Quality/taste-fit/relevance threading (the "why come back" fix) ───

    async def test_fetches_reviews_for_a_steam_game(self, client: AsyncClient, db):
        from datetime import timedelta

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Hades")
        ug = make_user_game(db, user, game, playtime_minutes=1200, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=90)
        db.commit()

        captured = {}

        def _capture(**kwargs):
            captured["reasons"] = kwargs.get("reasons")
            return "Get back to it!"

        review = MagicMock()
        review.voted_up = True
        review.review_text = "Amazing combat and a genuinely moving story throughout."
        with (
            patch("llm.ollama_client.generate_continue_playing_nudge", side_effect=_capture),
            patch("services.rag.retrieve_relevant_reviews", return_value=[review]) as mock_reviews,
        ):
            await client.get(f"/api/recommendations/continue-playing/{game.id}/explanation")

        mock_reviews.assert_called_once()
        assert mock_reviews.call_args.kwargs["steam_appid"] == 100
        quote = next(r for r in captured["reasons"] if r.kind == "review")
        assert "Amazing combat" in quote.text

    async def test_no_review_fetch_for_a_game_with_no_steam_appid(self, client: AsyncClient, db):
        """An Xbox/PSN-only game has nothing to key a Steam review lookup
        on — confirm the endpoint never even attempts the RAG call."""
        from datetime import timedelta

        user = make_user(db)
        game = make_game(db, steam_appid=None, name="Xbox-only Game")
        ug = make_user_game(db, user, game, playtime_minutes=1200, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=90)
        db.commit()

        captured = {}

        def _capture(**kwargs):
            captured["reasons"] = kwargs.get("reasons")
            return "Get back to it!"

        with (
            patch("llm.ollama_client.generate_continue_playing_nudge", side_effect=_capture),
            patch("services.rag.retrieve_relevant_reviews") as mock_reviews,
        ):
            await client.get(f"/api/recommendations/continue-playing/{game.id}/explanation")

        mock_reviews.assert_not_called()
        assert not any(r.kind == "review" for r in captured["reasons"])

    async def test_passes_taste_description_through_to_the_nudge(self, client: AsyncClient, db):
        from datetime import timedelta

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Some Game")
        ug = make_user_game(db, user, game, playtime_minutes=1200, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=90)
        db.add(UserProfile(user_id=user.id, taste_description="cozy slow-paced farming sims"))
        db.commit()

        captured = {}

        def _capture(**kwargs):
            captured["taste_description"] = kwargs.get("taste_description")
            return "Get back to it!"

        with (
            patch("llm.ollama_client.generate_continue_playing_nudge", side_effect=_capture),
            patch("services.rag.retrieve_relevant_reviews", return_value=[]),
        ):
            await client.get(f"/api/recommendations/continue-playing/{game.id}/explanation")

        assert captured["taste_description"] == "cozy slow-paced farming sims"

    async def test_length_fit_reason_uses_the_players_average_playtime(self, client: AsyncClient, db):
        from datetime import timedelta

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Some Game", hltb_main=30.0)
        ug = make_user_game(db, user, game, playtime_minutes=1200, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=90)
        other = make_game(db, steam_appid=101, name="Other Game")
        make_user_game(db, user, other, playtime_minutes=2400, status="played")
        db.commit()

        captured = {}

        def _capture(**kwargs):
            captured["reasons"] = kwargs.get("reasons")
            return "Get back to it!"

        with (
            patch("llm.ollama_client.generate_continue_playing_nudge", side_effect=_capture),
            patch("services.rag.retrieve_relevant_reviews", return_value=[]),
        ):
            await client.get(f"/api/recommendations/continue-playing/{game.id}/explanation")

        # (1200 + 2400) minutes / 2 games / 60 = 30.0h average → a 30h game fits.
        fit = next(r for r in captured["reasons"] if r.kind == "length_fit")
        assert fit.text == "At ~30h, it's about the length of games you usually finish."

    async def test_fallback_on_llm_error_never_states_a_percentage_for_an_early_game(self, client: AsyncClient, db):
        from datetime import timedelta

        user = make_user(db)
        game = make_game(db, steam_appid=100, name="Terraria")
        ug = make_user_game(db, user, game, playtime_minutes=30, status="playing")
        ug.last_played = datetime.now(timezone.utc) - timedelta(days=840)
        ug.achievement_count = 137
        ug.achievement_unlocked = 3
        db.commit()

        with (
            patch("llm.ollama_client.generate_continue_playing_nudge", side_effect=RuntimeError("down")),
            patch("services.rag.retrieve_relevant_reviews", return_value=[]),
        ):
            response = await client.get(f"/api/recommendations/continue-playing/{game.id}/explanation")

        text = response.json()["explanation"]
        assert "Terraria" in text
        assert "%" not in text


@pytest.mark.asyncio
class TestRefreshRecommendations:
    async def test_refresh_returns_202(self, client: AsyncClient, db):
        make_user(db)
        with patch("api.recommendations._refresh_bg"):
            response = await client.post(f"/api/recommendations/refresh")
        assert response.status_code in (200, 202)

    async def test_refresh_status_returns_running_or_idle(self, client: AsyncClient, db):
        make_user(db)
        response = await client.get(f"/api/recommendations/refresh-status")
        assert response.status_code == 200
        assert "running" in response.json()

    async def test_refresh_status_reports_steam_tags_coverage_for_the_library(self, client: AsyncClient, db):
        user = make_user(db)
        tagged = make_game(db, steam_appid=1, name="Tagged", steam_tags=["Souls-like"])
        untagged = make_game(db, steam_appid=2, name="Untagged")
        make_user_game(db, user, tagged, playtime_minutes=60)
        make_user_game(db, user, untagged, playtime_minutes=60)

        response = await client.get(f"/api/recommendations/refresh-status")

        data = response.json()
        assert data["steam_tags_enriched"] == 1
        assert data["steam_tags_total"] == 2

    async def test_refresh_status_steam_tags_coverage_excludes_other_users_library(self, client: AsyncClient, db):
        user = make_user(db)
        other_user = make_user(db, steam_id="99999999", name="Someone Else")
        their_game = make_game(db, steam_appid=1, name="Their Game", steam_tags=["Souls-like"])
        make_user_game(db, other_user, their_game, playtime_minutes=60)

        response = await client.get(f"/api/recommendations/refresh-status")

        data = response.json()
        assert data["steam_tags_total"] == 0


@pytest.mark.asyncio
class TestExplanation:
    async def test_returns_cached_explanation_when_available(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        rec = _make_recommendation(db, user, game)
        # Set a cached explanation
        db.query(Recommendation).filter(Recommendation.id == rec.id).update(
            {"explanation_text": "You'd love this game because of its depth."}
        )
        db.commit()

        response = await client.get(f"/api/recommendations/game/{game.id}/explanation")
        assert response.status_code == 200
        data = response.json()
        assert "explanation" in data
        assert data["explanation"] == "You'd love this game because of its depth."

    async def test_returns_404_when_game_not_in_recs(self, client: AsyncClient, db):
        make_user(db)
        response = await client.get(f"/api/recommendations/game/999999/explanation")
        assert response.status_code == 404
        assert response.json()["detail"] == "Recommendation not found"

    async def test_returns_404_when_no_recommendation_for_that_game(self, client: AsyncClient):
        response = await client.get(f"/api/recommendations/game/999999/explanation")
        assert response.status_code == 404
        assert response.json()["detail"] == "Recommendation not found"

    async def test_refresh_flag_clears_cached_explanation(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570)
        rec = _make_recommendation(db, user, game)
        db.query(Recommendation).filter(Recommendation.id == rec.id).update(
            {"explanation_text": "Old stale explanation."}
        )
        db.commit()

        with patch("llm.ollama_client.generate_grounded_explanation", return_value=_grounded("Fresh explanation.")):
            with patch("services.rag.retrieve_relevant_reviews", return_value=[]):
                response = await client.get(
                    f"/api/recommendations/game/{game.id}/explanation?refresh=1"
                )
        assert response.status_code == 200
        assert response.json()["explanation"] != "Old stale explanation."

    async def test_generates_explanation_when_none_cached(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570, name="Dota 2")
        played_game = make_game(db, steam_appid=571, name="HL2")
        make_user_game(db, user, played_game, playtime_minutes=600)
        _make_recommendation(db, user, game)

        with patch("llm.ollama_client.generate_grounded_explanation", return_value=_grounded("AI explanation here.")):
            with patch("services.rag.retrieve_relevant_reviews", return_value=[]):
                response = await client.get(f"/api/recommendations/game/{game.id}/explanation")
        assert response.status_code == 200
        assert "explanation" in response.json()

    async def test_persists_the_grounding_score_alongside_the_explanation(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570, name="Dota 2")
        rec = _make_recommendation(db, user, game)

        grounded = GroundedExplanation(
            text="A great fit.", grounding_score=0.75, sentences_total=4, sentences_dropped=1,
        )
        with patch("llm.ollama_client.generate_grounded_explanation", return_value=grounded):
            with patch("services.rag.retrieve_relevant_reviews", return_value=[]):
                response = await client.get(f"/api/recommendations/game/{game.id}/explanation")

        assert response.status_code == 200
        db.refresh(rec)
        assert rec.explanation_grounding_score == 0.75
        assert rec.explanation_text == "A great fit."

    async def test_passes_taste_description_through_to_the_explanation(self, client: AsyncClient, db):
        from models import UserProfile

        user = make_user(db)
        game = make_game(db, steam_appid=570, name="Dota 2")
        played_game = make_game(db, steam_appid=571, name="HL2")
        make_user_game(db, user, played_game, playtime_minutes=600)
        _make_recommendation(db, user, game)
        db.add(UserProfile(user_id=user.id, taste_description="cozy slow-paced farming sims"))
        db.commit()

        captured = {}

        def fake_generate_explanation(**kwargs):
            captured["taste_description"] = kwargs.get("taste_description")
            return _grounded("Explanation")

        with patch("llm.ollama_client.generate_grounded_explanation", side_effect=fake_generate_explanation):
            with patch("services.rag.retrieve_relevant_reviews", return_value=[]):
                response = await client.get(f"/api/recommendations/game/{game.id}/explanation")

        assert response.status_code == 200
        assert captured["taste_description"] == "cozy slow-paced farming sims"

    async def test_explanation_grounds_in_the_most_similar_seed_game(self, client: AsyncClient, db, tmp_path, monkeypatch):
        """
        Regression: explanations used to always draw from the same fixed
        top_played/favorites lists regardless of which game was being
        explained, so two different recommendations cited the same
        reference titles. get_explanation must now also pass the specific
        seed game this candidate is most similar to.
        """
        import recommender.content_model as cm
        from recommender.content_model import train_content_model, save_content_model

        monkeypatch.setattr(cm, "MODEL_DIR", tmp_path)
        monkeypatch.setattr(cm, "CONTENT_MODEL_PATH", tmp_path / "content_vectorizer.joblib")
        monkeypatch.setattr(cm, "CONTENT_MATRIX_PATH", tmp_path / "content_matrix.joblib")
        monkeypatch.setattr(cm, "CONTENT_META_PATH", tmp_path / "content_meta.joblib")

        user = make_user(db)
        candidate = make_game(
            db, steam_appid=570, name="Candidate Game",
            genres=["Action"], themes=["Fantasy"], game_modes=["Single player"],
        )
        similar_seed = make_game(
            db, steam_appid=571, name="Very Similar Seed",
            genres=["Action"], themes=["Fantasy"], game_modes=["Single player"],
        )
        somewhat_similar_seed = make_game(
            db, steam_appid=572, name="Somewhat Similar Seed",
            genres=["Action"], themes=["Sci-fi"], game_modes=["Multiplayer"],
        )
        # get_explanation asks for the top 2 — a third, least-related seed
        # confirms it's actually filtering by similarity, not just returning
        # whatever's available.
        different_seed = make_game(
            db, steam_appid=573, name="Unrelated Seed",
            genres=["Puzzle"], themes=["Comedy"], game_modes=["Multiplayer"],
        )
        make_user_game(db, user, similar_seed, playtime_minutes=600)
        make_user_game(db, user, somewhat_similar_seed, playtime_minutes=600)
        make_user_game(db, user, different_seed, playtime_minutes=600)
        _make_recommendation(db, user, candidate)

        games_data = [
            {"id": g.id, "genres": g.genres, "themes": g.themes, "game_modes": g.game_modes, "developer": None}
            for g in (candidate, similar_seed, somewhat_similar_seed, different_seed)
        ]
        v, m, meta = train_content_model(games_data)
        save_content_model(v, m, meta)

        captured = {}

        def fake_generate_explanation(**kwargs):
            # Read attributes now, inside the request's own session — the
            # game rows are detached by the time this test's own assertions
            # would otherwise run.
            captured["most_similar_names"] = [g.name for g, _ in kwargs.get("most_similar_to") or []]
            return _grounded("Explanation")

        with patch("llm.ollama_client.generate_grounded_explanation", side_effect=fake_generate_explanation):
            with patch("services.rag.retrieve_relevant_reviews", return_value=[]):
                response = await client.get(f"/api/recommendations/game/{candidate.id}/explanation")

        assert response.status_code == 200
        assert "Very Similar Seed" in captured["most_similar_names"]
        assert "Unrelated Seed" not in captured["most_similar_names"]

    async def test_explanation_fallback_on_llm_error(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=570, name="Dota 2")
        _make_recommendation(db, user, game)

        with patch("llm.ollama_client.generate_grounded_explanation", side_effect=RuntimeError("LLM down")):
            with patch("services.rag.retrieve_relevant_reviews", side_effect=RuntimeError("RAG down")):
                response = await client.get(f"/api/recommendations/game/{game.id}/explanation")
        assert response.status_code == 200
        data = response.json()
        assert "explanation" in data
        assert "Dota 2" in data["explanation"]


@pytest.mark.asyncio
class TestRefreshAlreadyRunning:
    async def test_returns_already_running_when_in_progress(self, client: AsyncClient, db):
        import api.recommendations as recs_module
        make_user(db)

        recs_module._refreshing.add(STEAM_ID)
        try:
            response = await client.post(f"/api/recommendations/refresh")
            assert response.status_code == 200
            assert response.json()["status"] == "already_running"
        finally:
            recs_module._refreshing.discard(STEAM_ID)


class TestRefreshBackground:
    def test_refresh_bg_no_user_exits_gracefully(self, db):
        from api.recommendations import _refresh_bg
        _refresh_bg(UNKNOWN_STEAM_ID)

    def test_refresh_bg_with_user_no_recs(self, db):
        from api.recommendations import _refresh_bg
        make_user(db)

        with (
            patch("recommender.hybrid.retrain_models"),
            patch("recommender.hybrid.generate_recommendations", return_value=[]),
        ):
            _refresh_bg(STEAM_ID)

    def test_refresh_bg_saves_recs_when_generated(self, db):
        from api.recommendations import _refresh_bg
        make_user(db)
        game = make_game(db, steam_appid=570, name="Dota 2")

        recs = [{
            "steam_appid": 570,
            "name": "Dota 2",
            "header_image": None,
            "score": 0.9,
            "als_score": 0.0,
            "content_score": 0.9,
        }]

        with (
            patch("recommender.hybrid.retrain_models"),
            patch("recommender.hybrid.generate_recommendations", return_value=recs),
            patch("recommender.hybrid.save_recommendations"),
        ):
            _refresh_bg(STEAM_ID)


@pytest.mark.asyncio
class TestDiscoverRefresh:
    async def test_discover_refresh_queues_tasks(self, client: AsyncClient, db):
        make_user(db)
        mock_ingest_delay = MagicMock()
        mock_hltb_delay = MagicMock()
        with patch("tasks.sync_tasks.ingest_catalog_task") as m_ingest:
            with patch("tasks.sync_tasks.enrich_hltb_task") as m_hltb:
                m_ingest.delay = mock_ingest_delay
                m_hltb.delay = mock_hltb_delay
                response = await client.post(f"/api/recommendations/discover/refresh")
        assert response.status_code == 200
        assert response.json()["status"] == "queued"
        mock_ingest_delay.assert_called_once_with()
        mock_hltb_delay.assert_called_once_with()

    async def test_discover_refresh_503_when_celery_unavailable(self, client: AsyncClient, db):
        make_user(db)
        with patch("tasks.sync_tasks.ingest_catalog_task") as m_ingest:
            m_ingest.delay.side_effect = RuntimeError("no broker")
            response = await client.post(f"/api/recommendations/discover/refresh")
        assert response.status_code == 503
        assert "queue" in response.json()["detail"].lower()


@pytest.mark.asyncio
class TestDiscoverExplanation:
    async def test_discover_explanation_404_unknown_game(self, client: AsyncClient, db):
        make_user(db)
        response = await client.get(f"/api/recommendations/discover/explanation/999999")
        assert response.status_code == 404
        assert response.json()["detail"] == "Game not found"

    async def test_discover_explanation_fallback_on_llm_error(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(
            db,
            steam_appid=None,
            igdb_id=42,
            name="Catalog Only",
            genres=["Indie"],
            igdb_rating=80.0,
        )
        with patch("llm.ollama_client.generate_grounded_explanation", side_effect=RuntimeError("down")):
            with patch("services.rag.retrieve_relevant_reviews", return_value=[]):
                response = await client.get(
                    f"/api/recommendations/discover/explanation/{game.id}"
                )
        assert response.status_code == 200
        assert "Catalog Only" in response.json()["explanation"]

    async def test_passes_taste_description_through_to_the_explanation(self, client: AsyncClient, db):
        from models import UserProfile

        user = make_user(db)
        game = make_game(db, steam_appid=None, igdb_id=42, name="Catalog Only", genres=["Indie"], igdb_rating=80.0)
        db.add(UserProfile(user_id=user.id, taste_description="cozy slow-paced farming sims"))
        db.commit()

        captured = {}

        def fake_generate_explanation(**kwargs):
            captured["taste_description"] = kwargs.get("taste_description")
            return _grounded("Explanation")

        with patch("llm.ollama_client.generate_grounded_explanation", side_effect=fake_generate_explanation):
            with patch("services.rag.retrieve_relevant_reviews", return_value=[]):
                response = await client.get(f"/api/recommendations/discover/explanation/{game.id}")

        assert response.status_code == 200
        assert captured["taste_description"] == "cozy slow-paced farming sims"


@pytest.mark.asyncio
class TestWishlistEdgeCases:
    async def test_wishlist_empty_before_sync(self, client: AsyncClient):
        response = await client.get(f"/api/recommendations/discover/wishlist")
        assert response.status_code == 200
        assert response.json() == []

    async def test_remove_wishlist_404_when_not_present(self, client: AsyncClient, db):
        make_user(db)
        game = make_game(db, steam_appid=501, name="Solo")
        response = await client.delete(
            f"/api/recommendations/discover/wishlist/{game.id}"
        )
        assert response.status_code == 404
        assert response.json()["detail"] == "Not in wishlist"

    async def test_add_wishlist_returns_already_when_duplicate(self, client: AsyncClient, db):
        make_user(db)
        game = make_game(db, steam_appid=502, name="Dup")
        r1 = await client.post(f"/api/recommendations/discover/wishlist/{game.id}")
        assert r1.status_code == 200
        r2 = await client.post(f"/api/recommendations/discover/wishlist/{game.id}")
        assert r2.status_code == 200
        assert r2.json()["status"] == "already_in_wishlist"


@pytest.mark.asyncio
class TestEmbeddingStats:
    async def test_embedding_stats_shape(self, client: AsyncClient, db):
        user = make_user(db)
        g1 = make_game(db, steam_appid=601, name="A")
        g2 = make_game(db, steam_appid=602, name="B")
        make_user_game(db, user, g1, playtime_minutes=10)
        make_user_game(db, user, g2, playtime_minutes=20)
        _make_recommendation(db, user, g1, score=0.5)
        response = await client.get(f"/api/recommendations/embedding-stats")
        assert response.status_code == 200
        data = response.json()
        assert data["library"]["total"] == 2
        assert data["recommendations"]["total"] == 1
        assert "coverage" in data["library"]
        assert "coverage" in data["recommendations"]

    async def test_embedding_stats_zero_coverage_before_sync(self, client: AsyncClient):
        response = await client.get(f"/api/recommendations/embedding-stats")
        assert response.status_code == 200
        data = response.json()
        assert data["library"]["total"] == 0
        assert data["recommendations"]["total"] == 0


@pytest.mark.asyncio
class TestQualityStats:
    """GET /recommendations/quality-stats — the app's own recommendation
    health (see specs/enhanced-recommendations.md Phase 4). Every section
    must degrade to status="no_data" with a real note instead of a
    misleading 0.0 on a fresh/sparse account."""

    async def test_reports_no_data_on_a_completely_fresh_account(self, client: AsyncClient, db):
        make_user(db)
        response = await client.get("/api/recommendations/quality-stats")
        assert response.status_code == 200
        data = response.json()
        assert data["ranker"]["status"] == "no_data"
        assert data["ranker"]["ndcg_at_10"] is None
        assert data["comparisons"]["status"] == "no_data"
        assert data["explanations"]["status"] == "no_data"

    async def test_reports_the_latest_ranker_eval_run(self, client: AsyncClient, db):
        from models import RankerEvalRun

        user = make_user(db)
        db.add(RankerEvalRun(
            user_id=user.id, outcome="rejected_baseline", candidate_ndcg_10=0.5, baseline_ndcg_10=0.7,
        ))
        db.add(RankerEvalRun(
            user_id=user.id, outcome="accepted", candidate_ndcg_10=0.91, baseline_ndcg_10=0.89,
            previous_ndcg_10=0.85, candidate_mrr=1.0, n_test=33,
        ))
        db.commit()

        response = await client.get("/api/recommendations/quality-stats")
        data = response.json()["ranker"]
        assert data["status"] == "evaluated"
        assert data["ndcg_at_10"] == 0.91
        assert data["baseline_ndcg_at_10"] == 0.89
        assert data["previous_ndcg_at_10"] == 0.85
        assert data["mrr"] == 1.0
        assert data["n_test"] == 33

    async def test_reports_the_weak_comparison_rate_on_the_current_batch(self, client: AsyncClient, db):
        user = make_user(db)
        g1 = make_game(db, steam_appid=1, name="Strong Match")
        g2 = make_game(db, steam_appid=2, name="Weak Match")
        g3 = make_game(db, steam_appid=3, name="Ungrounded Match")
        rec1 = _make_recommendation(db, user, g1)
        rec2 = _make_recommendation(db, user, g2)
        rec3 = _make_recommendation(db, user, g3)
        rec1.comparison_strength = "strong"
        rec2.comparison_strength = "weak"
        rec3.comparison_strength = "ungrounded"
        db.commit()

        response = await client.get("/api/recommendations/quality-stats")
        data = response.json()["comparisons"]
        assert data["status"] == "evaluated"
        assert data["total"] == 3
        assert data["strong"] == 1
        assert data["weak"] == 1
        assert data["ungrounded"] == 1
        assert data["weak_rate"] == pytest.approx(1 / 3, abs=0.001)

    async def test_reports_no_data_when_batch_predates_comparison_tracking(self, client: AsyncClient, db):
        """A persisted batch exists, but none of its rows have a
        comparison_strength (e.g. saved before specs/enhanced-recommendations.md
        Phase 4's PR 2) — must not report a fake 0/0 rate."""
        user = make_user(db)
        game = make_game(db, steam_appid=1, name="Old Rec")
        _make_recommendation(db, user, game)

        response = await client.get("/api/recommendations/quality-stats")
        data = response.json()["comparisons"]
        assert data["status"] == "no_data"
        assert data["weak_rate"] is None

    async def test_reports_mean_explanation_grounding_score(self, client: AsyncClient, db):
        user = make_user(db)
        g1 = make_game(db, steam_appid=1, name="Explained 1")
        g2 = make_game(db, steam_appid=2, name="Explained 2")
        g3 = make_game(db, steam_appid=3, name="Not Yet Explained")
        rec1 = _make_recommendation(db, user, g1)
        rec2 = _make_recommendation(db, user, g2)
        _make_recommendation(db, user, g3)
        rec1.explanation_grounding_score = 1.0
        rec2.explanation_grounding_score = 0.5
        db.commit()

        response = await client.get("/api/recommendations/quality-stats")
        data = response.json()["explanations"]
        assert data["status"] == "evaluated"
        assert data["scored"] == 2
        assert data["mean_grounding_score"] == pytest.approx(0.75)


STEAM_ID_DISMISS_FIXTURE = "76561198000000099"


@pytest.mark.asyncio
async def test_get_recommendations_excludes_dismissed_games(client: AsyncClient, db):
    user = make_user(db, steam_id=STEAM_ID_DISMISS_FIXTURE)
    game = make_game(db, steam_appid=900, name="Dismissed Rec")
    rec = Recommendation(
        user_id=user.id,
        game_id=game.id,
        steam_appid=game.steam_appid,
        name=game.name,
        score=0.99,
        content_score=0.99,
        als_score=0.0,
        generated_at=datetime.now(timezone.utc),
    )
    db.add(rec)
    db.flush()
    db.add(
        RecommendationFeedback(
            user_id=user.id,
            game_id=game.id,
            recommendation_id=rec.id,
            feedback_type="dismiss",
        )
    )
    db.commit()

    response = await client.get(f"/api/recommendations")
    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.asyncio
class TestFeedbackCoexistence:
    async def test_dismissing_a_liked_game_does_not_erase_the_like(self, client: AsyncClient, db):
        """Before 0049 widened the unique constraint to include
        feedback_type, like and dismiss shared one row keyed only on
        (user_id, game_id) — dismissing a duplicate/wrong-edition listing
        of an already-liked game would silently overwrite the like."""
        user = make_user(db)
        game = make_game(db, steam_appid=900, name="Liked Then Dismissed")

        like_resp = await client.post(
            "/api/recommendations/feedback",
            json={"game_id": game.id, "feedback_type": "like"},
        )
        assert like_resp.status_code == 200

        dismiss_resp = await client.post(
            "/api/recommendations/feedback",
            json={"game_id": game.id, "feedback_type": "dismiss"},
        )
        assert dismiss_resp.status_code == 200

        rows = db.query(RecommendationFeedback).filter(
            RecommendationFeedback.user_id == user.id,
            RecommendationFeedback.game_id == game.id,
            RecommendationFeedback.removed_at.is_(None),
        ).all()
        types = {r.feedback_type for r in rows}
        assert types == {"like", "dismiss"}

    async def test_liking_then_disliking_replaces_in_place(self, client: AsyncClient, db):
        """like and dislike are the same axis — submitting dislike after
        like must replace it, not add a second row."""
        user = make_user(db)
        game = make_game(db, steam_appid=901, name="Flip Flop")

        await client.post("/api/recommendations/feedback", json={"game_id": game.id, "feedback_type": "like"})
        resp = await client.post("/api/recommendations/feedback", json={"game_id": game.id, "feedback_type": "dislike"})
        assert resp.status_code == 200

        rows = db.query(RecommendationFeedback).filter(
            RecommendationFeedback.user_id == user.id,
            RecommendationFeedback.game_id == game.id,
            RecommendationFeedback.removed_at.is_(None),
        ).all()
        assert len(rows) == 1
        assert rows[0].feedback_type == "dislike"

    async def test_remove_feedback_only_touches_like_dislike_not_dismiss(self, client: AsyncClient, db):
        """DELETE /feedback/{game_id} is scoped to like/dislike (see its
        docstring) — it must not soft-delete an unrelated dismiss row for
        the same game."""
        user = make_user(db)
        game = make_game(db, steam_appid=902, name="Both Axes")

        await client.post("/api/recommendations/feedback", json={"game_id": game.id, "feedback_type": "like"})
        await client.post("/api/recommendations/feedback", json={"game_id": game.id, "feedback_type": "dismiss"})

        resp = await client.delete(f"/api/recommendations/feedback/{game.id}")
        assert resp.status_code == 204

        dismiss_row = db.query(RecommendationFeedback).filter(
            RecommendationFeedback.user_id == user.id,
            RecommendationFeedback.game_id == game.id,
            RecommendationFeedback.feedback_type == "dismiss",
        ).first()
        assert dismiss_row is not None
        assert dismiss_row.removed_at is None

        like_row = db.query(RecommendationFeedback).filter(
            RecommendationFeedback.user_id == user.id,
            RecommendationFeedback.game_id == game.id,
            RecommendationFeedback.feedback_type == "like",
        ).first()
        assert like_row is not None
        assert like_row.removed_at is not None


@pytest.mark.asyncio
class TestFeedbackTriggersLiveReplacement:
    """Disliking/dismissing a recommendation used to only ever write a
    RecommendationFeedback row — the persisted Recommendation batch sat
    untouched, so GET /recommendations silently shrank by one instead of
    staying at its intended size."""

    async def test_dislike_removes_the_game_and_backfills_the_batch(self, client: AsyncClient, db):
        user = make_user(db)
        seed = make_game(db, steam_appid=800, name="Seed")
        make_user_game(db, user, seed, playtime_minutes=60)

        disliked = make_game(db, steam_appid=801, name="Disliked Game")
        replacement = make_game(db, steam_appid=802, name="Backlog Replacement")
        make_user_game(db, user, disliked, playtime_minutes=0)
        make_user_game(db, user, replacement, playtime_minutes=0)

        _make_recommendation(db, user, disliked, score=0.5)

        with patch("recommender.hybrid.recommend_content", return_value=[]):
            resp = await client.post(
                "/api/recommendations/feedback",
                json={"game_id": disliked.id, "feedback_type": "dislike"},
            )
        assert resp.status_code == 200
        assert resp.json()["feedback_type"] == "dislike"

        recs_resp = await client.get("/api/recommendations")
        assert recs_resp.status_code == 200
        recs = recs_resp.json()
        game_ids = {r["game_id"] for r in recs}
        assert disliked.id not in game_ids
        assert replacement.id in game_ids
        assert len(recs) == 1

    async def test_dismiss_also_triggers_replacement(self, client: AsyncClient, db):
        user = make_user(db)
        seed = make_game(db, steam_appid=810, name="Seed")
        make_user_game(db, user, seed, playtime_minutes=60)

        dismissed = make_game(db, steam_appid=811, name="Dismissed Game")
        replacement = make_game(db, steam_appid=812, name="Backlog Replacement")
        make_user_game(db, user, dismissed, playtime_minutes=0)
        make_user_game(db, user, replacement, playtime_minutes=0)

        _make_recommendation(db, user, dismissed, score=0.5)

        with patch("recommender.hybrid.recommend_content", return_value=[]):
            resp = await client.post(
                "/api/recommendations/feedback",
                json={"game_id": dismissed.id, "feedback_type": "dismiss"},
            )
        assert resp.status_code == 200

        recs = (await client.get("/api/recommendations")).json()
        game_ids = {r["game_id"] for r in recs}
        assert dismissed.id not in game_ids
        assert replacement.id in game_ids

    async def test_like_does_not_touch_the_persisted_batch(self, client: AsyncClient, db):
        """Liking a game has nothing to replace — the batch must stay
        exactly as it was."""
        user = make_user(db)
        seed = make_game(db, steam_appid=820, name="Seed")
        make_user_game(db, user, seed, playtime_minutes=60)

        liked = make_game(db, steam_appid=821, name="Liked Game")
        make_user_game(db, user, liked, playtime_minutes=0)
        rec = _make_recommendation(db, user, liked, score=0.5)

        resp = await client.post(
            "/api/recommendations/feedback",
            json={"game_id": liked.id, "feedback_type": "like"},
        )
        assert resp.status_code == 200

        still_there = db.query(Recommendation).filter(Recommendation.id == rec.id).first()
        assert still_there is not None
        assert still_there.game_id == liked.id

    async def test_replacement_game_gets_its_own_delivered_id_in_an_already_delivered_batch(self, client: AsyncClient, db):
        """replace_disliked_recommendation swaps a fresh game into an
        EXISTING batch_id rather than minting a new one — a batch-existence
        -only "already delivered" check would see that batch_id already has
        rows and skip logging the new game forever, leaving it with no
        delivered_id to ever track view/interaction events against."""
        from models import RecommendationDelivered
        import uuid as _uuid

        user = make_user(db)
        seed = make_game(db, steam_appid=830, name="Seed")
        make_user_game(db, user, seed, playtime_minutes=60)

        kept = make_game(db, steam_appid=831, name="Kept Game")
        disliked = make_game(db, steam_appid=832, name="Disliked Game")
        replacement = make_game(db, steam_appid=833, name="Backlog Replacement")
        make_user_game(db, user, disliked, playtime_minutes=0)
        make_user_game(db, user, replacement, playtime_minutes=0)

        shared_batch_id = str(_uuid.uuid4())
        for g in (kept, disliked):
            db.add(Recommendation(
                user_id=user.id, game_id=g.id, steam_appid=g.steam_appid, name=g.name,
                score=0.5, content_score=0.5, als_score=0.0,
                generated_at=datetime.now(timezone.utc), generation_batch_id=shared_batch_id,
            ))
        db.commit()

        # Simulate a prior GET having already logged this batch as delivered.
        kept_delivered = RecommendationDelivered(
            user_id=user.id, game_id=kept.id, rank_position=1,
            recommendation_batch_id=shared_batch_id,
            model_version="tfidf_v1", ranking_config_version="baseline_v1",
        )
        db.add(kept_delivered)
        db.commit()
        db.refresh(kept_delivered)

        with patch("recommender.hybrid.recommend_content", return_value=[]):
            resp = await client.post(
                "/api/recommendations/feedback",
                json={"game_id": disliked.id, "feedback_type": "dislike"},
            )
        assert resp.status_code == 200

        recs = (await client.get("/api/recommendations")).json()
        by_game = {r["game_id"]: r for r in recs}
        assert replacement.id in by_game
        assert by_game[replacement.id]["delivered_id"] is not None
        # The pre-existing delivery for the untouched game is unchanged, not re-logged.
        assert by_game[kept.id]["delivered_id"] == kept_delivered.id


@pytest.mark.asyncio
class TestDeliveryBatchRotation:
    async def test_repeated_page_loads_log_only_one_delivery_batch(self, client: AsyncClient, db):
        """GET /recommendations used to mint a fresh batch_id on every
        call, so five page loads of an unchanged list logged five
        RecommendationDelivered batches for the same games — inflating
        delivery_count uniformly and making the rotation penalty a no-op.
        Recommendations saved with a shared generation_batch_id must only
        be logged once."""
        from models import RecommendationDelivered
        import uuid as _uuid

        user = make_user(db)
        game = make_game(db, steam_appid=903, name="Same Batch")
        shared_batch_id = str(_uuid.uuid4())
        rec = Recommendation(
            user_id=user.id,
            game_id=game.id,
            steam_appid=game.steam_appid,
            name=game.name,
            score=0.8,
            content_score=0.8,
            als_score=0.0,
            generated_at=datetime.now(timezone.utc),
            generation_batch_id=shared_batch_id,
        )
        db.add(rec)
        db.commit()

        for _ in range(3):
            resp = await client.get(f"/api/recommendations")
            assert resp.status_code == 200

        delivered_batches = {
            row.recommendation_batch_id
            for row in db.query(RecommendationDelivered).filter(
                RecommendationDelivered.user_id == user.id
            ).all()
        }
        assert delivered_batches == {shared_batch_id}


@pytest.mark.asyncio
class TestFeedbackAndInteractionTriggerRetrain:
    """give_feedback and POST /tracking/interacted both feed a Redis-backed
    counter (services/retrain_trigger.py) that fires an earlier retrain
    once enough real signal has accumulated, instead of only ever waiting
    for the weekly cron. The counter's own threshold math is covered by
    test_retrain_trigger.py — these confirm the API endpoints actually
    wire into it and fire tasks.sync_tasks.retrain_models_task.delay()."""

    async def test_feedback_fires_a_retrain_once_the_threshold_crosses(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=850, name="Threshold Game")

        mock_delay = MagicMock()
        with (
            patch("services.retrain_trigger.record_feedback", return_value=True),
            patch("tasks.sync_tasks.retrain_models_task") as m_retrain,
        ):
            m_retrain.delay = mock_delay
            resp = await client.post(
                "/api/recommendations/feedback",
                json={"game_id": game.id, "feedback_type": "like"},
            )
        assert resp.status_code == 200
        mock_delay.assert_called_once_with(trigger="feedback_signal")

    async def test_feedback_does_not_fire_a_retrain_below_the_threshold(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=851, name="Below Threshold")

        mock_delay = MagicMock()
        with (
            patch("services.retrain_trigger.record_feedback", return_value=False),
            patch("tasks.sync_tasks.retrain_models_task") as m_retrain,
        ):
            m_retrain.delay = mock_delay
            resp = await client.post(
                "/api/recommendations/feedback",
                json={"game_id": game.id, "feedback_type": "like"},
            )
        assert resp.status_code == 200
        mock_delay.assert_not_called()

    async def test_updating_existing_feedback_also_feeds_the_counter(self, client: AsyncClient, db):
        """The update-in-place branch (e.g. flipping like -> dislike) is a
        separate code path from creating fresh feedback — both must count."""
        user = make_user(db)
        game = make_game(db, steam_appid=852, name="Flip Flop")
        await client.post("/api/recommendations/feedback", json={"game_id": game.id, "feedback_type": "like"})

        mock_delay = MagicMock()
        with (
            patch("services.retrain_trigger.record_feedback", return_value=True),
            patch("tasks.sync_tasks.retrain_models_task") as m_retrain,
        ):
            m_retrain.delay = mock_delay
            resp = await client.post(
                "/api/recommendations/feedback",
                json={"game_id": game.id, "feedback_type": "dislike"},
            )
        assert resp.status_code == 200
        mock_delay.assert_called_once_with(trigger="feedback_signal")

    async def test_interaction_fires_a_retrain_once_the_threshold_crosses(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=853, name="Interacted Game")
        delivered = make_recommendation_delivered(db, user, game)

        mock_delay = MagicMock()
        with (
            patch("services.retrain_trigger.record_interaction", return_value=True),
            patch("tasks.sync_tasks.retrain_models_task") as m_retrain,
        ):
            m_retrain.delay = mock_delay
            resp = await client.post(
                "/api/recommendations/tracking/interacted",
                json={"delivered_id": delivered.id, "interaction_type": "click"},
            )
        assert resp.status_code == 200
        mock_delay.assert_called_once_with(trigger="feedback_signal")

    async def test_interaction_does_not_fire_a_retrain_below_the_threshold(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=854, name="Interacted Below Threshold")
        delivered = make_recommendation_delivered(db, user, game)

        mock_delay = MagicMock()
        with (
            patch("services.retrain_trigger.record_interaction", return_value=False),
            patch("tasks.sync_tasks.retrain_models_task") as m_retrain,
        ):
            m_retrain.delay = mock_delay
            resp = await client.post(
                "/api/recommendations/tracking/interacted",
                json={"delivered_id": delivered.id, "interaction_type": "click"},
            )
        assert resp.status_code == 200
        mock_delay.assert_not_called()
