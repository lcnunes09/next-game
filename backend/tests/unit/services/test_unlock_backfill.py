"""
The slow background fetch of Steam and PlayStation unlock dates
(specs/playtime-snapshots.md, Phase 4): which games are picked, how fast, and
how it stops, pauses and resumes. Network calls are replaced by a fake fetch.
"""
from datetime import datetime, timedelta, timezone

import pytest

import platforms
from models import PlatformAccount, UnlockBackfillMark, UserGameAchievement
from services import achievement_detail, unlock_backfill
from tests.conftest import make_game, make_user, make_user_game, make_user_game_source

NIGHT = datetime(2026, 12, 24, 3, 0, tzinfo=timezone.utc)
NOON = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)


def _source(db, user, platform=platforms.STEAM, *, appid=1, unlocked=3, last_played=None, extra=None):
    game = make_game(db, steam_appid=appid, name=f"G{appid}")
    entry = make_user_game(db, user, game, playtime_minutes=60, last_played=last_played)
    source = make_user_game_source(db, entry, platform, platform_game_id=str(appid), platform_extra=extra)
    source.achievements_unlocked = unlocked
    source.last_played = last_played
    db.commit()
    return source


def _psn_account(db, user, *, expired=False):
    # Relative to the NIGHT the batches run at, not the wall clock: anchored on
    # today's date, "expired yesterday" stops being expired as the clock passes NIGHT.
    expires = NIGHT + (timedelta(days=-1) if expired else timedelta(days=5))
    db.add(PlatformAccount(user_id=user.id, platform=platforms.PLAYSTATION, platform_user_id="psn-1",
                           oauth_token="fake-npsso", oauth_expires_at=expires.replace(tzinfo=None)))
    db.commit()


class Fetcher:
    """Stands in for the real platform call and records what was asked."""

    def __init__(self, db, *, empty=(), unreachable=()):
        self.db, self.empty, self.unreachable, self.calls = db, set(empty), set(unreachable), []

    async def __call__(self, db, source, *, steam_id=None, lane=None):
        self.calls.append((source.id, steam_id, lane))
        if source.id in self.unreachable:
            return "unavailable", []
        if source.id in self.empty:
            return "answered", []
        return "answered", achievement_detail.upsert_achievements(db, source, [
            {"external_key": "A", "name": "A", "unlocked": True, "unlocked_at": datetime(2026, 5, 1)},
        ])


@pytest.fixture
def fetcher(db, monkeypatch):
    fake = Fetcher(db)
    monkeypatch.setattr(achievement_detail, "fetch_detail_outcome", fake)
    monkeypatch.setattr(unlock_backfill, "PAUSE_BETWEEN_GAMES", 0)
    monkeypatch.setattr(unlock_backfill, "psn_has_headroom", lambda: True)
    return fake


# ── which games are picked ──────────────────────────────────────────────────

def test_only_steam_and_playstation_games_with_unlocks_and_no_detail_are_picked(db):
    user = make_user(db)
    wanted = _source(db, user, appid=1)
    _source(db, user, appid=2, unlocked=0)                                  # nothing to date
    _source(db, user, platforms.XBOX, appid=3)                              # Xbox stores dates on every sync
    already = _source(db, user, appid=4)
    achievement_detail.upsert_achievements(db, already, [{"external_key": "A", "unlocked": True}])
    psn = _source(db, user, platforms.PS5, appid=5)

    picked = unlock_backfill.candidates(db, user)

    assert {s.id for s in picked} == {wanted.id, psn.id}


def test_most_recently_played_games_come_first(db):
    user = make_user(db)
    old = _source(db, user, appid=1, last_played=datetime(2020, 1, 1))
    never = _source(db, user, appid=2, last_played=None)
    recent = _source(db, user, appid=3, last_played=datetime(2026, 11, 1))

    assert [s.id for s in unlock_backfill.candidates(db, user)] == [recent.id, old.id, never.id]


