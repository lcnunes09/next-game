"""Integration tests for GET /api/wrap-up (specs/year-wrap-up.md)."""
from datetime import timedelta, date, datetime

from httpx import AsyncClient

from models import PlayChange, PlaytimeSnapshot, SwitchPlayDay, UserGameAchievement, UserGameSource
from tests.conftest import make_game, make_user, make_user_game, make_user_game_source

YEAR = date.today().year


def _played_game(db, user, name, appid, platform="steam", minutes=120, **game_kwargs):
    game = make_game(db, steam_appid=appid, name=name, **game_kwargs)
    ug = make_user_game(db, user, game, playtime_minutes=minutes, status="playing")
    source = make_user_game_source(db, ug, platform, playtime_minutes=minutes)
    source.last_played = datetime(YEAR, 1, 15)
    db.commit()
    return ug, source


async def test_empty_library_returns_twelve_cards_and_no_activity(client: AsyncClient):
    response = await client.get("/api/wrap-up")
    assert response.status_code == 200
    body = response.json()
    assert body["year"] == YEAR
    assert body["has_activity"] is False
    assert len(body["cards"]) == 12


async def test_played_game_shows_up_in_games_played(client: AsyncClient, db):
    user = make_user(db)
    _played_game(db, user, "Portal 2", 620, genres=["Puzzle"])
    body = (await client.get("/api/wrap-up")).json()
    cards = {c["id"]: c for c in body["cards"]}
    assert body["has_activity"] is True
    assert cards["games_played"]["data"]["count"] == 1
    assert cards["top_game"]["data"]["name"] == "Portal 2"
    # One game is below the word cloud's floor, so the card says so instead of drawing it.
    assert cards["taste"]["status"] == "no_data"
    assert "8 games with genres or tags" in cards["taste"]["note"]


async def test_hidden_games_are_left_out(client: AsyncClient, db):
    user = make_user(db)
    ug, _ = _played_game(db, user, "Secret", 1)
    ug.hidden = True
    db.commit()
    body = (await client.get("/api/wrap-up")).json()
    assert body["has_activity"] is False


async def test_platform_filter(client: AsyncClient, db):
    user = make_user(db)
    _played_game(db, user, "On Steam", 1, platform="steam")
    _played_game(db, user, "On Xbox", 2, platform="xbox")
    body = (await client.get("/api/wrap-up", params={"platforms": "xbox"})).json()
    games = {c["id"]: c for c in body["cards"]}["games_played"]["data"]
    assert body["platforms"] == ["xbox"]
    assert games["count"] == 1


async def test_unknown_platform_is_rejected(client: AsyncClient):
    response = await client.get("/api/wrap-up", params={"platforms": "atari"})
    assert response.status_code == 422


async def test_year_out_of_range_is_rejected(client: AsyncClient):
    assert (await client.get("/api/wrap-up", params={"year": 1999})).status_code == 422
    assert (await client.get("/api/wrap-up", params={"year": YEAR + 1})).status_code == 422


async def test_unlock_dates_feed_calendar_and_platinum(client: AsyncClient, db):
    user = make_user(db)
    _, source = _played_game(db, user, "Trophy Game", 3, platform="playstation")
    db.add_all([
        UserGameAchievement(user_game_source_id=source.id, external_key="a", unlocked=True,
                            unlocked_at=datetime(YEAR, 2, 1), trophy_type="platinum"),
        UserGameAchievement(user_game_source_id=source.id, external_key="b", unlocked=True,
                            unlocked_at=datetime(YEAR, 2, 2), trophy_type="gold"),
        UserGameAchievement(user_game_source_id=source.id, external_key="c", unlocked=False,
                            unlocked_at=None),
    ])
    db.commit()
    cards = {c["id"]: c for c in (await client.get("/api/wrap-up")).json()["cards"]}
    assert [g["name"] for g in cards["completion"]["data"]["platinum"]] == ["Trophy Game"]
    # Three dated days are below the calendar's floor, so no calendar is drawn.
    assert cards["calendar"]["status"] == "no_data"
    assert "20 days" in cards["calendar"]["note"]


