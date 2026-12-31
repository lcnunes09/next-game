"""Integration tests for GET /api/achievements/hub."""
from datetime import datetime, timezone

from httpx import AsyncClient

from models import (
    Game,
    PlatformAccount,
    UserGame,
    UserGameAchievement,
    UserGameSource,
)
from tests.conftest import make_game, make_user, make_user_game


def _add_source(
    db,
    user_game: UserGame,
    platform: str,
    *,
    achievements_unlocked: int = 0,
    achievements_total: int = 0,
    completion_pct: float = 0.0,
    points_earned: int | None = None,
    points_total: int | None = None,
    platform_extra: dict | None = None,
) -> UserGameSource:
    source = UserGameSource(
        user_game_id=user_game.id,
        platform=platform,
        format="digital",
        achievements_unlocked=achievements_unlocked,
        achievements_total=achievements_total,
        completion_pct=completion_pct,
        points_earned=points_earned,
        points_total=points_total,
        platform_extra=platform_extra,
    )
    db.add(source)
    db.flush()
    return source


def _add_achievement(
    db,
    source: UserGameSource,
    external_key: str,
    *,
    name: str,
    unlocked: bool = True,
    unlocked_at: datetime | None = None,
    rarity_pct: float | None = None,
    points: int | None = None,
    is_rare: bool | None = None,
    is_base_game: bool | None = True,
    set_id: str | None = None,
    set_name: str | None = None,
    trophy_type: str | None = None,
    icon_url: str | None = None,
) -> UserGameAchievement:
    ach = UserGameAchievement(
        user_game_source_id=source.id,
        external_key=external_key,
        name=name,
        description=f"Desc for {name}",
        unlocked=unlocked,
        unlocked_at=unlocked_at,
        rarity_pct=rarity_pct,
        points=points,
        is_rare=is_rare,
        is_base_game=is_base_game,
        set_id=set_id,
        set_name=set_name,
        trophy_type=trophy_type,
        icon_url=icon_url,
    )
    db.add(ach)
    db.flush()
    return ach