def test_a_game_finished_or_given_up_on_is_not_picked_again(db):
    user = make_user(db)
    done = _source(db, user, appid=1)
    gave_up = _source(db, user, appid=2)
    retry = _source(db, user, appid=3)
    db.add_all([
        UnlockBackfillMark(user_game_source_id=done.id, outcome="done", attempts=1),
        UnlockBackfillMark(user_game_source_id=gave_up.id, outcome="failed", attempts=unlock_backfill.MAX_ATTEMPTS),
        UnlockBackfillMark(user_game_source_id=retry.id, outcome="failed", attempts=1),
    ])
    db.commit()

    assert [s.id for s in unlock_backfill.candidates(db, user, ignore_cooldown=True)] == [retry.id]


# ── control: start, pause, resume, stop ─────────────────────────────────────

@pytest.mark.asyncio
async def test_nothing_runs_until_the_owner_starts_it(db, fetcher):
    user = make_user(db)
    _source(db, user)

    result = await unlock_backfill.run_batch(db, user, now=NIGHT)
    assert result == {"ran": False, "reason": "not started"}
    assert fetcher.calls == []


@pytest.mark.asyncio
async def test_a_started_run_fetches_a_small_batch_in_the_window(db, fetcher, monkeypatch):
    user = make_user(db)
    for n in range(1, 9):
        _source(db, user, appid=n)
    unlock_backfill.start(db, user)

    result = await unlock_backfill.run_batch(db, user, now=NIGHT)

    assert result["fetched"] == unlock_backfill.BATCH_SIZE
    assert db.query(UnlockBackfillMark).filter_by(outcome="done").count() == unlock_backfill.BATCH_SIZE
    assert all(lane == achievement_detail.Lane.BACKGROUND for _, _, lane in fetcher.calls)


@pytest.mark.asyncio
async def test_outside_the_quiet_hours_nothing_is_fetched_unless_anytime(db, fetcher):
    user = make_user(db)
    _source(db, user)
    unlock_backfill.start(db, user)

    assert (await unlock_backfill.run_batch(db, user, now=NOON)) == {"ran": False, "reason": "outside quiet hours"}
    unlock_backfill.start(db, user, anytime=True)
    assert (await unlock_backfill.run_batch(db, user, now=NOON))["fetched"] == 1


@pytest.mark.asyncio
async def test_pause_keeps_the_place_and_resume_continues_it(db, fetcher):
    user = make_user(db)
    for n in range(1, 4):
        _source(db, user, appid=n)
    unlock_backfill.start(db, user)
    unlock_backfill.pause(db, user)

    assert (await unlock_backfill.run_batch(db, user, now=NIGHT))["ran"] is False
    unlock_backfill.resume(db, user)
    assert (await unlock_backfill.run_batch(db, user, now=NIGHT))["fetched"] == 3


@pytest.mark.asyncio
async def test_stop_ends_the_run_but_keeps_what_was_done(db, fetcher):
    user = make_user(db)
    for n in range(1, 4):
        _source(db, user, appid=n)
    unlock_backfill.start(db, user)
    await unlock_backfill.run_batch(db, user, now=NIGHT)
    unlock_backfill.stop(db, user)

    assert unlock_backfill.get_state(db, user).status == "stopped"
    assert (await unlock_backfill.run_batch(db, user, now=NIGHT))["ran"] is False
    unlock_backfill.start(db, user)  # a later start skips the games already done
    assert unlock_backfill.counts(db, user)["done"] == 3
    assert unlock_backfill.counts(db, user)["remaining"] == 0


@pytest.mark.asyncio
async def test_pausing_during_a_batch_stops_before_the_next_game(db, monkeypatch):
    user = make_user(db)
    for n in range(1, 6):
        _source(db, user, appid=n)
    unlock_backfill.start(db, user)
    calls = []

    async def fake(db_, source, *, steam_id=None, lane=None):
        calls.append(source.id)
        unlock_backfill.pause(db_, user)  # the owner pauses while the first game is being fetched
        return "answered", achievement_detail.upsert_achievements(db_, source, [{"external_key": "A", "unlocked": True}])

    monkeypatch.setattr(achievement_detail, "fetch_detail_outcome", fake)
    monkeypatch.setattr(unlock_backfill, "PAUSE_BETWEEN_GAMES", 0)

    await unlock_backfill.run_batch(db, user, now=NIGHT)

    assert len(calls) == 1