async def test_other_years_are_not_mixed_in(client: AsyncClient, db):
    user = make_user(db)
    _played_game(db, user, "This Year", 4)
    body = (await client.get("/api/wrap-up", params={"year": YEAR - 1})).json()
    assert body["year"] == YEAR - 1
    assert body["has_activity"] is False


async def test_empty_platforms_value_means_no_filter(client: AsyncClient, db):
    user = make_user(db)
    _played_game(db, user, "Any", 9)
    body = (await client.get("/api/wrap-up", params={"platforms": ""})).json()
    assert body["platforms"] == ["playstation", "xbox", "steam", "nintendo"]
    assert body["has_activity"] is True


async def test_snapshots_and_switch_days_are_read(client: AsyncClient, db):
    user = make_user(db)
    ug, _ = _played_game(db, user, "Snap Game", 11)
    for week, minutes in ((date(YEAR, 1, 5), 60), (date(YEAR, 1, 12), 180)):
        db.add(PlaytimeSnapshot(user_id=user.id, game_id=ug.game_id, platform="steam",
                                week_start=week, playtime_minutes=minutes))
    zelda = make_game(db, steam_appid=None, name="Zelda")
    zug = make_user_game(db, user, zelda, playtime_minutes=0, status="playing")
    make_user_game_source(db, zug, "switch")
    for i in range(22):
        db.add(SwitchPlayDay(user_id=user.id, game_id=zelda.id, play_date=date(YEAR, 5, 1) + timedelta(days=2 * i)))
    db.commit()
    cards = {c["id"]: c for c in (await client.get("/api/wrap-up")).json()["cards"]}
    assert cards["total_hours"]["data"]["hours"] == 2.0
    assert cards["games_played"]["data"]["count"] == 2
    assert date(YEAR, 5, 3).isoformat() in cards["calendar"]["data"]["days"]


async def test_hidden_games_snapshots_are_not_counted(client: AsyncClient, db):
    user = make_user(db)
    ug, _ = _played_game(db, user, "Hidden", 12)
    ug.hidden = True
    for week, minutes in ((date(YEAR, 1, 5), 0), (date(YEAR, 1, 12), 600)):
        db.add(PlaytimeSnapshot(user_id=user.id, game_id=ug.game_id, platform="steam",
                                week_start=week, playtime_minutes=minutes))
    db.commit()
    cards = {c["id"]: c for c in (await client.get("/api/wrap-up")).json()["cards"]}
    assert cards["total_hours"]["status"] == "needs_data"


async def test_play_change_log_gives_monthly_hours_and_hides_hidden_games(client: AsyncClient, db):
    """Monthly hours come from the log (specs/year-wrap-up-truthful-data.md, Phase 5)."""
    user = make_user(db)
    ug, _ = _played_game(db, user, "Logged", 1)
    hidden, _ = _played_game(db, user, "Hidden", 2)
    hidden.hidden = True
    when = datetime(YEAR, 3, 10, 6, 0)
    for game_id, minutes in ((ug.game_id, 90), (hidden.game_id, 600)):
        db.add(PlayChange(user_id=user.id, game_id=game_id, platform="steam", observed_on=when.date(),
                          minutes_gained=minutes, window_start=when - timedelta(days=1),
                          days_since_check=1, recorded_at=when))
    db.commit()
    card = {c["id"]: c for c in (await client.get("/api/wrap-up")).json()["cards"]}["total_hours"]
    assert card["data"]["by_month"][2] == 1.5
    assert card["data"]["log_since"] == when.date().isoformat()


