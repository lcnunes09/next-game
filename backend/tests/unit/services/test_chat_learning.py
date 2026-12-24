"""The local chat-learning store (specs/chat-visible-grounding.md, L1): what is
kept, how to turn it off, view, export and delete it, and that nothing outlives
its retention."""
from datetime import datetime, timedelta, timezone

import pytest

from models import ChatFeedback, ChatTurn
from services import chat_learning
from services.chat_data_cli import run as run_cli
from tests.conftest import make_game, make_user


def _turn(db, user, **over):
    values = dict(thread_id="t1", question="How many games do I own?", answer="You own 3 games.", source="direct",
                  dropped_sentences=0, selectors="fact_sheet,direct_aggregate", model_ms=0)
    values.update(over)
    return chat_learning.record_turn(db, user, **values)


def test_learning_is_on_by_default(db):
    assert chat_learning.is_on(make_user(db)) is True


def test_a_turn_is_stored_with_how_it_was_answered(db):
    user = make_user(db)
    turn = _turn(db, user)
    assert turn is not None and turn.id is not None
    stored = db.query(ChatTurn).one()
    assert (stored.question, stored.source, stored.selectors) == ("How many games do I own?", "direct", "fact_sheet,direct_aggregate")


def test_nothing_is_stored_when_learning_is_off(db):
    user = make_user(db)
    chat_learning.set_enabled(db, user, False)
    assert _turn(db, user) is None
    assert db.query(ChatTurn).count() == 0


def test_turning_it_off_keeps_what_was_already_stored_until_deleted(db):
    user = make_user(db)
    _turn(db, user)
    chat_learning.set_enabled(db, user, False)
    assert db.query(ChatTurn).count() == 1
    assert chat_learning.delete_all(db, user) == {"turns": 1, "feedback": 0, "glossary": 0, "deliveries": 0}
    assert db.query(ChatTurn).count() == 0


def test_feedback_belongs_to_the_turn_and_the_user(db):
    user, other = make_user(db), make_user(db, steam_id="76561198000000002", name="Other")
    turn = _turn(db, user)
    chat_learning.record_feedback(db, user, turn.id, rating=-1, correction="I own 4", game_id=None)
    row = db.query(ChatFeedback).one()
    assert (row.rating, row.correction) == (-1, "I own 4")
    with pytest.raises(chat_learning.TurnNotFound):
        chat_learning.record_feedback(db, other, turn.id, rating=1)


def test_a_correction_may_name_a_game(db):
    user = make_user(db)
    game = make_game(db, steam_appid=77, name="Hades")
    turn = _turn(db, user)
    chat_learning.record_feedback(db, user, turn.id, correction="it is Hades", game_id=game.id)
    assert db.query(ChatFeedback).one().correction_game_id == game.id


def test_a_long_correction_is_cut(db):
    user = make_user(db)
    turn = _turn(db, user)
    chat_learning.record_feedback(db, user, turn.id, correction="x" * 2000)
    assert len(db.query(ChatFeedback).one().correction) == chat_learning.MAX_CORRECTION_CHARS


def test_turns_older_than_the_retention_are_removed(db):
    user = make_user(db)
    old = _turn(db, user)
    old.created_at = datetime.now(timezone.utc) - timedelta(days=31 * 13)
    db.commit()
    assert chat_learning.prune(db, months=12) == 1
    _turn(db, user, question="new")
    assert [t.question for t in db.query(ChatTurn).all()] == ["new"]


def test_storing_a_turn_also_prunes_old_ones(db):
    user = make_user(db)
    old = _turn(db, user)
    old.created_at = datetime.now(timezone.utc) - timedelta(days=31 * 13)
    db.commit()
    _turn(db, user, question="new")
    assert [t.question for t in db.query(ChatTurn).all()] == ["new"]


def test_deleting_a_thread_deletes_its_turns_and_feedback(db):
    user = make_user(db)
    kept = _turn(db, user, thread_id="keep")
    gone = _turn(db, user, thread_id="gone")
    chat_learning.record_feedback(db, user, gone.id, rating=1)
    assert chat_learning.delete_thread(db, user, "gone") == 1
    assert [t.id for t in db.query(ChatTurn).all()] == [kept.id]
    assert db.query(ChatFeedback).count() == 0


def test_status_counts_without_showing_text(db):
    user = make_user(db)
    turn = _turn(db, user)
    chat_learning.record_feedback(db, user, turn.id, rating=1)
    status = chat_learning.status(db, user)
    assert status == {"enabled": True, "turns": 1, "feedback": 1, "glossary": 0, "retention_months": chat_learning.RETENTION_MONTHS}


def test_the_export_holds_no_user_ids_or_paths(db):
    user = make_user(db)
    turn = _turn(db, user)
    chat_learning.record_feedback(db, user, turn.id, rating=-1, correction="wrong")
    rows = chat_learning.export_rows(db, user)
    assert rows[0]["question"] == "How many games do I own?" and rows[0]["rating"] == -1
    assert not {"user_id", "thread_id", "id"} & set(rows[0])


