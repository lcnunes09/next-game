"""
Unit tests for services/nudge_reasons.py — the deterministic "reasons to
pick this back up" the Continue Playing nudge is built from (see
specs/enhanced-recommendations.md Phase 7 Round 3).
"""
import pytest

from services.completion import CompletionSignal
from services.nudge_reasons import (
    MAX_NUDGE_REASONS,
    ComparisonSeed,
    ReviewQuote,
    build_nudge_reasons,
    licensed_numbers,
    licensed_terms,
    render_nudge_fallback,
    trim_quote,
)


def _completion(**overrides) -> CompletionSignal:
    base = dict(
        kind="achievements", tier="early", percent=2, unlocked=3, total=137, remaining=134,
        hours_played=0.5, hltb_main_hours=None, hltb_ratio=None, next_locked_achievement_name=None,
    )
    base.update(overrides)
    return CompletionSignal(**base)


def _build(**overrides):
    base = dict(
        game_name="Some Game", genres=[], themes=[], descriptor_tags=[], description=None,
        igdb_rating=None, igdb_rating_count=None, review_sentiment=None, hltb_main=None,
        user_avg_playtime_hours=None, completion=None, playtime_minutes=300, comparisons=[],
        questionnaire=None, best_review=None,
    )
    base.update(overrides)
    return build_nudge_reasons(**base)


def _kinds(reasons):
    return [r.kind for r in reasons]


class TestProgressReason:
    @pytest.mark.parametrize("tier,unlocked,total,percent,remaining", [
        ("edge_of_done", 47, 50, 94, 3),
        ("deep", 45, 55, 81, 10),
        ("midway", 30, 55, 54, 25),
        ("early", 3, 137, 2, 134),
    ])
    def test_achievement_progress_is_never_a_reason(self, tier, unlocked, total, percent, remaining):
        """User, verbatim: "focusing in achievement completion, and I don't
        want that AT ALL." An achievement percentage says nothing about how
        much of the GAME is left — a game can be finished at 82%."""
        reasons = _build(
            completion=_completion(tier=tier, percent=percent, unlocked=unlocked, total=total, remaining=remaining),
            igdb_rating=88.0, igdb_rating_count=216,
        )
        assert "progress" not in _kinds(reasons)
        pct, _, counts = licensed_numbers(reasons)
        assert counts == set()
        assert pct == {88.0}  # only the rating — never the achievement percentage
        assert all("achievement" not in r.text.lower() and "%" not in r.text for r in reasons)
        assert all("done" not in (r.chip or "") for r in reasons)

    def test_early_tier_licenses_no_percentage_at_all(self):
        reasons = _build(completion=_completion(tier="early", percent=2), playtime_minutes=30)
        assert "progress" not in _kinds(reasons)
        pct, _, counts = licensed_numbers(reasons)
        assert pct == set() and counts == set()
        assert all("%" not in r.text for r in reasons)

    def test_barely_started_is_context_only_and_mentions_no_numbers(self):
        reasons = _build(completion=_completion(tier="early"), playtime_minutes=30)
        assert reasons[-1].kind == "barely_started"
        assert reasons[-1].text == "You barely opened it."

    def test_hltb_midway_states_three_real_hour_figures(self):
        sig = _completion(kind="hltb", tier="midway", percent=None, unlocked=None, total=None, remaining=None,
                          hours_played=6.0, hltb_main_hours=15.0, hltb_ratio=0.4)
        reasons = _build(completion=sig)
        assert reasons[0].text == "You've played about 6.0h of a ~15.0h main story — roughly 9h to go."
        assert reasons[0].known_hours == {6.0, 15.0, 9.0}

    def test_past_main_story_never_claims_finished(self):
        sig = _completion(kind="hltb", tier="past_main_story", percent=None, unlocked=None, total=None,
                          remaining=None, hours_played=30.0, hltb_main_hours=15.0, hltb_ratio=2.0)
        reasons = _build(completion=sig)
        assert reasons[0].kind == "progress"
        assert "finish" not in reasons[0].text.lower()


