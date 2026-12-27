"""
Browsing the master game database.

The catalog used to filter out anything already in the library. That made a game
you own indistinguishable from one the database has never heard of — searching
for it returned nothing, which reads as "we don't have it". Owned games are now
returned and marked with `in_library` instead.
"""
from unittest.mock import patch, AsyncMock

import pytest
from httpx import AsyncClient

import platforms
from services.rate_limiter import Lane, RateLimitTimeout
from tests.conftest import (
    DEFAULT_STEAM_ID,
    as_platform_user,
    make_game,
    make_user,
    make_user_game,
    make_user_game_source,
)


@pytest.mark.asyncio
class TestOwnedGamesAreMarkedNotHidden:
    async def test_a_game_in_the_library_is_still_returned(self, client: AsyncClient, db):
        user = make_user(db)
        owned = make_game(db, steam_appid=1551360, name="Forza Horizon 5")
        make_user_game(db, user, owned, status="playing", playtime_minutes=600)

        response = await client.get("/api/catalog", params={"search": "Forza"})

        assert response.status_code == 200
        names = [row["game"]["name"] for row in response.json()]
        assert "Forza Horizon 5" in names

    async def test_it_is_flagged_as_owned(self, client: AsyncClient, db):
        user = make_user(db)
        owned = make_game(db, steam_appid=1551360, name="Forza Horizon 5")
        make_user_game(db, user, owned, status="playing", playtime_minutes=600)

        response = await client.get("/api/catalog", params={"search": "Forza"})

        row = next(r for r in response.json() if r["game"]["name"] == "Forza Horizon 5")
        assert row["in_library"] is True

    async def test_an_unowned_game_is_not_flagged(self, client: AsyncClient, db):
        make_user(db)
        make_game(db, steam_appid=730, name="Counter-Strike 2")

        response = await client.get("/api/catalog", params={"search": "Counter"})

        row = next(r for r in response.json() if r["game"]["name"] == "Counter-Strike 2")
        assert row["in_library"] is False
        assert row["status"] == "catalog"
        assert row["id"] == 0

    async def test_searching_for_a_game_you_own_finds_it(self, client: AsyncClient, db):
        """The symptom that started this: the search looked like a miss."""
        user = make_user(db)
        game = make_game(db, steam_appid=1551360, name="Clair Obscur: Expedition 33")
        make_user_game(db, user, game)

        response = await client.get("/api/catalog", params={"search": "clair obscur"})

        assert len(response.json()) == 1


@pytest.mark.asyncio
class TestOwnedRowsCarryRealLibraryValues:
    async def test_status_playtime_and_rating_come_from_the_library(
        self, client: AsyncClient, db
    ):
        user = make_user(db)
        game = make_game(db, steam_appid=1551360, name="Forza Horizon 5")
        make_user_game(
            db, user, game, status="playing", playtime_minutes=742,
            personal_rating=8, is_favorite=True,
        )

        row = next(
            r for r in (await client.get("/api/catalog", params={"search": "Forza"})).json()
            if r["game"]["name"] == "Forza Horizon 5"
        )

        assert row["status"] == "playing"
        assert row["playtime_minutes"] == 742
        assert row["personal_rating"] == 8
        assert row["is_favorite"] is True
        assert row["id"] != 0

    async def test_achievement_percentage_is_computed(self, client: AsyncClient, db):
        from models import UserGame

        user = make_user(db)
        game = make_game(db, steam_appid=1551360, name="Forza Horizon 5")
        entry = make_user_game(db, user, game)
        entry.achievement_count = 50
        entry.achievement_unlocked = 20
        db.commit()

        row = next(
            r for r in (await client.get("/api/catalog", params={"search": "Forza"})).json()
            if r["game"]["name"] == "Forza Horizon 5"
        )

        assert row["achievements_percentage"] == 40.0

    async def test_a_game_with_no_achievements_does_not_divide_by_zero(
        self, client: AsyncClient, db
    ):
        make_user(db)
        make_game(db, steam_appid=730, name="Counter-Strike 2")

        row = (await client.get("/api/catalog", params={"search": "Counter"})).json()[0]

        assert row["achievements_percentage"] == 0.0