class TestCli:
    def test_status_off_on_delete(self, db):
        make_user(db)
        code, lines = run_cli(["status"], db)
        assert code == 0 and "learning: on" in lines
        assert run_cli(["off"], db) == (0, ["learning: off"])
        assert "learning: off" in run_cli(["status"], db)[1]
        assert run_cli(["on"], db) == (0, ["learning: on"])

    def test_delete_needs_yes(self, db):
        user = make_user(db)
        _turn(db, user)
        code, lines = run_cli(["delete"], db)
        assert code == 2 and db.query(ChatTurn).count() == 1
        code, lines = run_cli(["delete", "--yes"], db)
        assert code == 0 and db.query(ChatTurn).count() == 0

    def test_export_prints_one_json_object_per_turn(self, db):
        import json
        user = make_user(db)
        _turn(db, user)
        code, lines = run_cli(["export"], db)
        assert code == 0 and len(lines) == 1
        assert json.loads(lines[0])["question"] == "How many games do I own?"

    def test_an_unknown_command_prints_the_usage(self, db):
        code, lines = run_cli(["nope"], db)
        assert code == 2 and "usage" in lines[0]


def test_feedback_is_refused_while_learning_is_off(db):
    user = make_user(db)
    turn = _turn(db, user)
    chat_learning.set_enabled(db, user, False)
    with pytest.raises(chat_learning.LearningOff):
        chat_learning.record_feedback(db, user, turn.id, rating=1)
    assert db.query(ChatFeedback).count() == 0


@pytest.mark.parametrize("raw,expected", [(None, 12), ("6", 6), ("", 12), ("abc", 12), ("0", 12), ("-3", 12), ("9999", 12), ("24", 24)])
def test_the_retention_setting_is_validated(raw, expected):
    assert chat_learning.parse_retention(raw) == expected


def test_old_turns_are_also_removed_when_reading_status_or_exporting(db):
    user = make_user(db)
    old = _turn(db, user)
    old.created_at = datetime.now(timezone.utc) - timedelta(days=31 * 13)
    db.commit()
    assert chat_learning.status(db, user)["turns"] == 0
    old2 = _turn(db, user)
    old2.created_at = datetime.now(timezone.utc) - timedelta(days=31 * 13)
    db.commit()
    assert chat_learning.export_rows(db, user) == []


class TestQualityReport:
    def _add(self, db, user, source, ms=100, rating=None, question="q", dropped=0):
        turn = _turn(db, user, source=source, model_ms=ms, question=question, dropped_sentences=dropped)
        if rating is not None:
            chat_learning.record_feedback(db, user, turn.id, rating=rating)
        return turn

    def test_an_empty_store_reports_zeros_not_errors(self, db):
        report = chat_learning.quality_report(db, make_user(db))
        assert report["turns"] == 0
        assert report["corrected_rate"] == report["facts_only_rate"] == 0.0
        assert report["slowest_ms"] == []

    def test_it_counts_sources_and_rates(self, db):
        user = make_user(db)
        for source in ["model", "model", "direct", "direct", "notice"]:
            self._add(db, user, source)
        self._add(db, user, "model_checked", dropped=1)
        self._add(db, user, "facts_only", dropped=2)
        self._add(db, user, "unreliable", dropped=1)
        report = chat_learning.quality_report(db, user)
        assert report["turns"] == 8
        assert report["by_source"] == {"direct": 2, "facts_only": 1, "model": 2, "model_checked": 1, "notice": 1, "unreliable": 1}
        # over the 5 answers the model wrote: direct answers and notices are excluded
        assert report["corrected_rate"] == round(3 / 5, 3)
        assert report["facts_only_rate"] == round(2 / 5, 3)

    def test_a_removed_sentence_counts_even_when_the_answer_fell_back_to_facts(self, db):
        user = make_user(db)
        self._add(db, user, "facts_only", dropped=3)
        self._add(db, user, "model")
        assert chat_learning.quality_report(db, user)["corrected_rate"] == 0.5

    def test_it_counts_thumbs_and_notes(self, db):
        user = make_user(db)
        self._add(db, user, "model", rating=1)
        self._add(db, user, "model", rating=-1)
        turn = self._add(db, user, "model")
        chat_learning.record_feedback(db, user, turn.id, rating=-1, correction="wrong")
        report = chat_learning.quality_report(db, user)
        assert (report["thumbs_up"], report["thumbs_down"], report["notes"]) == (1, 2, 1)

    def test_a_flipped_thumb_counts_once_by_its_latest_value(self, db):
        user = make_user(db)
        turn = self._add(db, user, "model", rating=1)
        chat_learning.record_feedback(db, user, turn.id, rating=-1)
        report = chat_learning.quality_report(db, user)
        assert (report["thumbs_up"], report["thumbs_down"]) == (0, 1)

    def test_slowest_turns_are_figures_only(self, db):
        user = make_user(db)
        for ms in (50, 9000, 300, 70, 4000, 10, 20):
            self._add(db, user, "model", ms=ms, question="a private question")
        report = chat_learning.quality_report(db, user)
        assert report["slowest_ms"] == [9000, 4000, 300, 70, 50]
        assert "private" not in str(report)

    def test_selector_usage_lists_names_only(self, db):
        user = make_user(db)
        _turn(db, user, selectors="fact_sheet,top_played")
        _turn(db, user, selectors="fact_sheet")
        report = chat_learning.quality_report(db, user)
        assert report["selectors"] == {"fact_sheet": 2, "top_played": 1}

    def test_it_is_scoped_to_the_user(self, db):
        user, other = make_user(db), make_user(db, steam_id="76561198000000003", name="Other")
        self._add(db, other, "model")
        assert chat_learning.quality_report(db, user)["turns"] == 0

    def test_it_deletes_nothing(self, db):
        user = make_user(db)
        old = self._add(db, user, "model")
        old.created_at = datetime.now(timezone.utc) - timedelta(days=31 * 13)
        db.commit()
        chat_learning.quality_report(db, user)
        assert db.query(ChatTurn).count() == 1

    def test_it_says_whether_learning_is_on(self, db):
        user = make_user(db)
        assert chat_learning.quality_report(db, user)["enabled"] is True
        chat_learning.set_enabled(db, user, False)
        report = chat_learning.quality_report(db, user)
        assert report["enabled"] is False and report["turns"] == 0


