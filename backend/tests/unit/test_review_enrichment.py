"""run_review_enrichment: a failed Steam call must never mark a game
"exhausted" (a permanent "Steam has no more reviews" flag). Only a clean reply
with fewer reviews than the target may set it."""
from unittest.mock import patch

from services import call_policy
from services.steam_reviews import SteamReviewsError
from tasks.sync_tasks import run_review_enrichment, REVIEWS_PER_GAME_TARGET
from tests.conftest import make_user, make_game, make_user_game


def _library_game(db, appid):
    user = make_user(db)
    game = make_game(db, steam_appid=appid, name=f"Game {appid}")
    make_user_game(db, user, game, playtime_minutes=60)
    return game


def _run(db, fetch):
    """Run one batch with fetch_reviews replaced by a plain function. It is
    wrapped as a coroutine so the task's own run_async drives it for real
    (other tests replace run_async globally, so it is not patched here)."""
    async def fake(*a, **k):
        return fetch(*a, **k)

    with patch("services.steam_reviews.fetch_reviews", new=fake):
        return run_review_enrichment(db)


def test_a_failed_call_leaves_the_game_unmarked(db):
    game = _library_game(db, 10)

    def boom(*a, **k):
        raise SteamReviewsError("endpoint gone")

    _run(db, boom)
    db.refresh(game)
    assert game.reviews_exhausted_at is None


def test_a_clean_empty_reply_marks_the_game_exhausted(db):
    game = _library_game(db, 10)
    _run(db, lambda *a, **k: [])
    db.refresh(game)
    assert game.reviews_exhausted_at is not None


def test_repeated_failures_stop_the_batch_early(db):
    user = make_user(db)
    for appid in range(1, 8):
        make_user_game(db, user, make_game(db, steam_appid=appid, name=f"G{appid}"), playtime_minutes=60)
    calls = []

    def boom(appid, **k):
        calls.append(appid)
        raise SteamReviewsError("down")

    _run(db, boom)
    assert len(calls) == 3  # gives up after three in a row, does not hammer Steam


def test_isolated_failures_after_a_success_do_not_stop_the_batch(db):
    user = make_user(db)
    for appid in range(1, 8):
        make_user_game(db, user, make_game(db, steam_appid=appid, name=f"G{appid}"), playtime_minutes=60)
    calls = []

    def flaky(appid, **k):
        calls.append(appid)
        if len(calls) == 1:
            return []  # one clean reply first
        raise SteamReviewsError("this game fails")

    _run(db, flaky)
    assert len(calls) == 7  # all games tried, none starved


def test_a_held_back_call_leaves_the_game_unmarked_and_stops_the_batch(db):
    user = make_user(db)
    games = [make_game(db, steam_appid=a, name=f"G{a}") for a in range(1, 5)]
    for game in games:
        make_user_game(db, user, game, playtime_minutes=60)
    calls = []

    def held(appid, **k):
        calls.append(appid)
        raise call_policy.HeldBack(call_policy.CallBlocked("steam_store", call_policy.DAILY_CAP))

    _run(db, held)
    assert len(calls) == 1  # the rest would be held back too
    for game in games:
        db.refresh(game)
        assert game.reviews_exhausted_at is None