@pytest.mark.asyncio
class TestOwnershipIsPerUser:
    async def test_another_users_library_does_not_mark_your_catalog(
        self, client: AsyncClient, db
    ):
        """
        The join is filtered by user id. Without that filter, any game *someone*
        owned would show as owned to everybody.
        """
        other = make_user(db, steam_id="76561198000000123", name="Someone Else")
        game = make_game(db, steam_appid=1551360, name="Forza Horizon 5")
        make_user_game(db, other, game, status="playing")
        make_user(db)  # the requesting user, who owns nothing

        row = next(
            r for r in (await client.get("/api/catalog", params={"search": "Forza"})).json()
            if r["game"]["name"] == "Forza Horizon 5"
        )

        assert row["in_library"] is False
        assert row["status"] == "catalog"

    async def test_each_user_sees_their_own_ownership(self, client: AsyncClient, db):
        owner = make_user(db, steam_id="76561198000000123", name="Owner")
        game = make_game(db, steam_appid=1551360, name="Forza Horizon 5")
        make_user_game(db, owner, game, status="played")
        make_user(db)

        as_owner = await client.get(
            "/api/catalog", params={"search": "Forza"},
            headers=as_platform_user("76561198000000123"),
        )

        row = next(r for r in as_owner.json() if r["game"]["name"] == "Forza Horizon 5")
        assert row["in_library"] is True
        assert row["status"] == "played"


@pytest.mark.asyncio
class TestPagination:
    async def test_limit_and_offset_still_work(self, client: AsyncClient, db):
        make_user(db)
        for i in range(5):
            make_game(db, steam_appid=1000 + i, name=f"Paged Game {i}")

        page = await client.get("/api/catalog", params={"search": "Paged", "limit": 2})
        assert len(page.json()) == 2

        rest = await client.get(
            "/api/catalog", params={"search": "Paged", "limit": 10, "offset": 2}
        )
        assert len(rest.json()) == 3

    async def test_one_row_per_game_even_when_owned(self, client: AsyncClient, db):
        """An outer join must not multiply rows."""
        user = make_user(db)
        game = make_game(db, steam_appid=1551360, name="Forza Horizon 5")
        make_user_game(db, user, game)

        rows = (await client.get("/api/catalog", params={"search": "Forza"})).json()

        assert len([r for r in rows if r["game"]["name"] == "Forza Horizon 5"]) == 1


@pytest.mark.asyncio
class TestCatalogSourcesField:
    """
    `sources` drives the ownership pills in GameDetailModal. Without it, an
    owned game opened from the catalog page (rather than /library) showed
    no pills at all — this dict is hand-built, not shaped by UserGameRead
    the way library.py's own responses are.
    """

    async def test_an_owned_row_carries_its_sources(self, client: AsyncClient, db):
        user = make_user(db)
        game = make_game(db, steam_appid=1551360, name="Forza Horizon 5")
        ug = make_user_game(db, user, game)
        make_user_game_source(db, ug, platforms.STEAM, format="physical")

        rows = (await client.get("/api/catalog", params={"search": "Forza"})).json()
        row = next(r for r in rows if r["game"]["name"] == "Forza Horizon 5")

        assert len(row["sources"]) == 1
        assert row["sources"][0]["platform"] == "steam"
        assert row["sources"][0]["format"] == "physical"

    async def test_an_unowned_row_has_an_empty_sources_list(self, client: AsyncClient, db):
        make_user(db)
        make_game(db, steam_appid=1551360, name="Forza Horizon 5")

        rows = (await client.get("/api/catalog", params={"search": "Forza"})).json()
        row = next(r for r in rows if r["game"]["name"] == "Forza Horizon 5")

        assert row["sources"] == []