@pytest.mark.asyncio
async def test_the_run_finishes_by_itself_when_nothing_is_left(db, fetcher):
    user = make_user(db)
    _source(db, user)
    unlock_backfill.start(db, user)

    await unlock_backfill.run_batch(db, user, now=NIGHT)
    result = await unlock_backfill.run_batch(db, user, now=NIGHT)

    assert result["reason"] == "finished"
    assert unlock_backfill.get_state(db, user).status == "done"


# ── failures and platform limits ────────────────────────────────────────────

@pytest.mark.asyncio
async def test_an_empty_answer_counts_one_attempt_and_is_tried_again_later(db, monkeypatch):
    user = make_user(db)
    source = _source(db, user)
    fake = Fetcher(db, empty={source.id})
    monkeypatch.setattr(achievement_detail, "fetch_detail_outcome", fake)
    monkeypatch.setattr(unlock_backfill, "PAUSE_BETWEEN_GAMES", 0)
    unlock_backfill.start(db, user)

    await unlock_backfill.run_batch(db, user, now=NIGHT)

    mark = db.query(UnlockBackfillMark).one()
    assert (mark.outcome, mark.attempts) == ("failed", 1)
    assert [s.id for s in unlock_backfill.candidates(db, user)] == [source.id]


@pytest.mark.asyncio
async def test_a_run_of_failures_ends_the_batch_early_with_a_note(db, monkeypatch):
    user = make_user(db)
    sources = [_source(db, user, appid=n) for n in range(1, 7)]
    fake = Fetcher(db, empty={s.id for s in sources})
    monkeypatch.setattr(achievement_detail, "fetch_detail_outcome", fake)
    monkeypatch.setattr(unlock_backfill, "PAUSE_BETWEEN_GAMES", 0)
    unlock_backfill.start(db, user)

    await unlock_backfill.run_batch(db, user, now=NIGHT)

    assert len(fake.calls) == unlock_backfill.MAX_CONSECUTIVE_FAILURES
    state = unlock_backfill.get_state(db, user)
    assert state.status == "running" and "stopped early" in state.last_note.lower()


@pytest.mark.asyncio
async def test_playstation_games_wait_when_the_psn_budget_is_busy(db, fetcher, monkeypatch):
    user = make_user(db)
    _psn_account(db, user)
    _source(db, user, platforms.PS5, appid=1)
    steam = _source(db, user, appid=2)
    monkeypatch.setattr(unlock_backfill, "psn_has_headroom", lambda: False)
    unlock_backfill.start(db, user)

    await unlock_backfill.run_batch(db, user, now=NIGHT)

    assert [c[0] for c in fetcher.calls] == [steam.id]
    assert db.query(UnlockBackfillMark).count() == 1  # the skipped game gets no mark and no attempt


@pytest.mark.asyncio
async def test_an_expired_playstation_sign_in_skips_those_games_without_using_attempts(db, fetcher):
    user = make_user(db)
    _psn_account(db, user, expired=True)
    _source(db, user, platforms.PS5, appid=1)
    unlock_backfill.start(db, user)

    await unlock_backfill.run_batch(db, user, now=NIGHT)

    assert fetcher.calls == []
    assert db.query(UnlockBackfillMark).count() == 0
    assert "sign" in unlock_backfill.get_state(db, user).last_note.lower()


@pytest.mark.asyncio
async def test_steam_is_called_with_the_linked_steam_id(db, fetcher):
    user = make_user(db, steam_id="76561198000000042")
    _source(db, user)
    unlock_backfill.start(db, user)

    await unlock_backfill.run_batch(db, user, now=NIGHT)

    assert fetcher.calls[0][1] == "76561198000000042"


# ── counts and privacy ──────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_counts_split_done_remaining_and_given_up(db, fetcher):
    user = make_user(db)
    for n in range(1, 4):
        _source(db, user, appid=n)
    gave_up = _source(db, user, appid=9)
    db.add(UnlockBackfillMark(user_game_source_id=gave_up.id, outcome="failed", attempts=unlock_backfill.MAX_ATTEMPTS))
    db.commit()
    unlock_backfill.start(db, user)
    await unlock_backfill.run_batch(db, user, now=NIGHT)

    assert unlock_backfill.counts(db, user) == {"done": 3, "remaining": 0, "gave_up": 1}


