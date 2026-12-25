"""
Folding duplicate game rows together.

The case this exists for: an Xbox title you own is matched to an IGDB record the
discover catalog already holds. Two rows for one game means the catalog keeps
offering you a game you own, because "already in your library" is a join on
game_id.
"""
from datetime import datetime

import platforms
from models import Game, GamePlatformRef, Recommendation, UserGame, UserGameSource, UserWishlist
from services import game_merge, library_rollup
from tests.conftest import make_user


def _catalog_game(db, igdb_id=305152, name="Clair Obscur: Expedition 33"):
    game = Game(name=name, igdb_id=igdb_id, genres=["Role-playing (RPG)"])
    db.add(game)
    db.flush()
    return game


def _owned_xbox_game(db, user, name="Clair Obscur: Expedition 33"):
    game = Game(name=name, genres=["Role playing"])
    db.add(game)
    db.flush()
    db.add(GamePlatformRef(game_id=game.id, platform=platforms.XBOX, platform_game_id="777"))
    entry = UserGame(user_id=user.id, game_id=game.id)
    db.add(entry)
    db.flush()
    library_rollup.upsert_source(db, entry, platforms.XBOX, playtime_minutes=1888)
    return game, entry


def test_the_owned_entry_moves_onto_the_catalog_row(db):
    user = make_user(db)
    catalog = _catalog_game(db)
    owned, _ = _owned_xbox_game(db, user)
    db.commit()

    game_merge.merge(db, loser=owned, winner=catalog)
    db.commit()

    assert db.query(Game).count() == 1
    entry = db.query(UserGame).one()
    assert entry.game_id == catalog.id
    assert db.query(UserGameSource).one().playtime_minutes == 1888


def test_the_platform_id_follows_the_game(db):
    """Otherwise the next sync would create the duplicate all over again."""
    user = make_user(db)
    catalog = _catalog_game(db)
    owned, _ = _owned_xbox_game(db, user)
    db.commit()

    game_merge.merge(db, loser=owned, winner=catalog)
    db.commit()

    ref = db.query(GamePlatformRef).one()
    assert ref.game_id == catalog.id
    assert ref.platform_game_id == "777"


def test_a_status_the_user_set_by_hand_survives(db):
    """A sync may never overwrite a manual status, and a merge is no different."""
    user = make_user(db)
    catalog = _catalog_game(db)
    surviving = UserGame(user_id=user.id, game_id=catalog.id, status="backlog")
    db.add(surviving)

    owned, losing = _owned_xbox_game(db, user)
    losing.status = "abandoned"
    losing.status_locked = True
    losing.personal_rating = 9
    losing.is_favorite = True
    db.commit()

    game_merge.merge(db, loser=owned, winner=catalog)
    db.commit()

    entry = db.query(UserGame).one()
    assert entry.status == "abandoned"
    assert entry.status_locked is True
    assert entry.personal_rating == 9
    assert entry.is_favorite is True


def test_both_sides_locked_to_different_statuses_keeps_the_more_recent_one(db):
    """The actual bug this exists for: a game paused on one platform's entry
    while another platform's entry for the same title is already locked to
    something else. Neither side is a sync result to discard outright — take
    whichever was genuinely set more recently instead of always keeping the
    survivor's, which used to silently drop the more recent change."""
    from datetime import datetime, timedelta, timezone

    user = make_user(db)
    catalog = _catalog_game(db)
    surviving = UserGame(
        user_id=user.id, game_id=catalog.id,
        status="playing", status_locked=True,
        status_updated_at=datetime.now(timezone.utc) - timedelta(days=5),
    )
    db.add(surviving)

    owned, losing = _owned_xbox_game(db, user)
    losing.status = "paused"
    losing.status_locked = True
    losing.status_updated_at = datetime.now(timezone.utc)  # just set, more recent
    db.commit()

    game_merge.merge(db, loser=owned, winner=catalog)
    db.commit()

    entry = db.query(UserGame).one()
    assert entry.status == "paused"
    assert entry.status_locked is True