def _seed_hub_fixture(db):
    user = make_user(db)
    db.add(
        PlatformAccount(
            user_id=user.id,
            platform="playstation",
            platform_user_id="psn-123",
            trophy_level=312,
        )
    )

    # Other user's data must never leak into current_user's hub.
    other = make_user(db, steam_id="76561198000000099")
    other_game = make_game(db, steam_appid=99999, name="Other User Game")
    other_ug = make_user_game(db, other, other_game, status="played")
    other_src = _add_source(
        db,
        other_ug,
        "xbox",
        achievements_unlocked=50,
        achievements_total=50,
        completion_pct=100.0,
        points_earned=1000,
        points_total=1000,
        platform_extra={"mythic_unlocked": True},
    )
    _add_achievement(
        db,
        other_src,
        "other_ach",
        name="Should Not Appear",
        unlocked_at=datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc),
        rarity_pct=0.1,
        points=100,
        is_rare=True,
    )

    # PlayStation (PS5) game with base + DLC groups and tier counts.
    ps_game = make_game(db, steam_appid=None, name="Astro Bot")
    ps_game.header_image = "https://example.com/astro.jpg"
    ps_ug = make_user_game(db, user, ps_game, status="played")
    ps_src = _add_source(
        db,
        ps_ug,
        "ps5",
        achievements_unlocked=42,
        achievements_total=45,
        completion_pct=93.3,
        points_earned=1200,
        points_total=1350,
        platform_extra={
            "earned_tiers": {"platinum": 1, "gold": 3, "silver": 8, "bronze": 30},
            "defined_tiers": {"platinum": 1, "gold": 3, "silver": 10, "bronze": 31},
        },
    )
    _add_achievement(
        db,
        ps_src,
        "ps_plat",
        name="I Am Astro Bot",
        unlocked_at=datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc),
        rarity_pct=4.5,
        points=300,
        is_rare=True,
        is_base_game=True,
        set_id="default",
        set_name="Base Game",
        trophy_type="platinum",
    )
    _add_achievement(
        db,
        ps_src,
        "ps_dlc",
        name="Speedrun Star",
        unlocked=False,
        rarity_pct=12.0,
        points=15,
        is_rare=False,
        is_base_game=False,
        set_id="001",
        set_name="Stellar Speedway",
        trophy_type="bronze",
    )

    # Xbox game with mythic_unlocked=True even though overall completion < 100% (DLC added).
    xb_game = make_game(db, steam_appid=None, name="Halo Infinite")
    xb_game.header_image = "https://example.com/halo.jpg"
    xb_ug = make_user_game(db, user, xb_game, status="playing")
    xb_src = _add_source(
        db,
        xb_ug,
        "xbox",
        achievements_unlocked=100,
        achievements_total=120,
        completion_pct=83.3,
        points_earned=1500,
        points_total=2000,
        platform_extra={
            "mythic_unlocked": True,
            "mythic_unlocked_at": "2026-12-10T18:00:00+00:00",
        },
    )
    _add_achievement(
        db,
        xb_src,
        "xb_rare",
        name="LASO Master",
        unlocked_at=datetime(2026, 12, 25, 9, 0, tzinfo=timezone.utc),
        rarity_pct=1.2,
        points=100,
        is_rare=True,
        is_base_game=True,
    )

    # Steam game completed 100% base + DLC set.
    st_game = make_game(db, steam_appid=1091500, name="Hades")
    st_game.header_image = "https://example.com/hades.jpg"
    st_ug = make_user_game(db, user, st_game, status="played")
    st_src = _add_source(
        db,
        st_ug,
        "steam",
        achievements_unlocked=49,
        achievements_total=49,
        completion_pct=100.0,
    )
    _add_achievement(
        db,
        st_src,
        "st_latest",
        name="Skelly's Prize",
        unlocked_at=datetime(2026, 12, 28, 22, 0, tzinfo=timezone.utc),
        rarity_pct=8.4,
        is_rare=True,
        is_base_game=True,
        set_id="base",
    )
    _add_achievement(
        db,
        st_src,
        "st_dlc",
        name="Underworld Encore",
        unlocked=True,
        unlocked_at=datetime(2026, 12, 15, 14, 0, tzinfo=timezone.utc),
        rarity_pct=6.1,
        is_rare=True,
        is_base_game=False,
        set_id="dlc_1",
        set_name="Encore Pack",
    )

    # Steam game with NO unlock timestamps (must sort last).
    st_old = make_game(db, steam_appid=620, name="Portal 2")
    st_old_ug = make_user_game(db, user, st_old, status="backlog")
    _add_source(
        db,
        st_old_ug,
        "steam",
        achievements_unlocked=10,
        achievements_total=51,
        completion_pct=19.6,
    )

    # Nintendo Switch game — must be excluded completely from counts and rows.
    sw_game = make_game(db, steam_appid=None, name="Zelda TOTK")
    sw_ug = make_user_game(db, user, sw_game, status="played")
    _add_source(
        db,
        sw_ug,
        "switch",
        achievements_unlocked=0,
        achievements_total=0,
        completion_pct=0.0,
    )

    db.commit()
    return user, ps_game, xb_game, st_game, st_old, sw_game


async def test_hub_requires_auth():
    from httpx import ASGITransport
    from main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anon:
        res = await anon.get("/api/achievements/hub")
    assert res.status_code == 401


async def test_hub_empty_account(client: AsyncClient, db):
    make_user(db)
    db.commit()

    res = await client.get("/api/achievements/hub")
    assert res.status_code == 200
    body = res.json()
    assert body["active_platform"] is None
    assert body["games"] == []
    assert body["total_games"] == 0
    assert body["highlights"]["latest"] is None
    assert body["highlights"]["rarest"] is None
    assert body["summaries"]["playstation"]["trophy_level"] is None
    assert body["summaries"]["xbox"]["total_gamerscore"] == 0
    assert body["summaries"]["steam"]["base_100_count"] == 0