class TestTasteMatchReason:
    def test_favorite_beats_a_higher_blended_score(self):
        """Hades II (favorite, Jaccard 1.0) can sit behind Bastion (1h
        played) on blended score — the favorite is the reason it should
        still win."""
        bastion = ComparisonSeed(name="Bastion", shared_genres=("Adventure", "Indie", "Role-playing (RPG)"),
                                 shared_themes=("Action", "Fantasy"), blended_score=0.83)
        hades = ComparisonSeed(name="Hades II", shared_genres=("Adventure", "Indie", "Role-playing (RPG)"),
                               shared_themes=("Action", "Fantasy"), is_favorite=True, blended_score=0.73)
        reasons = _build(comparisons=[bastion, hades])
        taste = next(r for r in reasons if r.kind == "taste_match")
        assert taste.named_game == "Hades II"
        assert "one of your favorites" in taste.text

    def test_finished_beats_top_played(self):
        top = ComparisonSeed(name="Top", shared_themes=("Stealth",), is_top_played=True, blended_score=0.9)
        done = ComparisonSeed(name="Done", shared_themes=("Stealth",), finished=True, blended_score=0.5)
        taste = next(r for r in _build(comparisons=[top, done]) if r.kind == "taste_match")
        assert taste.named_game == "Done"
        assert "a game you finished" in taste.text

    def test_generic_traits_are_skipped_when_something_specific_exists(self):
        seed = ComparisonSeed(name="AC Shadows", shared_genres=("Adventure", "Role-playing (RPG)"),
                              shared_themes=("Action", "Historical", "Stealth"), is_favorite=True)
        taste = next(r for r in _build(comparisons=[seed]) if r.kind == "taste_match")
        assert taste.text == "It shares Historical and Stealth with AC Shadows, one of your favorites."
        assert taste.given_terms == {"historical", "stealth"}
        assert taste.chip == "Like AC Shadows: Historical + Stealth"

    def test_generic_traits_are_used_only_as_a_last_resort(self):
        seed = ComparisonSeed(name="Other", shared_genres=("Adventure",), shared_themes=("Action",))
        taste = next(r for r in _build(comparisons=[seed]) if r.kind == "taste_match")
        assert "Action and Adventure" in taste.text

    def test_no_hours_field_exists_on_a_comparison_seed(self):
        """The original non-sequitur's mechanism — structurally impossible now."""
        assert not any("hour" in f or "playtime" in f for f in ComparisonSeed.__dataclass_fields__)


class TestQualityReasons:
    def test_strong_rating_with_positive_sentiment(self):
        reasons = _build(igdb_rating=93.4, igdb_rating_count=500, review_sentiment=0.7)
        q = next(r for r in reasons if r.kind == "quality")
        assert q.text == "It's rated 93/100 on IGDB, and separately, Steam reviews are overwhelmingly positive."
        assert q.known_percentages == {93.0}
        assert q.priority == 11

    def test_rating_below_the_count_floor_is_ignored(self):
        assert "quality" not in _kinds(_build(igdb_rating=99.0, igdb_rating_count=3))

    def test_good_rating(self):
        q = next(r for r in _build(igdb_rating=74.0, igdb_rating_count=20) if r.kind == "quality")
        assert q.text == "It's a solid 74/100 on IGDB."

    def test_lean_positive_needs_both_rating_and_sentiment(self):
        q = next(r for r in _build(igdb_rating=64.0, igdb_rating_count=20, review_sentiment=0.3) if r.kind == "quality")
        assert q.text == "Reviews lean positive on it (64/100 on IGDB)."
        assert "quality" not in _kinds(_build(igdb_rating=64.0, igdb_rating_count=20, review_sentiment=0.0))

    def test_warning_for_a_low_rating_is_honest_and_licenses_the_number(self):
        """Windbound: 45/100, sentiment -0.10 — never spun into praise."""
        reasons = _build(igdb_rating=45.1, igdb_rating_count=21, review_sentiment=-0.1)
        assert "quality" not in _kinds(reasons)
        w = next(r for r in reasons if r.kind == "quality_warning")
        assert w.text == "Fair warning: reviews are mixed on it (45/100 on IGDB) — go in knowing that."
        assert w.known_percentages == {45.0}
        assert w.chip == "Mixed reviews"

    def test_warning_is_harsher_below_the_hard_bar(self):
        w = next(r for r in _build(igdb_rating=35.0, igdb_rating_count=21) if r.kind == "quality_warning")
        assert "mixed-to-negative" in w.text

    def test_warning_is_appended_even_beyond_the_top_three(self):
        seed = ComparisonSeed(name="Fav", shared_themes=("Stealth",), is_favorite=True)
        reasons = _build(
            igdb_rating=45.0, igdb_rating_count=21,
            comparisons=[seed], hltb_main=30.0, user_avg_playtime_hours=25.0,
            questionnaire={"q6_themes": ["Stealth"]}, themes=["Stealth"],
        )
        assert len(reasons) == MAX_NUDGE_REASONS + 1
        assert reasons[-1].kind == "quality_warning"