def test_both_sides_locked_keeps_survivor_when_survivor_is_more_recent(db):
    from datetime import datetime, timedelta, timezone

    user = make_user(db)
    catalog = _catalog_game(db)
    surviving = UserGame(
        user_id=user.id, game_id=catalog.id,
        status="playing", status_locked=True,
        status_updated_at=datetime.now(timezone.utc),
    )
    db.add(surviving)

    owned, losing = _owned_xbox_game(db, user)
    losing.status = "paused"
    losing.status_locked = True
    losing.status_updated_at = datetime.now(timezone.utc) - timedelta(days=5)
    db.commit()

    game_merge.merge(db, loser=owned, winner=catalog)
    db.commit()

    entry = db.query(UserGame).one()
    assert entry.status == "playing"


def test_both_sides_locked_keeps_survivor_when_neither_has_a_timestamp(db):
    """No reliable signal either way — don't guess, keep what the survivor
    already had rather than picking blind."""
    user = make_user(db)
    catalog = _catalog_game(db)
    surviving = UserGame(user_id=user.id, game_id=catalog.id, status="playing", status_locked=True)
    db.add(surviving)

    owned, losing = _owned_xbox_game(db, user)
    losing.status = "paused"
    losing.status_locked = True
    db.commit()

    game_merge.merge(db, loser=owned, winner=catalog)
    db.commit()

    entry = db.query(UserGame).one()
    assert entry.status == "playing"


def test_sources_from_both_rows_end_up_on_one_entry(db):
    """Owning it on two platforms should leave one entry with two sources."""
    user = make_user(db)
    catalog = _catalog_game(db)
    steam_entry = UserGame(user_id=user.id, game_id=catalog.id)
    db.add(steam_entry)
    db.flush()
    library_rollup.upsert_source(db, steam_entry, platforms.STEAM, playtime_minutes=600)

    owned, _ = _owned_xbox_game(db, user)
    db.commit()

    game_merge.merge(db, loser=owned, winner=catalog)
    db.commit()

    assert db.query(UserGame).count() == 1
    platforms_present = {s.platform for s in db.query(UserGameSource).all()}
    assert platforms_present == {platforms.STEAM, platforms.XBOX}


def test_recommendations_and_wishlist_do_not_break(db):
    user = make_user(db)
    catalog = _catalog_game(db)
    owned, _ = _owned_xbox_game(db, user)
    db.add(Recommendation(user_id=user.id, game_id=owned.id, score=0.9,
                          steam_appid=1145360, name=owned.name))
    db.add(UserWishlist(user_id=user.id, game_id=owned.id))
    db.commit()

    game_merge.merge(db, loser=owned, winner=catalog)
    db.commit()

    assert db.query(Recommendation).one().game_id == catalog.id
    assert db.query(UserWishlist).one().game_id == catalog.id


def test_subscription_catalog_membership_moves_to_the_winner(db):
    """
    game_id is ON DELETE CASCADE on subscription_catalog_entries — without an
    explicit repoint, deleting the loser silently drops its Game Pass/PS Plus
    membership instead of carrying it over. Real case: an owned title stuck
    unmatched by IGDB never reached this merge path at all, so it kept
    showing up under Game Pass with no genres/rating; the moment a name-
    matching fix let it match and merge, it vanished from Game Pass entirely.
    """
    from models import SubscriptionCatalogEntry
    import subscriptions

    user = make_user(db)
    catalog = _catalog_game(db)
    owned, _ = _owned_xbox_game(db, user)
    db.add(SubscriptionCatalogEntry(game_id=owned.id, source=subscriptions.GAMEPASS_CONSOLE))
    db.commit()

    game_merge.merge(db, loser=owned, winner=catalog)
    db.commit()

    entry = db.query(SubscriptionCatalogEntry).one()
    assert entry.game_id == catalog.id


def test_a_subscription_catalog_clash_keeps_the_winners_row(db):
    """Both rows already carry the same (source, user_id) entry — the loser's
    duplicate must be dropped, not violate the unique index by moving in."""
    from models import SubscriptionCatalogEntry
    import subscriptions

    user = make_user(db)
    catalog = _catalog_game(db)
    owned, _ = _owned_xbox_game(db, user)
    db.add(SubscriptionCatalogEntry(game_id=catalog.id, source=subscriptions.GAMEPASS_CONSOLE))
    db.add(SubscriptionCatalogEntry(game_id=owned.id, source=subscriptions.GAMEPASS_CONSOLE))
    db.commit()

    game_merge.merge(db, loser=owned, winner=catalog)
    db.commit()

    entries = db.query(SubscriptionCatalogEntry).all()
    assert len(entries) == 1
    assert entries[0].game_id == catalog.id