async def test_hub_summaries_sorting_and_switch_exclusion(client: AsyncClient, db):
    _user, ps_game, xb_game, st_game, st_old, sw_game = _seed_hub_fixture(db)

    res = await client.get("/api/achievements/hub")
    assert res.status_code == 200
    body = res.json()

    assert body["active_platform"] is None
    assert body["total_games"] == 4
    game_names = [g["name"] for g in body["games"]]
    assert game_names == [st_game.name, xb_game.name, ps_game.name, st_old.name]
    assert sw_game.name not in game_names
    assert "Other User Game" not in game_names

    # PlayStation summary aggregates trophy_level + tier counts.
    ps_sum = body["summaries"]["playstation"]
    assert ps_sum["trophy_level"] == 312
    assert ps_sum["platinum"] == 1
    assert ps_sum["gold"] == 3
    assert ps_sum["silver"] == 8
    assert ps_sum["bronze"] == 30
    assert ps_sum["total_trophies"] == 42
    assert ps_sum["game_count"] == 1

    # Xbox summary returns gamerscore, milestone target, total achievements, mythic count.
    xb_sum = body["summaries"]["xbox"]
    assert xb_sum["total_gamerscore"] == 1500
    assert xb_sum["milestone_target"] > xb_sum["total_gamerscore"]
    assert xb_sum["total_achievements"] == 100
    assert xb_sum["mythic_count"] == 1
    assert xb_sum["game_count"] == 1

    # Xbox game card preserves mythic_unlocked even though completion < 100%.
    xb_card = next(g for g in body["games"] if g["game_id"] == xb_game.id)
    assert xb_card["mythic_unlocked"] is True
    assert xb_card["completion_pct"] < 100.0

    # Steam summary returns base_100_count, dlc_sets_done, sets_total, rare_count.
    # Hades contributes base + 1 DLC set; Portal 2 contributes its base set.
    st_sum = body["summaries"]["steam"]
    assert st_sum["base_100_count"] == 1
    assert st_sum["dlc_sets_done"] == 1
    assert st_sum["sets_total"] == 3
    assert st_sum["rare_count"] == 2
    assert st_sum["game_count"] == 2

    # Unfiltered highlights pick latest across all platforms (Hades) and rarest (Halo).
    assert body["highlights"]["latest"]["name"] == "Skelly's Prize"
    assert body["highlights"]["latest"]["platform"] == "steam"
    assert body["highlights"]["rarest"]["name"] == "LASO Master"
    assert body["highlights"]["rarest"]["platform"] == "xbox"


async def test_hub_platform_filter_updates_games_and_highlights(client: AsyncClient, db):
    _seed_hub_fixture(db)

    res = await client.get("/api/achievements/hub?platform=playstation")
    assert res.status_code == 200
    body = res.json()

    assert body["active_platform"] == "playstation"
    assert body["total_games"] == 1
    assert [g["name"] for g in body["games"]] == ["Astro Bot"]
    assert body["highlights"]["latest"]["name"] == "I Am Astro Bot"
    assert body["highlights"]["rarest"]["name"] == "I Am Astro Bot"
    # Summaries stay full-account totals so all 3 cards remain informative.
    assert body["summaries"]["xbox"]["total_gamerscore"] == 1500
    assert body["summaries"]["steam"]["base_100_count"] == 1


async def test_hub_invalid_platform_returns_422(client: AsyncClient, db):
    make_user(db)
    db.commit()

    res = await client.get("/api/achievements/hub?platform=switch")
    assert res.status_code == 422


async def test_hub_tie_breaker_sorts_alphabetically_and_paginates(client: AsyncClient, db):
    user = make_user(db)

    # Three Steam games with no unlock timestamps and identical completion_pct must sort A->Z.
    for steam_appid, name in [(201, "Zelda-like Indie"), (202, "Alpha Indie"), (203, "Middle Indie")]:
        g = make_game(db, steam_appid=steam_appid, name=name)
        ug = make_user_game(db, user, g, status="backlog")
        _add_source(
            db,
            ug,
            "steam",
            achievements_unlocked=5,
            achievements_total=10,
            completion_pct=50.0,
        )
    db.commit()

    page1 = await client.get("/api/achievements/hub?page=1&page_size=2")
    assert page1.status_code == 200
    body1 = page1.json()
    assert body1["total_games"] == 3
    assert body1["page"] == 1
    assert body1["page_size"] == 2
    assert [g["name"] for g in body1["games"]] == ["Alpha Indie", "Middle Indie"]

    page2 = await client.get("/api/achievements/hub?page=2&page_size=2")
    assert page2.status_code == 200
    body2 = page2.json()
    assert body2["total_games"] == 3
    assert body2["page"] == 2
    assert body2["page_size"] == 2
    assert [g["name"] for g in body2["games"]] == ["Zelda-like Indie"]
