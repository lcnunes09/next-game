"""Integration tests for GET /api/achievements/game/{game_id}."""
from datetime import datetime, timezone

from httpx import AsyncClient

from models import UserGame, UserGameAchievement, UserGameSource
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
    is_base_game: bool | None = None,
    set_id: str | None = None,
    set_name: str | None = None,
    trophy_type: str | None = None,
    trophy_group_id: str | None = None,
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
        trophy_group_id=trophy_group_id,
        icon_url=icon_url,
    )
    db.add(ach)
    db.flush()
    return ach


async def test_game_achievements_playstation_sets_and_tiers(
    client: AsyncClient, db
):
    user = make_user(db)
    game = make_game(db, name="Returnal", steam_appid=None)
    ug = make_user_game(db, user, game)
    src = _add_source(
        db,
        ug,
        "ps5",
        achievements_unlocked=3,
        achievements_total=4,
        completion_pct=75.0,
        platform_extra={
            "earned_tiers": {"platinum": 1, "gold": 1, "silver": 0, "bronze": 1},
            "trophy_groups": {"default": "Base Game", "001": "Ascension"},
        },
    )
    _add_achievement(
        db,
        src,
        "p_plat",
        name="Helios",
        unlocked=True,
        unlocked_at=datetime(2026, 2, 10, 12, 0, tzinfo=timezone.utc),
        rarity_pct=2.1,
        points=300,
        is_rare=True,
        is_base_game=True,
        set_id="default",
        set_name="Base Game",
        trophy_type="platinum",
        trophy_group_id="default",
        icon_url="https://example.com/plat.png",
    )
    _add_achievement(
        db,
        src,
        "p_gold",
        name="Atropos",
        unlocked=True,
        unlocked_at=datetime(2026, 2, 9, 12, 0, tzinfo=timezone.utc),
        rarity_pct=8.5,
        points=90,
        is_rare=True,
        is_base_game=True,
        set_id="default",
        set_name="Base Game",
        trophy_type="gold",
        trophy_group_id="default",
    )
    _add_achievement(
        db,
        src,
        "p_dlc_1",
        name="Tower Climber",
        unlocked=True,
        unlocked_at=datetime(2026, 2, 11, 12, 0, tzinfo=timezone.utc),
        rarity_pct=15.0,
        points=15,
        is_rare=False,
        is_base_game=False,
        set_id="001",
        set_name="Ascension",
        trophy_type="bronze",
        trophy_group_id="001",
    )
    _add_achievement(
        db,
        src,
        "p_dlc_2",
        name="Endless Descent",
        unlocked=False,
        rarity_pct=4.0,
        points=30,
        is_rare=True,
        is_base_game=False,
        set_id="001",
        set_name="Ascension",
        trophy_type="silver",
        trophy_group_id="001",
    )
    db.commit()

    resp = await client.get(f"/api/achievements/game/{game.id}")
    assert resp.status_code == 200
    data = resp.json()

    assert data["game_id"] == game.id
    assert data["has_achievement_system"] is True
    assert data["is_switch_only"] is False
    assert len(data["platforms"]) == 1

    ps = data["platforms"][0]
    assert ps["platform"] == "playstation"
    assert ps["console_platform"] == "ps5"
    assert ps["platinum"] == 1
    assert ps["gold"] == 1
    assert ps["silver"] == 0
    assert ps["bronze"] == 1
    assert ps["base_unlocked"] == 2
    assert ps["base_total"] == 2
    assert ps["dlc_unlocked"] == 1
    assert ps["dlc_total"] == 2
    assert ps["base_100"] is True
    assert ps["has_set_grouping"] is True
    assert len(ps["sets"]) == 2
    assert ps["sets"][0]["set_id"] == "default"
    assert ps["sets"][0]["set_name"] == "Base Game"
    assert ps["sets"][0]["is_base_game"] is True
    assert ps["sets"][0]["completion_pct"] == 100.0
    assert ps["sets"][1]["set_id"] == "001"
    assert ps["sets"][1]["set_name"] == "Ascension"
    assert ps["sets"][1]["is_base_game"] is False
    assert ps["sets"][1]["unlocked"] == 1
    assert ps["sets"][1]["total"] == 2
    assert ps["rarest_achievement"]["name"] == "Helios"
    assert ps["rarest_achievement"]["rarity_pct"] == 2.1
    assert ps["rarest_achievement"]["icon_url"] == "https://example.com/plat.png"
    assert ps["latest_achievement"]["name"] == "Tower Climber"