@pytest.mark.asyncio
class TestCatalogWishlistField:
    """
    `is_wishlisted` drives the wishlist heart on catalog cards. Independent
    of `in_library`/`sources` — a game can be both owned and wishlisted at
    once (UserWishlist has no constraint against it), or wishlisted with
    no UserGame row at all (the common case: a game you don't own yet).
    """

    async def test_a_wishlisted_row_is_flagged(self, client: AsyncClient, db):
        from models import UserWishlist

        user = make_user(db)
        game = make_game(db, steam_appid=1551360, name="Forza Horizon 5")
        db.add(UserWishlist(user_id=user.id, game_id=game.id))
        db.commit()

        rows = (await client.get("/api/catalog", params={"search": "Forza"})).json()
        row = next(r for r in rows if r["game"]["name"] == "Forza Horizon 5")

        assert row["is_wishlisted"] is True

    async def test_an_unwishlisted_row_is_not_flagged(self, client: AsyncClient, db):
        make_user(db)
        make_game(db, steam_appid=1551360, name="Forza Horizon 5")

        rows = (await client.get("/api/catalog", params={"search": "Forza"})).json()
        row = next(r for r in rows if r["game"]["name"] == "Forza Horizon 5")

        assert row["is_wishlisted"] is False

    async def test_wishlisting_is_independent_of_owning(self, client: AsyncClient, db):
        """A game can be both owned and wishlisted at once — no exclusion
        between the two concepts."""
        from models import UserWishlist

        user = make_user(db)
        game = make_game(db, steam_appid=1551360, name="Forza Horizon 5")
        make_user_game(db, user, game)
        db.add(UserWishlist(user_id=user.id, game_id=game.id))
        db.commit()

        rows = (await client.get("/api/catalog", params={"search": "Forza"})).json()
        row = next(r for r in rows if r["game"]["name"] == "Forza Horizon 5")

        assert row["in_library"] is True
        assert row["is_wishlisted"] is True

    async def test_another_users_wishlist_does_not_leak(self, client: AsyncClient, db):
        from models import User, UserWishlist

        other_user = User(display_name="Someone Else", avatar_url="", profile_url="")
        db.add(other_user)
        db.commit()
        game = make_game(db, steam_appid=1551360, name="Forza Horizon 5")
        db.add(UserWishlist(user_id=other_user.id, game_id=game.id))
        db.commit()

        make_user(db)  # the requesting user, unrelated to the wishlist entry above
        rows = (await client.get("/api/catalog", params={"search": "Forza"})).json()
        row = next(r for r in rows if r["game"]["name"] == "Forza Horizon 5")

        assert row["is_wishlisted"] is False


@pytest.mark.asyncio
class TestCatalogFeedbackField:
    """
    `feedback_type` surfaces like/dislike given on this game from ANY
    source — a delivered recommendation, Discover, or catalog browsing
    itself — since RecommendationFeedback.recommendation_id is nullable and
    it's the same taste signal either way.
    """

    async def test_a_liked_row_is_flagged(self, client: AsyncClient, db):
        from models import RecommendationFeedback

        user = make_user(db)
        game = make_game(db, steam_appid=1551360, name="Forza Horizon 5")
        db.add(RecommendationFeedback(user_id=user.id, game_id=game.id, feedback_type="like"))
        db.commit()

        rows = (await client.get("/api/catalog", params={"search": "Forza"})).json()
        row = next(r for r in rows if r["game"]["name"] == "Forza Horizon 5")

        assert row["feedback_type"] == "like"

    async def test_a_disliked_row_is_flagged(self, client: AsyncClient, db):
        from models import RecommendationFeedback

        user = make_user(db)
        game = make_game(db, steam_appid=1551360, name="Forza Horizon 5")
        db.add(RecommendationFeedback(user_id=user.id, game_id=game.id, feedback_type="dislike"))
        db.commit()

        rows = (await client.get("/api/catalog", params={"search": "Forza"})).json()
        row = next(r for r in rows if r["game"]["name"] == "Forza Horizon 5")

        assert row["feedback_type"] == "dislike"

    async def test_a_row_with_no_feedback_is_null(self, client: AsyncClient, db):
        make_user(db)
        make_game(db, steam_appid=1551360, name="Forza Horizon 5")

        rows = (await client.get("/api/catalog", params={"search": "Forza"})).json()
        row = next(r for r in rows if r["game"]["name"] == "Forza Horizon 5")

        assert row["feedback_type"] is None

    async def test_a_soft_deleted_feedback_row_does_not_leak(self, client: AsyncClient, db):
        """removeFeedback soft-deletes (removed_at set) rather than deleting
        the row — an undone like/dislike must not still show as active."""
        from datetime import datetime, timezone
        from models import RecommendationFeedback

        user = make_user(db)
        game = make_game(db, steam_appid=1551360, name="Forza Horizon 5")
        db.add(RecommendationFeedback(
            user_id=user.id, game_id=game.id, feedback_type="like",
            removed_at=datetime.now(timezone.utc),
        ))
        db.commit()

        rows = (await client.get("/api/catalog", params={"search": "Forza"})).json()
        row = next(r for r in rows if r["game"]["name"] == "Forza Horizon 5")

        assert row["feedback_type"] is None

    async def test_a_dismiss_is_not_reported_as_feedback_type(self, client: AsyncClient, db):
        """"dismiss" isn't shown here — it's discover-only bookkeeping, not
        a like/dislike opinion to surface on a catalog card."""
        from models import RecommendationFeedback

        user = make_user(db)
        game = make_game(db, steam_appid=1551360, name="Forza Horizon 5")
        db.add(RecommendationFeedback(user_id=user.id, game_id=game.id, feedback_type="dismiss"))
        db.commit()

        rows = (await client.get("/api/catalog", params={"search": "Forza"})).json()
        row = next(r for r in rows if r["game"]["name"] == "Forza Horizon 5")

        assert row["feedback_type"] is None

    async def test_another_users_feedback_does_not_leak(self, client: AsyncClient, db):
        from models import RecommendationFeedback, User

        other_user = User(display_name="Someone Else", avatar_url="", profile_url="")
        db.add(other_user)
        db.commit()
        game = make_game(db, steam_appid=1551360, name="Forza Horizon 5")
        db.add(RecommendationFeedback(user_id=other_user.id, game_id=game.id, feedback_type="like"))
        db.commit()

        make_user(db)  # the requesting user, unrelated to the feedback above
        rows = (await client.get("/api/catalog", params={"search": "Forza"})).json()
        row = next(r for r in rows if r["game"]["name"] == "Forza Horizon 5")

        assert row["feedback_type"] is None