def test_the_window_is_the_quiet_hours_in_utc():
    assert unlock_backfill.in_quiet_hours(datetime(2026, 1, 1, 1, 0, tzinfo=timezone.utc))
    assert unlock_backfill.in_quiet_hours(datetime(2026, 1, 1, 5, 59, tzinfo=timezone.utc))
    assert not unlock_backfill.in_quiet_hours(datetime(2026, 1, 1, 6, 0, tzinfo=timezone.utc))
    assert not unlock_backfill.in_quiet_hours(datetime(2026, 1, 1, 0, 59, tzinfo=timezone.utc))


# ── transient trouble is not a verdict on the game ─────────────────────────

@pytest.mark.asyncio
async def test_a_failed_call_does_not_use_up_an_attempt(db, monkeypatch):
    user = make_user(db)
    source = _source(db, user)
    fake = Fetcher(db, unreachable={source.id})
    monkeypatch.setattr(achievement_detail, "fetch_detail_outcome", fake)
    monkeypatch.setattr(unlock_backfill, "PAUSE_BETWEEN_GAMES", 0)
    unlock_backfill.start(db, user)

    await unlock_backfill.run_batch(db, user, now=NIGHT)

    mark = db.query(UnlockBackfillMark).one()
    assert (mark.outcome, mark.attempts) == ("retry", 0)


@pytest.mark.asyncio
async def test_many_bad_nights_never_give_a_game_up(db, monkeypatch):
    user = make_user(db)
    source = _source(db, user)
    fake = Fetcher(db, unreachable={source.id})
    monkeypatch.setattr(achievement_detail, "fetch_detail_outcome", fake)
    monkeypatch.setattr(unlock_backfill, "PAUSE_BETWEEN_GAMES", 0)
    unlock_backfill.start(db, user)

    for day in range(10):
        await unlock_backfill.run_batch(db, user, now=NIGHT + timedelta(days=day))

    assert [s.id for s in unlock_backfill.candidates(db, user, now=NIGHT + timedelta(days=10))] == [source.id]
    assert unlock_backfill.counts(db, user)["gave_up"] == 0


@pytest.mark.asyncio
async def test_a_game_that_could_not_be_reached_waits_before_the_next_try(db, monkeypatch):
    user = make_user(db)
    stuck = _source(db, user, appid=1, last_played=datetime(2026, 12, 1))
    other = _source(db, user, appid=2, last_played=datetime(2026, 1, 1))
    fake = Fetcher(db, unreachable={stuck.id})
    monkeypatch.setattr(achievement_detail, "fetch_detail_outcome", fake)
    monkeypatch.setattr(unlock_backfill, "PAUSE_BETWEEN_GAMES", 0)
    unlock_backfill.start(db, user, anytime=True)

    await unlock_backfill.run_batch(db, user, now=NIGHT)
    fake.calls.clear()
    await unlock_backfill.run_batch(db, user, now=NIGHT + timedelta(minutes=10))

    assert [c[0] for c in fake.calls] == []  # `other` was dated on the first tick; `stuck` is cooling down
    await unlock_backfill.run_batch(db, user, now=NIGHT + timedelta(hours=7))
    assert [c[0] for c in fake.calls] == [stuck.id]


@pytest.mark.asyncio
async def test_only_games_that_are_cooling_down_does_not_end_the_run(db, monkeypatch):
    user = make_user(db)
    source = _source(db, user)
    monkeypatch.setattr(achievement_detail, "fetch_detail_outcome", Fetcher(db, unreachable={source.id}))
    monkeypatch.setattr(unlock_backfill, "PAUSE_BETWEEN_GAMES", 0)
    unlock_backfill.start(db, user)

    await unlock_backfill.run_batch(db, user, now=NIGHT)
    result = await unlock_backfill.run_batch(db, user, now=NIGHT + timedelta(minutes=10))

    assert result["reason"] == "waiting to retry"
    assert unlock_backfill.get_state(db, user).status == "running"