async def test_game_achievements_xbox_mythic(
    client: AsyncClient, db
):
    user = make_user(db)
    game = make_game(db, name="Halo Infinite", steam_appid=None)
    ug = make_user_game(db, user, game)
    mythic_iso = "2026-01-20T18:30:00+00:00"
    src = _add_source(
        db,
        ug,
        "xbox",
        achievements_unlocked=2,
        achievements_total=3,
        completion_pct=66.7,
        points_earned=1000,
        points_total=1250,
        platform_extra={
            "mythic_unlocked": True,
            "mythic_unlocked_at": mythic_iso,
        },
    )
    _add_achievement(
        db,
        src,
        "xb_1",
        name="Legend",
        unlocked=True,
        unlocked_at=datetime(2026, 1, 20, 18, 30, tzinfo=timezone.utc),
        rarity_pct=5.2,
        points=100,
        is_rare=True,
        is_base_game=True,
        set_id="base",
        set_name="Base Game",
    )
    db.commit()

    resp = await client.get(f"/api/achievements/game/{game.id}")
    assert resp.status_code == 200
    data = resp.json()
    xb = data["platforms"][0]
    assert xb["platform"] == "xbox"
    assert xb["mythic_unlocked"] is True
    assert xb["mythic_unlocked_at"] == "2026-01-20T18:30:00Z"
    assert xb["points_earned"] == 1000
    assert xb["points_total"] == 1250
    assert xb["achievements"][0]["points"] == 100
    assert xb["achievements"][0]["rarity_pct"] == 5.2


async def test_game_achievements_steam_flat_fallback(
    client: AsyncClient, db
):
    user = make_user(db)
    game = make_game(db, name="Hades", steam_appid=1145360)
    ug = make_user_game(db, user, game)
    src = _add_source(
        db,
        ug,
        "steam",
        achievements_unlocked=1,
        achievements_total=2,
        completion_pct=50.0,
    )
    _add_achievement(
        db,
        src,
        "st_1",
        name="Escaped Tartarus",
        unlocked=True,
        unlocked_at=datetime(2026, 3, 1, 10, 0, tzinfo=timezone.utc),
        rarity_pct=42.5,
        is_rare=False,
        is_base_game=None,
        set_id=None,
        set_name=None,
    )
    _add_achievement(
        db,
        src,
        "st_2",
        name="Skelly's Prize",
        unlocked=False,
        rarity_pct=3.1,
        is_rare=True,
        is_base_game=None,
        set_id=None,
        set_name=None,
    )
    db.commit()

    resp = await client.get(f"/api/achievements/game/{game.id}")
    assert resp.status_code == 200
    data = resp.json()
    st = data["platforms"][0]
    assert st["platform"] == "steam"
    assert st["has_set_grouping"] is False
    assert st["sets"] == []
    assert len(st["achievements"]) == 2
    assert st["achievements"][0]["name"] == "Escaped Tartarus"
    assert st["achievements"][1]["name"] == "Skelly's Prize"
    assert st["latest_achievement"]["name"] == "Escaped Tartarus"
    assert st["rarest_achievement"]["name"] == "Escaped Tartarus"