def test_the_winner_takes_details_it_was_missing(db):
    user = make_user(db)
    catalog = _catalog_game(db)
    catalog.header_image = None
    owned, _ = _owned_xbox_game(db, user)
    owned.header_image = "https://example.invalid/cover.jpg"
    owned.release_year = 2026
    db.commit()

    game_merge.merge(db, loser=owned, winner=catalog)
    db.commit()

    survivor = db.query(Game).one()
    assert survivor.header_image.endswith("cover.jpg")
    assert survivor.release_year == 2026
    # but keeps its own better genres
    assert survivor.genres == ["Role-playing (RPG)"]


def test_a_steam_appid_lookup_already_tried_survives_the_merge(db):
    """
    Without this, a merge could silently drop the "already checked IGDB for
    a Steam appid, found nothing" marker — reviving the exact retry-forever
    bug steam_appid_checked_at exists to prevent, just via a different path.
    """
    from datetime import datetime, timezone

    user = make_user(db)
    catalog = _catalog_game(db)
    owned, _ = _owned_xbox_game(db, user)
    checked_at = datetime.now(timezone.utc)
    owned.steam_appid_checked_at = checked_at
    db.commit()

    game_merge.merge(db, loser=owned, winner=catalog)
    db.commit()

    survivor = db.query(Game).one()
    assert survivor.steam_appid_checked_at is not None


def test_merging_a_game_with_itself_is_a_no_op(db):
    catalog = _catalog_game(db)
    db.commit()
    assert game_merge.merge(db, loser=catalog, winner=catalog).id == catalog.id
    assert db.query(Game).count() == 1


def test_the_winner_can_take_a_steam_appid_the_loser_still_holds(db):
    """
    Both rows hold the appid for the length of one flush unless the loser lets
    go first, and the partial unique index rejects that: "Into the Breach"
    existed twice — a Steam copy and a catalog row — and merging them can
    raise UniqueViolation on ix_games_steam_appid, which poisons the
    session and kills the whole hourly enrichment batch.
    """
    user = make_user(db)
    catalog = _catalog_game(db, igdb_id=27117, name="Into the Breach")
    owned, _ = _owned_xbox_game(db, user, name="Into the Breach")
    owned.steam_appid = 590380
    db.commit()

    game_merge.merge(db, loser=owned, winner=catalog)
    db.commit()

    survivor = db.query(Game).one()
    assert survivor.id == catalog.id
    assert survivor.steam_appid == 590380


def test_the_winner_keeps_its_own_appid_when_it_has_one(db):
    user = make_user(db)
    catalog = _catalog_game(db, igdb_id=27117, name="Into the Breach")
    catalog.steam_appid = 111111
    owned, _ = _owned_xbox_game(db, user, name="Into the Breach")
    owned.steam_appid = 590380
    db.commit()

    game_merge.merge(db, loser=owned, winner=catalog)
    db.commit()

    assert db.query(Game).one().steam_appid == 111111


# ── Merges that must be refused ───────────────────────────────────────────────
#
# Both of these destroyed real library data. A backfill over 181 games merged
# "Ori and the Blind Forest" into "Ori and the Blind Forest: Definitive Edition"
# (the edition suffix is stripped as noise, so the names match exactly) and
# "Life is Strange 2" into a row that wrongly carried Life is Strange 2's IGDB
# id. Each merge deleted a Steam platform ref and a library entry, and the
# library fell from 212 Steam games to 210 with nothing to show why.


def _owned_steam_game(db, user, name, appid, playtime=100):
    game = Game(name=name, steam_appid=appid)
    db.add(game)
    db.flush()
    db.add(GamePlatformRef(game_id=game.id, platform=platforms.STEAM,
                           platform_game_id=str(appid)))
    entry = UserGame(user_id=user.id, game_id=game.id)
    db.add(entry)
    db.flush()
    library_rollup.upsert_source(db, entry, platforms.STEAM, playtime_minutes=playtime)
    return game


def test_two_games_owned_separately_on_one_platform_do_not_merge(db):
    """
    Steam says you own both, under two app ids. They are two things in your
    library however alike IGDB thinks they are, and folding them loses one.
    """
    user = make_user(db)
    base = _owned_steam_game(db, user, "Ori and the Blind Forest", 261570)
    definitive = _owned_steam_game(
        db, user, "Ori and the Blind Forest: Definitive Edition", 387290
    )
    db.commit()

    assert game_merge.conflicts(db, loser=base, winner=definitive) is not None


