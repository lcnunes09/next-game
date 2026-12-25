"""`next-game data recs-compare`: the offline ranker comparison run on a real library
(specs/enhanced-recommendations.md Phase 6). It reads, compares and reports; it
must never change the database, and the report must be plain language with no
game names or ids."""
import random
from unittest.mock import patch

from services.recs_compare_cli import USAGE, run
from tests.conftest import make_game, make_user, make_user_game


def _synthetic(n, label_fn, seed=1):
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        a, b = rng.random(), rng.random()
        out.append({"features": {"a": a, "b": b}, "label": int(label_fn(a, b))})
    return out


def _report(db, examples):
    with patch("services.recs_compare_cli.build_training_examples", return_value=examples):
        code, lines = run([], db)
    assert code == 0
    return "\n".join(lines)


def test_a_small_library_says_there_is_not_enough_to_compare(db):
    user = make_user(db)
    make_user_game(db, user, make_game(db, steam_appid=1), playtime_minutes=300, status="played")

    code, lines = run([], db)
    text = "\n".join(lines)

    assert code == 0
    assert "not enough" in text.lower()
    assert "1 example" in text
    assert "Nothing was changed" in text


def test_a_clear_signal_reports_scores_and_no_upgrade(db):
    make_user(db)
    text = _report(db, _synthetic(300, lambda a, b: a > 0.5))

    assert "Baseline" in text and "Candidate" in text
    assert "no upgrade" in text.lower()
    assert "300 examples" in text


def test_a_hard_to_learn_library_reports_the_verdict_in_words(db):
    make_user(db)
    text = _report(db, _synthetic(300, lambda a, b: (a > 0.5) != (b > 0.5)))

    assert "Verdict:" in text
    assert "Baseline" in text and "Candidate" in text


def test_the_report_explains_the_score_and_the_limits(db):
    make_user(db)
    text = _report(db, _synthetic(300, lambda a, b: a > 0.5))

    assert "0 to 1" in text
    assert "random" in text.lower()  # the holdout is not time-ordered


def test_the_report_names_no_game_and_no_id(db):
    user = make_user(db)
    game = make_game(db, steam_appid=424242, name="Secretly Named Game")
    make_user_game(db, user, game, playtime_minutes=300, status="played")

    code, lines = run([], db)
    text = "\n".join(lines)

    assert "Secretly Named Game" not in text
    assert "424242" not in text


def test_it_changes_nothing_in_the_database(db):
    from sqlalchemy import event
    user = make_user(db)
    for i in range(6):
        make_user_game(db, user, make_game(db, steam_appid=i + 1), playtime_minutes=90 * i, status="played")
    flushed = []
    event.listen(db, "before_flush", lambda *a: flushed.append(True))

    run([], db)

    assert flushed == []
    assert not db.new and not db.dirty and not db.deleted


def test_each_account_gets_its_own_section(db):
    make_user(db)
    make_user(db, steam_id="76561198000000002", name="Other")
    with patch("services.recs_compare_cli.build_training_examples", return_value=[]):
        code, lines = run([], db)

    assert code == 0
    assert sum(1 for line in lines if line.startswith("Account ")) == 2


def test_no_accounts_is_said_plainly(db):
    code, lines = run([], db)
    assert code == 0
    assert "no account" in "\n".join(lines).lower()


def test_unknown_arguments_print_usage_and_fail(db):
    code, lines = run(["--surprise"], db)
    assert code == 2
    assert lines == [USAGE]