class TestQuestionnaireReason:
    def test_q1_story_driven_matches_a_story_rich_tag(self):
        q = next(r for r in _build(
            questionnaire={"q1_gameplay_preference": ["Story-driven and narrative-focused"]},
            descriptor_tags=["Action-Adventure", "Story Rich", "Puzzle"],
        ) if r.kind == "questionnaire")
        assert q.text == 'You said you look for story-driven games, and players tag it "Story Rich".'
        assert q.given_terms == {"story rich"}
        assert q.chip == "Story Rich"

    def test_stored_igdb_vocabulary_matches_not_option_labels(self):
        """Stored q5/q6 values are IGDB vocabulary ("Science fiction"), not
        the questionnaire's own labels ("Sci-Fi")."""
        q = next(r for r in _build(
            questionnaire={"q6_themes": ["Science fiction", "Historical"], "q5_genres": ["Puzzle"]},
            themes=["Action", "Science fiction"], genres=["Puzzle", "Adventure"],
        ) if r.kind == "questionnaire")
        assert q.text == "It's built around Science fiction and Puzzle, which you picked as favorites."
        assert "questionnaire" not in _kinds(_build(questionnaire={"q6_themes": ["Sci-Fi"]}, themes=["Science fiction"]))

    def test_generic_picks_alone_give_no_reason(self):
        assert "questionnaire" not in _kinds(_build(
            questionnaire={"q6_themes": ["Action"], "q5_genres": ["Adventure", "Indie"]},
            themes=["Action"], genres=["Adventure", "Indie"],
        ))


class TestLengthFitReason:
    def test_short_story_for_an_unfinished_game(self):
        r = next(x for x in _build(hltb_main=4.5, completion=_completion(tier="early"), playtime_minutes=30) if x.kind == "length_fit")
        assert r.text == "Its main story is only ~4h — you could finish it in an evening or two."
        assert r.known_hours == {4.0}

    def test_short_story_is_not_a_reason_for_a_deep_game(self):
        reasons = _build(hltb_main=4.5, completion=_completion(tier="deep", percent=81, unlocked=45, total=55, remaining=10))
        assert "length_fit" not in _kinds(reasons)

    def test_typical_length_fit_against_the_players_average(self):
        r = next(x for x in _build(hltb_main=30.0, user_avg_playtime_hours=25.0) if x.kind == "length_fit")
        assert r.text == "At ~30h, it's about the length of games you usually finish."
        assert "length_fit" not in _kinds(_build(hltb_main=80.0, user_avg_playtime_hours=25.0))

    def test_no_length_reason_once_most_of_the_story_length_is_already_played(self):
        """89h played vs a ~27h main story can get "about the length of
        games you usually finish"."""
        assert "length_fit" not in _kinds(_build(hltb_main=27.0, user_avg_playtime_hours=25.0, playtime_minutes=89 * 60))
        assert "length_fit" not in _kinds(_build(hltb_main=27.0, user_avg_playtime_hours=25.0, playtime_minutes=21 * 60))
        assert "length_fit" in _kinds(_build(hltb_main=27.0, user_avg_playtime_hours=25.0, playtime_minutes=10 * 60))
        # Short-story variant too.
        assert "length_fit" not in _kinds(_build(hltb_main=4.5, completion=_completion(tier="early"), playtime_minutes=4 * 60))