@pytest.mark.asyncio
class TestCatalogSubscriptionFilter:
    """
    subscription=gamepass/ps_plus lets the Library page browse the whole
    subscription catalog, not just games the user has already played —
    the reported gap: "Replaced" is on Game Pass but the user never played
    it, so it didn't show anywhere.
    """

    async def test_an_unowned_gamepass_game_appears_when_filtered(self, client: AsyncClient, db):
        import subscriptions
        from models import SubscriptionCatalogEntry

        make_user(db)
        game = make_game(db, steam_appid=None, name="Replaced")
        db.add(SubscriptionCatalogEntry(game_id=game.id, source=subscriptions.GAMEPASS_CONSOLE, user_id=None))
        db.commit()

        rows = (await client.get("/api/catalog", params={"subscription": "gamepass"})).json()
        row = next(r for r in rows if r["game"]["name"] == "Replaced")

        assert row["in_library"] is False
        assert row["subscription_sources"] == [subscriptions.GAMEPASS_CONSOLE]

    async def test_an_owned_gamepass_game_reports_its_real_values(self, client: AsyncClient, db):
        import subscriptions
        from models import SubscriptionCatalogEntry

        user = make_user(db)
        game = make_game(db, steam_appid=None, name="Avowed")
        ug = make_user_game(db, user, game, playtime_minutes=300, status="playing")
        make_user_game_source(db, ug, platforms.XBOX)
        db.add(SubscriptionCatalogEntry(game_id=game.id, source=subscriptions.GAMEPASS_CONSOLE, user_id=None))
        db.commit()

        rows = (await client.get("/api/catalog", params={"subscription": "gamepass"})).json()
        row = next(r for r in rows if r["game"]["name"] == "Avowed")

        assert row["in_library"] is True
        assert row["playtime_minutes"] == 300
        assert row["platforms"] == [platforms.XBOX]

    async def test_a_game_not_in_the_catalog_is_excluded_when_filtered(self, client: AsyncClient, db):
        make_user(db)
        make_game(db, steam_appid=1551360, name="Not On Game Pass")

        rows = (await client.get("/api/catalog", params={"subscription": "gamepass"})).json()

        assert all(r["game"]["name"] != "Not On Game Pass" for r in rows)

    async def test_gamepass_filter_includes_both_console_and_pc_tiers(self, client: AsyncClient, db):
        import subscriptions
        from models import SubscriptionCatalogEntry

        make_user(db)
        pc_only = make_game(db, steam_appid=None, name="PC Game Pass Only")
        db.add(SubscriptionCatalogEntry(game_id=pc_only.id, source=subscriptions.GAMEPASS_PC, user_id=None))
        db.commit()

        rows = (await client.get("/api/catalog", params={"subscription": "gamepass"})).json()

        assert any(r["game"]["name"] == "PC Game Pass Only" for r in rows)

    async def test_gamepass_filter_excludes_ea_play(self, client: AsyncClient, db):
        """EA Play stays its own distinct concept — not folded into "gamepass",
        matching the frontend's own gameMatchesSubscriptionFilter collapsing."""
        import subscriptions
        from models import SubscriptionCatalogEntry

        make_user(db)
        ea_play_only = make_game(db, steam_appid=None, name="EA Play Only")
        db.add(SubscriptionCatalogEntry(game_id=ea_play_only.id, source=subscriptions.GAMEPASS_EA_PLAY, user_id=None))
        db.commit()

        rows = (await client.get("/api/catalog", params={"subscription": "gamepass"})).json()

        assert all(r["game"]["name"] != "EA Play Only" for r in rows)

    async def test_another_users_ps_plus_entry_does_not_leak_in(self, client: AsyncClient, db):
        import subscriptions
        from models import SubscriptionCatalogEntry, User

        other_user = User(display_name="Someone Else", avatar_url="", profile_url="")
        db.add(other_user)
        db.commit()
        game = make_game(db, steam_appid=None, name="Someone Else's PS Plus Game")
        db.add(SubscriptionCatalogEntry(game_id=game.id, source=subscriptions.PS_PLUS, user_id=other_user.id))
        db.commit()

        make_user(db)
        rows = (await client.get("/api/catalog", params={"subscription": "ps_plus"})).json()

        assert all(r["game"]["name"] != "Someone Else's PS Plus Game" for r in rows)

    async def test_an_unrecognized_subscription_value_is_rejected(self, client: AsyncClient, db):
        make_user(db)
        response = await client.get("/api/catalog", params={"subscription": "nintendo-switch-online"})
        assert response.status_code == 400

    async def test_subscription_sources_is_reported_even_without_the_filter_param(self, client: AsyncClient, db):
        """A plain, unfiltered catalog browse still reports subscription
        membership per row — not gated behind the filter param itself."""
        import subscriptions
        from models import SubscriptionCatalogEntry

        make_user(db)
        game = make_game(db, steam_appid=1551360, name="Forza Horizon 5")
        db.add(SubscriptionCatalogEntry(game_id=game.id, source=subscriptions.GAMEPASS_CONSOLE, user_id=None))
        db.commit()

        rows = (await client.get("/api/catalog", params={"search": "Forza"})).json()
        row = next(r for r in rows if r["game"]["name"] == "Forza Horizon 5")

        assert row["subscription_sources"] == [subscriptions.GAMEPASS_CONSOLE]