def test_the_refusal_names_the_platform(db):
    user = make_user(db)
    base = _owned_steam_game(db, user, "Life is Strange", 319630)
    sequel = _owned_steam_game(db, user, "Life is Strange 2", 532210)
    db.commit()

    reason = game_merge.conflicts(db, loser=sequel, winner=base)
    assert "steam" in reason.lower()


def test_a_catalog_row_is_not_a_conflict(db):
    """Nothing is lost folding an owned game onto a row nobody owns."""
    user = make_user(db)
    catalog = _catalog_game(db)
    owned, _ = _owned_xbox_game(db, user)
    db.commit()

    assert game_merge.conflicts(db, loser=owned, winner=catalog) is None


def test_the_same_game_on_two_platforms_is_not_a_conflict(db):
    """Owning it on Steam and Xbox is exactly what a merge is for."""
    user = make_user(db)
    steam_copy = _owned_steam_game(db, user, "Hades", 1145360)
    xbox_copy, _ = _owned_xbox_game(db, user, name="Hades")
    db.commit()

    assert game_merge.conflicts(db, loser=xbox_copy, winner=steam_copy) is None


def test_the_same_platform_id_on_both_rows_is_not_a_conflict(db):
    """Two rows for one app id are a true duplicate — fold them."""
    user = make_user(db)
    first = _owned_steam_game(db, user, "Hades", 1145360)
    second = Game(name="Hades", steam_appid=None)
    db.add(second)
    db.flush()
    entry = UserGame(user_id=user.id, game_id=second.id)
    db.add(entry)
    db.commit()

    assert game_merge.conflicts(db, loser=second, winner=first) is None


def test_a_merge_keeps_every_platform_id(db):
    """
    The refs table is unique on (platform, platform_game_id), not on
    (game_id, platform) — one game may hold two Steam app ids. Dropping the
    loser's ref meant the next sync saw the app id as missing and rebuilt the
    duplicate it had just removed.
    """
    user = make_user(db)
    winner = _owned_steam_game(db, user, "Hades", 1145360)
    loser = Game(name="Hades Bundle Copy")
    db.add(loser)
    db.flush()
    db.add(GamePlatformRef(game_id=loser.id, platform=platforms.STEAM,
                           platform_game_id="999999"))
    db.commit()

    game_merge.merge(db, loser=loser, winner=winner)
    db.commit()

    ids = {r.platform_game_id for r in db.query(GamePlatformRef).all()}
    assert ids == {"1145360", "999999"}


def test_the_guard_sees_a_freshly_synced_game(db):
    """
    The Steam sync records the app id on UserGameSource and never writes a
    game_platform_refs row. A guard that read only the refs table saw no ids at
    all for a game that had just been synced, found no conflict, and merged it
    away — which is exactly how the two games came back and vanished again.
    """
    user = make_user(db)
    winner = _owned_steam_game(db, user, "Ori and the Blind Forest: Definitive Edition", 387290)

    # As the Steam sync leaves it: a source carrying the app id, and no ref.
    fresh = Game(name="Ori and the Blind Forest", steam_appid=261570)
    db.add(fresh)
    db.flush()
    entry = UserGame(user_id=user.id, game_id=fresh.id)
    db.add(entry)
    db.flush()
    library_rollup.upsert_source(db, entry, platforms.STEAM,
                                 platform_game_id="261570", playtime_minutes=30)
    db.commit()

    assert db.query(GamePlatformRef).filter_by(game_id=fresh.id).count() == 0
    assert game_merge.conflicts(db, loser=fresh, winner=winner) is not None


# ── Combining a same-platform clash instead of discarding it ─────────────────
#
# Confirmed on a real account: PSN can list one game's playtime and its
# trophies as two separate catalog entries — "Devil May Cry 5 Series" (played,
# no trophies) and its trophy list under the game's real name (trophies, no
# playtime) — that only converge here, once IGDB matches one of them to a row
# the other already merged into. The old behaviour discarded whichever half
# arrived second; it needs to combine them instead, every time this happens
# again on a future sync.