class TestReportCli:
    def test_report_prints_plain_lines_without_text(self, db):
        user = make_user(db)
        _turn(db, user, question="my secret question")
        code, lines = run_cli(["report"], db)
        assert code == 0
        text = "\n".join(lines)
        assert "turns: 1" in text and "secret" not in text

    def test_several_accounts_are_labelled(self, db):
        make_user(db)
        make_user(db, steam_id="76561198000000005", name="Second")
        code, lines = run_cli(["report"], db)
        assert code == 0
        assert [line for line in lines if line.startswith("account ")] == ["account 1 of 2", "account 2 of 2"]

    def test_one_account_has_no_label(self, db):
        make_user(db)
        assert not [line for line in run_cli(["report"], db)[1] if line.startswith("account ")]


class TestGoldenCandidates:
    def _add(self, db, user, question, source="model", rating=None, note=None):
        turn = _turn(db, user, question=question, source=source)
        if rating is not None or note:
            chat_learning.record_feedback(db, user, turn.id, rating=rating, correction=note)
        return turn

    def test_good_answers_are_not_candidates(self, db):
        user = make_user(db)
        self._add(db, user, "fine", "model")
        self._add(db, user, "also fine", "direct", rating=1)
        assert chat_learning.golden_candidates(db, user) == []

    def test_each_kind_of_trouble_is_a_candidate_with_its_reason(self, db):
        user = make_user(db)
        self._add(db, user, "a", "model", note="I own 4")
        self._add(db, user, "b", "model", rating=-1)
        self._add(db, user, "c", "facts_only")
        self._add(db, user, "d", "unreliable")
        self._add(db, user, "e", "model_checked")
        reasons = {c["question"]: c["reason"] for c in chat_learning.golden_candidates(db, user)}
        assert reasons == {"a": "note", "b": "thumbs_down", "c": "facts_only", "d": "unreliable", "e": "model_checked"}

    def test_the_note_is_included_and_worst_first(self, db):
        user = make_user(db)
        self._add(db, user, "slight", "model_checked")
        self._add(db, user, "worst", "model", note="wrong count")
        rows = chat_learning.golden_candidates(db, user)
        assert [r["question"] for r in rows] == ["worst", "slight"]
        assert rows[0]["note"] == "wrong count"

    def test_the_same_question_appears_once(self, db):
        user = make_user(db)
        self._add(db, user, "same", "facts_only")
        self._add(db, user, "same", "model", rating=-1)
        rows = chat_learning.golden_candidates(db, user)
        assert len(rows) == 1 and rows[0]["count"] == 2

    def test_answers_and_ids_are_never_included(self, db):
        user = make_user(db)
        self._add(db, user, "q", "facts_only")
        row = chat_learning.golden_candidates(db, user)[0]
        assert set(row) == {"question", "reason", "source", "note", "count"}

    def test_it_deletes_nothing(self, db):
        user = make_user(db)
        old = self._add(db, user, "ancient", "facts_only")
        old.created_at = datetime.now(timezone.utc) - timedelta(days=31 * 13)
        db.commit()
        chat_learning.golden_candidates(db, user)
        assert db.query(ChatTurn).count() == 1

    def test_it_is_scoped_to_the_user(self, db):
        user, other = make_user(db), make_user(db, steam_id="76561198000000004", name="Other")
        self._add(db, other, "theirs", "facts_only")
        assert chat_learning.golden_candidates(db, user) == []


def test_candidates_cli_prints_one_json_line_per_question(db):
    import json
    user = make_user(db)
    _turn(db, user, question="needs work", source="facts_only")
    code, lines = run_cli(["candidates"], db)
    assert code == 0 and json.loads(lines[0])["question"] == "needs work"
