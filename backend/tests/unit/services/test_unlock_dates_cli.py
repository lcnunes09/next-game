"""`next-game unlock-dates` backend commands (specs/playtime-snapshots.md,
Phase 4): counts and state words only, never a game name."""
import platforms
from models import UnlockBackfillMark
from services import unlock_backfill
from services import unlock_dates_cli as cli
from tests.conftest import make_game, make_user, make_user_game, make_user_game_source


def _game(db, user, appid=1):
    game = make_game(db, steam_appid=appid, name=f"Secret title {appid}")
    source = make_user_game_source(db, make_user_game(db, user, game, playtime_minutes=60), platforms.STEAM)
    source.achievements_unlocked = 2
    db.commit()
    return source


def test_status_before_it_was_ever_started(db):
    user = make_user(db)
    _game(db, user)

    code, lines = cli.run(["status"], db)

    assert code == 0
    assert lines[0] == "state: not started"
    assert "games waiting: 1" in lines


def test_status_shows_progress_and_the_quiet_hours(db):
    user = make_user(db)
    done = _game(db, user, 1)
    _game(db, user, 2)
    db.add(UnlockBackfillMark(user_game_source_id=done.id, outcome="done", attempts=1))
    db.commit()
    unlock_backfill.start(db, user)

    code, lines = cli.run(["status"], db)

    assert code == 0
    assert lines[0] == "state: running"
    assert "games dated: 1" in lines
    assert "games waiting: 1" in lines
    assert "runs: quiet hours only (01:00 to 06:00 UTC)" in lines
    assert not any("Secret" in line for line in lines)


def test_status_says_anytime_when_started_with_it(db):
    user = make_user(db)
    unlock_backfill.start(db, user, anytime=True)
    _, lines = cli.run(["status"], db)
    assert "runs: any time of day" in lines


def test_status_shows_the_note_when_there_is_one(db):
    user = make_user(db)
    unlock_backfill.start(db, user)
    state = unlock_backfill.get_state(db, user)
    state.last_note = unlock_backfill.NOTE_PSN_SIGN_IN
    db.commit()

    _, lines = cli.run(["status"], db)

    assert f"note: {unlock_backfill.NOTE_PSN_SIGN_IN}" in lines


def test_start_pause_resume_stop_move_the_state(db):
    user = make_user(db)

    assert cli.run(["start"], db) == (0, ["Started. It fetches a few games every ten minutes in the quiet hours."])
    assert unlock_backfill.get_state(db, user).status == "running"
    cli.run(["pause"], db)
    assert unlock_backfill.get_state(db, user).status == "paused"
    cli.run(["resume"], db)
    assert unlock_backfill.get_state(db, user).status == "running"
    cli.run(["stop"], db)
    assert unlock_backfill.get_state(db, user).status == "stopped"


def test_start_with_anytime_turns_the_quiet_hours_off(db):
    user = make_user(db)
    code, lines = cli.run(["start", "--anytime"], db)
    assert code == 0
    assert unlock_backfill.get_state(db, user).anytime is True
    assert "any time" in lines[0]


def test_pause_when_nothing_is_running_says_so(db):
    make_user(db)
    code, lines = cli.run(["pause"], db)
    assert code == 1
    assert lines == ["Nothing is running, so there is nothing to pause."]


def test_resume_when_not_paused_says_so(db):
    make_user(db)
    code, lines = cli.run(["resume"], db)
    assert code == 1
    assert "not paused" in lines[0]


def test_an_unknown_command_prints_the_usage(db):
    make_user(db)
    code, lines = cli.run(["fly"], db)
    assert code == 2
    assert lines == [cli.USAGE]