def test_a_same_platform_clash_combines_instead_of_discarding(db):
    user = make_user(db)
    catalog = _catalog_game(db)
    winner_entry = UserGame(user_id=user.id, game_id=catalog.id)
    db.add(winner_entry)
    db.flush()
    library_rollup.upsert_source(db, winner_entry, platforms.XBOX,
                                 achievements_unlocked=1, achievements_total=55,
                                 points_earned=15, points_total=1320)

    loser = Game(name="Devil May Cry 5 Series")
    db.add(loser)
    db.flush()
    loser_entry = UserGame(user_id=user.id, game_id=loser.id)
    db.add(loser_entry)
    db.flush()
    library_rollup.upsert_source(db, loser_entry, platforms.XBOX, playtime_minutes=123)
    db.commit()

    game_merge.merge(db, loser=loser, winner=catalog)
    db.commit()

    source = db.query(UserGameSource).one()
    assert source.playtime_minutes == 123
    assert source.achievements_unlocked == 1
    assert source.achievements_total == 55
    assert source.points_earned == 15


def test_the_survivor_keeps_its_own_value_when_both_sides_have_one(db):
    """Gap-filling only — an existing real value must never be overwritten by
    the losing side's, even when the losing side also has something there."""
    user = make_user(db)
    catalog = _catalog_game(db)
    winner_entry = UserGame(user_id=user.id, game_id=catalog.id)
    db.add(winner_entry)
    db.flush()
    library_rollup.upsert_source(db, winner_entry, platforms.XBOX, playtime_minutes=999)

    loser = Game(name="Duplicate Listing")
    db.add(loser)
    db.flush()
    loser_entry = UserGame(user_id=user.id, game_id=loser.id)
    db.add(loser_entry)
    db.flush()
    library_rollup.upsert_source(db, loser_entry, platforms.XBOX, playtime_minutes=1)
    db.commit()

    game_merge.merge(db, loser=loser, winner=catalog)
    db.commit()

    assert db.query(UserGameSource).one().playtime_minutes == 999


def test_combining_sources_updates_the_computed_status(db):
    """A playtime-only entry that gains trophies for the first time on merge
    must be re-evaluated, not left at whatever status it had before."""
    user = make_user(db)
    catalog = _catalog_game(db)
    winner_entry = UserGame(user_id=user.id, game_id=catalog.id, status="backlog")
    db.add(winner_entry)
    db.flush()
    library_rollup.upsert_source(db, winner_entry, platforms.XBOX,
                                 achievements_unlocked=55, achievements_total=55,
                                 completion_pct=100.0,
                                 points_earned=1320, points_total=1320)

    loser = Game(name="Devil May Cry 5 Series")
    db.add(loser)
    db.flush()
    loser_entry = UserGame(user_id=user.id, game_id=loser.id)
    db.add(loser_entry)
    db.flush()
    library_rollup.upsert_source(db, loser_entry, platforms.XBOX, playtime_minutes=123)
    db.commit()

    game_merge.merge(db, loser=loser, winner=catalog)
    db.commit()

    assert db.query(UserGame).one().status == "played"


def test_a_locked_status_survives_the_recompute(db):
    user = make_user(db)
    catalog = _catalog_game(db)
    winner_entry = UserGame(user_id=user.id, game_id=catalog.id, status="abandoned", status_locked=True)
    db.add(winner_entry)
    db.flush()
    library_rollup.upsert_source(db, winner_entry, platforms.XBOX, achievements_unlocked=55, achievements_total=55)

    loser = Game(name="Devil May Cry 5 Series")
    db.add(loser)
    db.flush()
    loser_entry = UserGame(user_id=user.id, game_id=loser.id)
    db.add(loser_entry)
    db.flush()
    library_rollup.upsert_source(db, loser_entry, platforms.XBOX, playtime_minutes=123)
    db.commit()

    game_merge.merge(db, loser=loser, winner=catalog)
    db.commit()

    assert db.query(UserGame).one().status == "abandoned"


def test_a_match_that_merges_games_clears_the_owners_caches(db):
    """A merge changes which game each owner's library entry points at, and
    can fold two entries into one, so the owner's cached Stats (and the other
    library-derived caches) are stale the moment it commits."""
    from unittest.mock import patch

    from api.igdb import _apply_igdb_match

    user = make_user(db)
    catalog = _catalog_game(db)
    owned, _ = _owned_xbox_game(db, user)
    db.commit()

    with patch("services.library_cache.library_changed") as changed:
        _apply_igdb_match(
            owned, db, {"id": catalog.igdb_id, "name": catalog.name},
            confidence=1.0, method="manual",
        )

    changed.assert_called_once_with(user.id)