@pytest.mark.asyncio
class TestAddCatalogGame:
    """
    POST /api/catalog/games — creates a catalog entry from a pasted Steam
    link, for a game the search box can't find at all. The escape hatch
    for "I own this on PS5 but it's not in the catalog yet."
    """

    async def test_creates_a_game_from_a_steam_url(self, client: AsyncClient, db):
        make_user(db)
        with patch(
            "api.catalog.fetch_steam_appdetails",
            return_value={"name": "Elden Ring", "header_image": "https://x/header.jpg"},
        ) as mocked:
            response = await client.post(
                "/api/catalog/games",
                json={"steam_url": "https://store.steampowered.com/app/1245620/ELDEN_RING/"},
            )

        assert response.status_code == 200
        data = response.json()
        assert data["name"] == "Elden Ring"
        assert data["steam_appid"] == 1245620
        assert data["header_image"] == "https://x/header.jpg"
        mocked.assert_called_once()

    async def test_accepts_a_bare_appid(self, client: AsyncClient, db):
        make_user(db)
        with patch(
            "api.catalog.fetch_steam_appdetails",
            return_value={"name": "Elden Ring", "header_image": None},
        ):
            response = await client.post("/api/catalog/games", json={"steam_url": "1245620"})

        assert response.status_code == 200
        assert response.json()["steam_appid"] == 1245620

    async def test_creates_a_game_platform_ref_for_future_steam_sync_matching(self, client: AsyncClient, db):
        from models import GamePlatformRef

        make_user(db)
        with patch(
            "api.catalog.fetch_steam_appdetails",
            return_value={"name": "Elden Ring", "header_image": None},
        ):
            await client.post("/api/catalog/games", json={"steam_url": "1245620"})

        ref = db.query(GamePlatformRef).filter(GamePlatformRef.platform_game_id == "1245620").first()
        assert ref is not None
        assert ref.platform == platforms.STEAM

    async def test_is_idempotent_for_an_appid_already_in_the_catalog(self, client: AsyncClient, db):
        make_user(db)
        make_game(db, steam_appid=1245620, name="Elden Ring")

        with patch("api.catalog.fetch_steam_appdetails") as mocked:
            response = await client.post("/api/catalog/games", json={"steam_url": "1245620"})

        assert response.status_code == 200
        assert response.json()["name"] == "Elden Ring"
        mocked.assert_not_called()  # already in the catalog — no Steam lookup needed

    async def test_rejects_text_with_no_appid_in_it(self, client: AsyncClient, db):
        make_user(db)
        with patch("api.catalog.fetch_steam_appdetails") as mocked:
            response = await client.post("/api/catalog/games", json={"steam_url": "not a steam link"})

        assert response.status_code == 400
        mocked.assert_not_called()

    async def test_returns_400_when_steam_has_nothing_for_that_appid(self, client: AsyncClient, db):
        make_user(db)
        with patch("api.catalog.fetch_steam_appdetails", return_value=None):
            response = await client.post("/api/catalog/games", json={"steam_url": "999999999"})

        assert response.status_code == 400

    async def test_returns_503_when_the_rate_limiter_times_out(self, client: AsyncClient, db):
        make_user(db)
        with patch("api.catalog.fetch_steam_appdetails", side_effect=RateLimitTimeout()):
            response = await client.post("/api/catalog/games", json={"steam_url": "1245620"})

        assert response.status_code == 503