async def test_play_change_months_follow_the_owners_time_zone(client: AsyncClient, db):
    """A change seen at 03:00 UTC on 1 April is still 31 March in Los Angeles (specs/year-wrap-up-truthful-data.md)."""
    user = make_user(db)
    ug, _ = _played_game(db, user, "Late Night", 3)
    seen = datetime(YEAR, 4, 1, 3, 0)
    db.add(PlayChange(user_id=user.id, game_id=ug.game_id, platform="steam", observed_on=seen.date(),
                      minutes_gained=120, window_start=datetime(YEAR, 3, 30, 12, 0),
                      days_since_check=2, recorded_at=seen))
    db.commit()

    def data(body):
        return {c["id"]: c for c in body["cards"]}["total_hours"]["data"]

    utc = data((await client.get("/api/wrap-up", params={"year": YEAR})).json())
    assert "by_month" not in utc  # the window crosses March into April, so no month can hold it
    await client.put("/api/users/time-zone", json={"time_zone": "America/Los_Angeles"})
    local = data((await client.get("/api/wrap-up", params={"year": YEAR})).json())
    assert local["by_month"][2] == 2.0 and local["unplaced_hours"] == 0.0



async def test_cards_carry_coverage_basis_floor_and_how_counted(client: AsyncClient, db):
    user = make_user(db)
    _played_game(db, user, "Portal 2", 620, genres=["Puzzle"], release_year=2011)
    cards = {c["id"]: c for c in (await client.get("/api/wrap-up")).json()["cards"]}
    for card in cards.values():
        assert card["basis"] in {"measured", "dated_evidence", "lifetime", "none"}
        assert card["how_counted"]
        assert "floor" in card
    assert cards["taste"]["floor"] == {"need": 8, "have": 1}
    assert cards["games_played"]["basis"] == "dated_evidence"


async def test_a_card_with_coverage_keeps_it_in_the_response(client: AsyncClient, db):
    user = make_user(db)
    for i in range(5):
        _played_game(db, user, f"G{i}", 700 + i, release_year=2001)
    cards = {c["id"]: c for c in (await client.get("/api/wrap-up")).json()["cards"]}
    assert cards["new_vs_classic"]["coverage"]["text"] == "5 of 5 games have a release year"

async def test_play_days_use_the_zone_the_owner_saved(client: AsyncClient, db):
    """Mondays at 01:00 UTC are Sunday evenings in Sao Paulo (specs/year-wrap-up-truthful-data.md)."""
    user = make_user(db)
    game = make_game(db, steam_appid=77, name="Night Run")
    ug = make_user_game(db, user, game, playtime_minutes=60, status="playing")
    source = make_user_game_source(db, ug, "steam", playtime_minutes=60)
    for k in range(35):
        db.add(UserGameAchievement(
            user_game_source_id=source.id, external_key=f"A{k}", name=f"A{k}",
            unlocked=True, unlocked_at=datetime(YEAR, 1, 5, 1, 0) + timedelta(weeks=k),
        ))
    db.commit()

    def weekdays(body):
        return {c["id"]: c for c in body["cards"]}["rhythm"]["data"]["weekday_days"]

    assert weekdays((await client.get("/api/wrap-up", params={"year": YEAR})).json())[0] == 35
    await client.put("/api/users/time-zone", json={"time_zone": "America/Sao_Paulo"})
    after = weekdays((await client.get("/api/wrap-up", params={"year": YEAR})).json())
    assert after[0] == 0 and after[6] == 35


async def test_finished_counts_hand_marks_and_full_achievements_but_not_bare_played(client: AsyncClient, db):
    # specs/year-wrap-up-truthful-data.md, Phase 3: Played needs the owner's mark or every achievement earned.
    user = make_user(db)
    rows = []
    for i in range(1, 7):
        ug, _ = _played_game(db, user, f"Auto {i}", i)
        ug.status = "played"
        rows.append(ug)
    db.commit()
    data = {c["id"]: c for c in (await client.get("/api/wrap-up")).json()["cards"]}["player_type"]["data"]
    assert "finisher" not in {t["key"] for t in [data["type"], *data["also"]]}

    for ug in rows[:3]:
        ug.status_locked = True
    for ug in rows[3:]:
        ug.achievement_count, ug.achievement_unlocked = 10, 10
    db.commit()
    data = {c["id"]: c for c in (await client.get("/api/wrap-up")).json()["cards"]}["player_type"]["data"]
    assert data["finished"] == {"by_hand": 3, "by_achievements": 3}
    finisher = next(t for t in [data["type"], *data["also"]] if t["key"] == "finisher")
    assert "6 games finished (3 marked by you, 3 with all achievements earned)" in finisher["why"]
