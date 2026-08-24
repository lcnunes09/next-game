"""
Browsing the master game database.

The catalog used to filter out anything already in the library. That made a game
you own indistinguishable from one the database has never heard of — searching
for it returned nothing, which reads as "we don't have it". Owned games are now
returned and marked with `in_library` instead.
"""
import pytest
from httpx import AsyncClient

from tests.conftest import (
    DEFAULT_STEAM_ID,
    as_platform_user,
    make_game,
    make_user,
    make_user_game,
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