class TestReviewReason:
    def test_uses_a_digit_free_positive_quote(self):
        r = next(x for x in _build(best_review=ReviewQuote("Amazing combat and a genuinely moving story throughout.")) if x.kind == "review")
        assert r.text == 'One Steam reviewer put it this way: "Amazing combat and a genuinely moving story throughout."'

    def test_a_quote_with_a_digit_is_skipped(self):
        assert "review" not in _kinds(_build(best_review=ReviewQuote("Put 200 hours in and still finding new things to do here.")))

    def test_a_critical_quote_is_skipped(self):
        assert "review" not in _kinds(_build(best_review=ReviewQuote("Genuinely one of the worst games I have ever played.", voted_up=False)))

    def test_trim_quote_cuts_at_a_sentence_end(self):
        long = "This game is a masterpiece of atmosphere and design that never lets up. " * 4
        out = trim_quote(long)
        assert out is not None and out.endswith(".") and len(out) <= 141
        assert trim_quote("Too short.") is None


class TestSelection:
    def test_at_most_three_reasons_never_two_of_a_kind(self):
        seed = ComparisonSeed(name="Fav", shared_themes=("Stealth",), is_favorite=True)
        reasons = _build(
            igdb_rating=88.0, igdb_rating_count=216,
            completion=_completion(tier="deep", percent=81, unlocked=45, total=55, remaining=10),
            comparisons=[seed], hltb_main=16.0, user_avg_playtime_hours=20.0,
            questionnaire={"q1_gameplay_preference": ["Story-driven and narrative-focused"]},
            descriptor_tags=["Story Rich"], best_review=ReviewQuote("A wonderfully paced adventure with real heart."),
        )
        assert len(reasons) == MAX_NUDGE_REASONS
        assert _kinds(reasons) == ["taste_match", "quality", "questionnaire"]
        assert len(set(_kinds(reasons))) == len(reasons)

    def test_premise_only_fills_in_when_little_else_exists(self):
        reasons = _build(description="Shipwrecked on an island, explore and adapt to stay alive. More text here.")
        assert _kinds(reasons) == ["premise"]
        assert reasons[0].text == "What it's about: Shipwrecked on an island, explore and adapt to stay alive."
        seed = ComparisonSeed(name="Fav", shared_themes=("Stealth",), is_favorite=True)
        rich = _build(description="Shipwrecked on an island.", comparisons=[seed], igdb_rating=88.0, igdb_rating_count=216)
        assert "premise" not in _kinds(rich)

    def test_licensed_unions(self):
        seed = ComparisonSeed(name="Fav", shared_themes=("Stealth",), is_favorite=True)
        reasons = _build(
            igdb_rating=88.0, igdb_rating_count=216,
            completion=_completion(tier="deep", percent=81, unlocked=45, total=55, remaining=10),
            comparisons=[seed],
        )
        pct, hours, counts = licensed_numbers(reasons)
        assert pct == {88.0}
        assert counts == set()  # achievement counts are never licensed any more
        assert hours == set()
        assert licensed_terms(reasons) == {"stealth"}


class TestRenderFallback:
    def test_names_the_game_first_and_states_every_reason(self):
        seed = ComparisonSeed(name="Hades II", shared_themes=("Fantasy",), shared_genres=("Platform",), is_favorite=True)
        reasons = _build(comparisons=[seed], igdb_rating=84.0, igdb_rating_count=127, review_sentiment=0.69, hltb_main=4.5,
                         completion=_completion(tier="early"), playtime_minutes=30)
        text = render_nudge_fallback("Momodora", reasons, status="playing", staleness_label="26 months")
        assert text.startswith("Momodora is worth picking back up: it shares Fantasy and Platform with Hades II, one of your favorites.")
        assert "84/100" in text and "~4h" in text
        assert "%" not in text

    def test_paused_prefix_and_warning_kept_verbatim(self):
        reasons = _build(igdb_rating=45.0, igdb_rating_count=21)
        text = render_nudge_fallback("Windbound", reasons, status="paused", staleness_label="26 months")
        assert text.startswith("You paused this one deliberately — Windbound")
        assert "Fair warning: reviews are mixed on it (45/100 on IGDB) — go in knowing that." in text

    def test_no_reasons_still_names_the_game(self):
        text = render_nudge_fallback("Some Game", [], status="playing", staleness_label="3 months")
        assert "Some Game" in text