async def test_game_achievements_switch_only_and_404(
    client: AsyncClient, db
):
    user = make_user(db)
    switch_game = make_game(db, name="Zelda TotK", steam_appid=None)
    ug = make_user_game(db, user, switch_game)
    _add_source(db, ug, "switch")
    db.commit()

    resp = await client.get(f"/api/achievements/game/{switch_game.id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["has_achievement_system"] is False
    assert data["is_switch_only"] is True
    assert data["platforms"] == []

    missing = await client.get("/api/achievements/game/999999")
    assert missing.status_code == 404


async def test_xbox_mythic_heuristic_applies_live_in_game_and_hub_responses(
    client: AsyncClient, db
):
    user = make_user(db)
    game = make_game(db, name="DLC Complete Title", steam_appid=None)
    ug = make_user_game(db, user, game)
    _add_source(
        db,
        ug,
        "xbox",
        achievements_unlocked=71,
        achievements_total=74,
        completion_pct=95.9,
        points_earned=1650,
        points_total=2000,
        platform_extra=None,
    )
    other = make_game(db, name="Partial Xbox Title", steam_appid=None)
    ug_other = make_user_game(db, user, other)
    _add_source(
        db,
        ug_other,
        "xbox",
        achievements_unlocked=40,
        achievements_total=44,
        completion_pct=90.9,
        points_earned=800,
        points_total=1000,
        platform_extra=None,
    )
    db.commit()

    detail_resp = await client.get(f"/api/achievements/game/{game.id}")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["platforms"][0]["mythic_unlocked"] is True

    other_resp = await client.get(f"/api/achievements/game/{other.id}")
    assert other_resp.status_code == 200
    assert other_resp.json()["platforms"][0]["mythic_unlocked"] is False

    hub_resp = await client.get("/api/achievements/hub?platform=xbox")
    assert hub_resp.status_code == 200
    hub = hub_resp.json()
    assert hub["summaries"]["xbox"]["mythic_count"] == 1
    by_id = {g["game_id"]: g for g in hub["games"]}
    assert by_id[game.id]["mythic_unlocked"] is True
    assert by_id[other.id]["mythic_unlocked"] is False


async def test_patch_xbox_mythic_toggle_and_reset(client: AsyncClient, db):
    user = make_user(db)
    game = make_game(db, name="Toggleable Xbox Game", steam_appid=None)
    ug = make_user_game(db, user, game)
    src = _add_source(
        db,
        ug,
        "xbox",
        achievements_unlocked=71,
        achievements_total=74,
        completion_pct=95.9,
        points_earned=1650,
        points_total=2000,
        platform_extra=None,
    )
    db.commit()

    # Override heuristic to False
    resp_false = await client.patch(
        f"/api/achievements/game/{game.id}/mythic",
        json={"mythic_unlocked": False},
    )
    assert resp_false.status_code == 200
    body_false = resp_false.json()
    assert body_false["game_id"] == game.id
    assert body_false["mythic_unlocked"] is False
    assert body_false["mythic_manual"] is False

    # Confirm live GET /game and GET /hub honor mythic_manual=False
    detail_resp = await client.get(f"/api/achievements/game/{game.id}")
    assert detail_resp.json()["platforms"][0]["mythic_unlocked"] is False
    assert detail_resp.json()["platforms"][0]["mythic_manual"] is False

    hub_resp = await client.get("/api/achievements/hub?platform=xbox")
    assert hub_resp.json()["summaries"]["xbox"]["mythic_count"] == 0

    # Reset to auto (null) -> heuristic brings Mythic back to True
    resp_reset = await client.patch(
        f"/api/achievements/game/{game.id}/mythic",
        json={"mythic_unlocked": None},
    )
    assert resp_reset.status_code == 200
    body_reset = resp_reset.json()
    assert body_reset["mythic_unlocked"] is True
    assert body_reset["mythic_manual"] is None

    db.refresh(src)
    assert "mythic_manual" not in (src.platform_extra or {})

    # Explicitly force True
    resp_true = await client.patch(
        f"/api/achievements/game/{game.id}/mythic",
        json={"mythic_unlocked": True},
    )
    assert resp_true.status_code == 200
    assert resp_true.json()["mythic_unlocked"] is True
    assert resp_true.json()["mythic_manual"] is True


async def test_patch_xbox_mythic_404_for_non_xbox_and_unowned(client: AsyncClient, db):
    user = make_user(db)
    steam_game = make_game(db, name="Steam Only", steam_appid=999)
    ug = make_user_game(db, user, steam_game)
    _add_source(db, ug, "steam", achievements_unlocked=5, achievements_total=10)
    db.commit()

    resp_steam = await client.patch(
        f"/api/achievements/game/{steam_game.id}/mythic",
        json={"mythic_unlocked": True},
    )
    assert resp_steam.status_code == 404

    resp_missing = await client.patch(
        "/api/achievements/game/999999/mythic",
        json={"mythic_unlocked": True},
    )
    assert resp_missing.status_code == 404


async def test_patch_xbox_mythic_requires_auth():
    from httpx import ASGITransport
    from main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anon:
        resp = await anon.patch(
            "/api/achievements/game/1/mythic",
            json={"mythic_unlocked": True},
        )
    assert resp.status_code == 401