@pytest.mark.asyncio
class TestSearchIgdbForCatalog:
    """
    GET /api/catalog/search-igdb — live IGDB search for "add a game",
    replacing having to paste a Steam link. Nothing is written to the
    database here; results are unmatched IGDB hits for the user to pick
    from before POST /api/catalog/games/from-igdb creates anything.
    """

    async def test_returns_shaped_results(self, client: AsyncClient, db):
        make_user(db)
        candidates = [{
            "id": 119133,
            "name": "Elden Ring",
            "cover": {"url": "//images.igdb.com/igdb/image/upload/t_thumb/abc.jpg"},
            "first_release_date": 1645833600,  # 2022-02-25
        }]
        with patch("api.catalog.search_igdb_candidates", new=AsyncMock(return_value=candidates)):
            response = await client.get("/api/catalog/search-igdb", params={"q": "Elden Ring"})

        assert response.status_code == 200
        data = response.json()
        assert data == [{
            "igdb_id": 119133,
            "name": "Elden Ring",
            "cover_image": "https://images.igdb.com/igdb/image/upload/t_cover_big/abc.jpg",
            "release_year": 2022,
        }]

    async def test_release_year_is_null_for_an_unreleased_game(self, client: AsyncClient, db):
        """The whole point of IGDB search over Steam search: an
        unreleased/announced title has no first_release_date at all, and
        nothing here filters it out."""
        make_user(db)
        candidates = [{"id": 999, "name": "Some Announced Sequel", "cover": None, "first_release_date": None}]
        with patch("api.catalog.search_igdb_candidates", new=AsyncMock(return_value=candidates)):
            response = await client.get("/api/catalog/search-igdb", params={"q": "Some Announced Sequel"})

        assert response.status_code == 200
        assert response.json()[0]["release_year"] is None

    async def test_uses_the_interactive_lane(self, client: AsyncClient, db):
        make_user(db)
        with patch("api.catalog.search_igdb_candidates", new=AsyncMock(return_value=[])) as mocked:
            await client.get("/api/catalog/search-igdb", params={"q": "Elden Ring"})

        assert mocked.call_args.kwargs["lane"] is Lane.INTERACTIVE

    async def test_returns_empty_list_for_blank_query_without_calling_igdb(self, client: AsyncClient, db):
        make_user(db)
        with patch("api.catalog.search_igdb_candidates", new=AsyncMock()) as mocked:
            response = await client.get("/api/catalog/search-igdb", params={"q": "  "})

        assert response.status_code == 200
        assert response.json() == []
        mocked.assert_not_called()

    async def test_rejects_a_query_under_the_minimum_length(self, client: AsyncClient, db):
        make_user(db)
        response = await client.get("/api/catalog/search-igdb", params={"q": "a"})
        assert response.status_code == 422

    async def test_returns_503_when_the_rate_limiter_times_out(self, client: AsyncClient, db):
        make_user(db)
        with patch("api.catalog.search_igdb_candidates", new=AsyncMock(side_effect=RateLimitTimeout())):
            response = await client.get("/api/catalog/search-igdb", params={"q": "Elden Ring"})

        assert response.status_code == 503


    async def test_returns_502_when_igdb_itself_fails(self, client: AsyncClient, db):
        """A failed lookup must not look like "no games match" to the user."""
        from api.igdb import IgdbUnavailable

        make_user(db)
        with patch("api.catalog.search_igdb_candidates", new=AsyncMock(side_effect=IgdbUnavailable("HTTP 401"))):
            response = await client.get("/api/catalog/search-igdb", params={"q": "Phantasy Star"})

        assert response.status_code == 502
        assert "IGDB" in response.json()["detail"]

    async def test_asks_for_strict_failure_handling(self, client: AsyncClient, db):
        make_user(db)
        with patch("api.catalog.search_igdb_candidates", new=AsyncMock(return_value=[])) as mocked:
            await client.get("/api/catalog/search-igdb", params={"q": "Phantasy Star"})

        assert mocked.call_args.kwargs["strict"] is True