def test_a_merge_clears_the_caches_of_every_owner(db):
    """Two people can own the two rows; both libraries change."""
    from unittest.mock import patch

    from api.igdb import _apply_igdb_match

    first, second = make_user(db), make_user(db, steam_id="76561198000000002", name="Second")
    catalog = _catalog_game(db)
    owned, _ = _owned_xbox_game(db, first)
    db.add(UserGame(user_id=second.id, game_id=owned.id))
    db.commit()

    with patch("services.library_cache.library_changed") as changed:
        _apply_igdb_match(
            owned, db, {"id": catalog.igdb_id, "name": catalog.name},
            confidence=1.0, method="manual",
        )

    assert sorted(c.args[0] for c in changed.call_args_list) == sorted([first.id, second.id])


def test_playtime_snapshots_follow_the_kept_game(db):
    """History recorded under the duplicate must not vanish when it is deleted
    (specs/playtime-snapshots.md, Phase 1)."""
    from datetime import date
    from models import PlaytimeSnapshot

    user = make_user(db)
    catalog = _catalog_game(db)
    owned, _ = _owned_xbox_game(db, user)
    db.add_all([
        PlaytimeSnapshot(user_id=user.id, game_id=owned.id, platform="xbox", week_start=date(2026, 3, 2),
                         playtime_minutes=100, recorded_at=datetime(2026, 3, 3)),
        PlaytimeSnapshot(user_id=user.id, game_id=owned.id, platform="xbox", week_start=date(2026, 3, 9),
                         playtime_minutes=150, recorded_at=datetime(2026, 3, 10)),
        # The kept game already has a row for the first week: it wins.
        PlaytimeSnapshot(user_id=user.id, game_id=catalog.id, platform="xbox", week_start=date(2026, 3, 2),
                         playtime_minutes=90, recorded_at=datetime(2026, 3, 3)),
    ])
    db.commit()

    game_merge.merge(db, loser=owned, winner=catalog)
    db.commit()

    rows = {(r.week_start, r.game_id): r.playtime_minutes for r in db.query(PlaytimeSnapshot).all()}
    assert rows == {(date(2026, 3, 2), catalog.id): 90, (date(2026, 3, 9), catalog.id): 150}


def test_playtime_snapshots_of_other_platforms_and_users_move_too(db):
    from datetime import date
    from models import PlaytimeSnapshot

    first = make_user(db)
    second = make_user(db, steam_id="76561198000000002", name="Second")
    catalog = _catalog_game(db)
    owned, _ = _owned_xbox_game(db, first)
    db.add_all([
        PlaytimeSnapshot(user_id=first.id, game_id=owned.id, platform="steam", week_start=date(2026, 3, 2),
                         playtime_minutes=10, recorded_at=datetime(2026, 3, 3)),
        PlaytimeSnapshot(user_id=second.id, game_id=owned.id, platform="xbox", week_start=date(2026, 3, 2),
                         playtime_minutes=20, recorded_at=datetime(2026, 3, 3)),
        PlaytimeSnapshot(user_id=first.id, game_id=catalog.id, platform="xbox", week_start=date(2026, 3, 2),
                         playtime_minutes=30, recorded_at=datetime(2026, 3, 3)),
    ])
    db.commit()

    game_merge.merge(db, loser=owned, winner=catalog)
    db.commit()

    assert db.query(PlaytimeSnapshot).filter_by(game_id=catalog.id).count() == 3


def test_play_changes_follow_the_kept_game(db):
    from datetime import date
    from models import PlayChange

    user = make_user(db)
    catalog = _catalog_game(db)
    owned, _ = _owned_xbox_game(db, user)
    from models import PlayBaseline
    db.add(PlayChange(user_id=user.id, game_id=owned.id, platform="xbox", observed_on=date(2026, 3, 5),
                      minutes_gained=30, window_start=datetime(2026, 3, 4), days_since_check=1))
    db.add_all([PlayBaseline(user_id=user.id, game_id=g.id, platform="xbox", minutes=100, checked_at=datetime(2026, 3, 4))
                for g in (owned, catalog)])
    db.commit()

    game_merge.merge(db, loser=owned, winner=catalog)
    db.commit()

    assert [r.game_id for r in db.query(PlayChange).all()] == [catalog.id]
    # Merged totals are not play, so the kept game starts from a fresh baseline.
    assert db.query(PlayBaseline).count() == 0