@pytest.mark.asyncio
class TestAddCatalogGameFromIgdb:
    """
    POST /api/catalog/games/from-igdb — creates a catalog entry from a
    picked search-igdb result. Idempotent by igdb_id, the same shape as
    add_catalog_game's idempotency by steam_appid.
    """

    async def test_creates_a_game_from_an_igdb_id(self, client: AsyncClient, db):
        make_user(db)
        igdb_data = {"id": 119133, "name": "Elden Ring", "genres": [{"name": "RPG"}]}
        with patch("api.catalog.fetch_igdb_game", new=AsyncMock(return_value=igdb_data)):
            response = await client.post("/api/catalog/games/from-igdb", json={"igdb_id": 119133})

        assert response.status_code == 200
        data = response.json()
        assert data["name"] == "Elden Ring"
        assert data["igdb_id"] == 119133
        assert data["genres"] == ["RPG"]

    async def test_is_idempotent_for_an_igdb_id_already_in_the_catalog(self, client: AsyncClient, db):
        make_user(db)
        make_game(db, steam_appid=None, name="Elden Ring", igdb_id=119133)

        with patch("api.catalog.fetch_igdb_game", new=AsyncMock()) as mocked:
            response = await client.post("/api/catalog/games/from-igdb", json={"igdb_id": 119133})

        assert response.status_code == 200
        assert response.json()["name"] == "Elden Ring"
        mocked.assert_not_called()

    async def test_returns_404_when_igdb_has_nothing_for_that_id(self, client: AsyncClient, db):
        make_user(db)
        with patch("api.catalog.fetch_igdb_game", new=AsyncMock(return_value=None)):
            response = await client.post("/api/catalog/games/from-igdb", json={"igdb_id": 999999999})

        assert response.status_code == 404

    async def test_returns_502_when_igdb_cannot_answer(self, client: AsyncClient, db):
        from api.igdb import IgdbUnavailable

        make_user(db)
        with patch("api.catalog.fetch_igdb_game", new=AsyncMock(side_effect=IgdbUnavailable("down"))):
            response = await client.post("/api/catalog/games/from-igdb", json={"igdb_id": 119133})

        assert response.status_code == 502
        assert "unavailable" in response.json()["detail"]

    @pytest.mark.parametrize("reason,says_resting", [
        ("paused", True), ("daily_cap", True), ("breaker_open", True), ("throttled", False), ("sync_cap", False),
    ])
    async def test_a_held_back_lookup_says_whether_it_is_resting(self, client: AsyncClient, db, reason, says_resting):
        from services.call_policy import CallBlocked, HeldBack

        make_user(db)
        held = HeldBack(CallBlocked("igdb", reason))
        with patch("api.catalog.fetch_igdb_game", new=AsyncMock(side_effect=held)):
            response = await client.post("/api/catalog/games/from-igdb", json={"igdb_id": 119133})

        assert response.status_code == 503
        assert ("resting" in response.json()["detail"]) is says_resting

    async def test_a_held_back_search_says_it_is_resting(self, client: AsyncClient, db):
        from services.call_policy import CallBlocked, HeldBack

        make_user(db)
        held = HeldBack(CallBlocked("igdb", "paused"))
        with patch("api.catalog.search_igdb_candidates", new=AsyncMock(side_effect=held)):
            response = await client.get("/api/catalog/search-igdb", params={"q": "Elden Ring"})

        assert response.status_code == 503
        assert "resting" in response.json()["detail"]

    async def test_returns_503_when_the_rate_limiter_times_out(self, client: AsyncClient, db):
        make_user(db)
        with patch("api.catalog.fetch_igdb_game", new=AsyncMock(side_effect=RateLimitTimeout())):
            response = await client.post("/api/catalog/games/from-igdb", json={"igdb_id": 119133})

        assert response.status_code == 503


@pytest.mark.asyncio
class TestCatalogGameImageFields:
    """The catalog listing endpoint hand-builds its nested "game" dict
    rather than going through the GameRead schema — a real gap found live
    when igdb_cover_url was added and this endpoint's dict didn't get it,
    leaving GameCard with no portrait cover for every Catalog-page row.
    Regression coverage so a future image field addition can't repeat it
    silently."""

    async def test_includes_igdb_cover_url(self, client: AsyncClient, db):
        make_user(db)
        make_game(
            db, steam_appid=None, name="Has Cover", igdb_id=555,
            igdb_cover_url="https://images.igdb.com/igdb/image/upload/t_cover_big/abc.jpg",
        )

        response = await client.get("/api/catalog", params={"search": "Has Cover"})

        row = next(r for r in response.json() if r["game"]["name"] == "Has Cover")
        assert row["game"]["igdb_cover_url"] == "https://images.igdb.com/igdb/image/upload/t_cover_big/abc.jpg"

    async def test_includes_igdb_artwork_dimensions(self, client: AsyncClient, db):
        make_user(db)
        make_game(
            db, steam_appid=None, name="Has Artwork", igdb_id=556,
            igdb_artwork_url="https://images.igdb.com/igdb/image/upload/t_1080p/wide.jpg",
            igdb_artwork_width=1920, igdb_artwork_height=1080,
        )

        response = await client.get("/api/catalog", params={"search": "Has Artwork"})

        row = next(r for r in response.json() if r["game"]["name"] == "Has Artwork")
        assert row["game"]["igdb_artwork_url"] == "https://images.igdb.com/igdb/image/upload/t_1080p/wide.jpg"
        assert row["game"]["igdb_artwork_width"] == 1920
        assert row["game"]["igdb_artwork_height"] == 1080

    async def test_includes_igdb_platforms(self, client: AsyncClient, db):
        make_user(db)
        make_game(
            db, steam_appid=None, name="Has Platforms", igdb_id=557,
            igdb_platforms=["PC (Microsoft Windows)", "PlayStation 5"],
        )

        response = await client.get("/api/catalog", params={"search": "Has Platforms"})

        row = next(r for r in response.json() if r["game"]["name"] == "Has Platforms")
        assert row["game"]["igdb_platforms"] == ["PC (Microsoft Windows)", "PlayStation 5"]
