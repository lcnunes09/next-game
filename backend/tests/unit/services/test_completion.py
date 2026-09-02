"""
Unit tests for services/completion.py — real per-game completion signal
grounding "Continue Playing" nudges.
"""
from types import SimpleNamespace
from dataclasses import replace

from services.completion import completion_signal


def _source(achievements_total=None, achievements_unlocked=None):
    return SimpleNamespace(achievements_total=achievements_total, achievements_unlocked=achievements_unlocked)


class TestAchievementTierBoundaries:
    def test_49_percent_is_early(self):
        sig = completion_signal(playtime_minutes=600, sources=[], achievement_count=100, achievement_unlocked=49, hltb_main=None)
        assert sig.percent == 49
        assert sig.tier == "early"

    def test_50_percent_is_midway(self):
        sig = completion_signal(playtime_minutes=600, sources=[], achievement_count=100, achievement_unlocked=50, hltb_main=None)
        assert sig.percent == 50
        assert sig.tier == "midway"

    def test_79_percent_is_midway(self):
        sig = completion_signal(playtime_minutes=600, sources=[], achievement_count=100, achievement_unlocked=79, hltb_main=None)
        assert sig.tier == "midway"

    def test_80_percent_is_deep(self):
        sig = completion_signal(playtime_minutes=600, sources=[], achievement_count=100, achievement_unlocked=80, hltb_main=None)
        assert sig.tier == "deep"

    def test_89_percent_is_deep(self):
        sig = completion_signal(playtime_minutes=600, sources=[], achievement_count=100, achievement_unlocked=89, hltb_main=None)
        assert sig.tier == "deep"

    def test_90_percent_is_edge_of_done(self):
        sig = completion_signal(playtime_minutes=600, sources=[], achievement_count=100, achievement_unlocked=90, hltb_main=None)
        assert sig.tier == "edge_of_done"

    def test_99_percent_is_edge_of_done(self):
        sig = completion_signal(playtime_minutes=600, sources=[], achievement_count=100, achievement_unlocked=99, hltb_main=None)
        assert sig.percent == 99
        assert sig.tier == "edge_of_done"

    def test_100_percent_is_complete(self):
        sig = completion_signal(playtime_minutes=600, sources=[], achievement_count=100, achievement_unlocked=100, hltb_main=None)
        assert sig.percent == 100
        assert sig.tier == "complete"

    def test_remaining_count_is_exact(self):
        sig = completion_signal(playtime_minutes=600, sources=[], achievement_count=51, achievement_unlocked=47, hltb_main=None)
        assert sig.remaining == 4


class TestPercentFlooringNeverRoundsUpToComplete:
    def test_199_of_200_floors_to_99_not_100(self):
        """The exact bug a naive round() would introduce: 199/200 = 99.5%,
        which must never present as "100%" — that would tell the user they
        finished a game they didn't."""
        sig = completion_signal(playtime_minutes=600, sources=[], achievement_count=200, achievement_unlocked=199, hltb_main=None)
        assert sig.percent == 99
        assert sig.tier == "edge_of_done"

    def test_0_of_0_is_not_achievements_kind(self):
        """No real achievements to measure — falls through, not a
        degenerate 100%/0% claim."""
        sig = completion_signal(playtime_minutes=600, sources=[], achievement_count=0, achievement_unlocked=0, hltb_main=None)
        assert sig.kind != "achievements"


class TestMultiSourceBestSourceSelection:
    def test_prefers_the_richest_source_over_the_summed_aggregate(self):
        """A game owned on two platforms reports doubled raw counts and an
        averaged score at the UserGame level — stating that would be a
        false claim about either individual platform's own list."""
        sources = [_source(achievements_total=51, achievements_unlocked=47), _source(achievements_total=51, achievements_unlocked=10)]
        sig = completion_signal(playtime_minutes=600, sources=sources, achievement_count=102, achievement_unlocked=57, hltb_main=None)
        assert sig.total == 51
        assert sig.unlocked == 47  # the richer (here: first, tied) source, not the 102/57 sum

    def test_picks_the_larger_total_when_sources_differ(self):
        sources = [_source(achievements_total=10, achievements_unlocked=10), _source(achievements_total=51, achievements_unlocked=20)]
        sig = completion_signal(playtime_minutes=600, sources=sources, achievement_count=61, achievement_unlocked=30, hltb_main=None)
        assert sig.total == 51
        assert sig.unlocked == 20

    def test_falls_back_to_aggregate_when_no_source_has_achievement_data(self):
        sources = [_source(achievements_total=None, achievements_unlocked=None)]
        sig = completion_signal(playtime_minutes=600, sources=sources, achievement_count=40, achievement_unlocked=10, hltb_main=None)
        assert sig.total == 40
        assig_unlocked = sig.unlocked
        assert assig_unlocked == 10

    def test_falls_back_to_aggregate_when_sources_is_empty(self):
        sig = completion_signal(playtime_minutes=600, sources=[], achievement_count=40, achievement_unlocked=10, hltb_main=None)
        assert sig.total == 40
        assert sig.unlocked == 10


class TestHltbFallback:
    def test_used_only_when_achievement_count_is_zero(self):
        sig = completion_signal(playtime_minutes=900, sources=[], achievement_count=0, achievement_unlocked=0, hltb_main=15.0)
        assert sig.kind == "hltb"

    def test_early_ratio(self):
        sig = completion_signal(playtime_minutes=int(15 * 0.1 * 60), sources=[], achievement_count=0, achievement_unlocked=0, hltb_main=15.0)
        assert sig.tier == "early"

    def test_midway_ratio(self):
        sig = completion_signal(playtime_minutes=int(15 * 0.4 * 60), sources=[], achievement_count=0, achievement_unlocked=0, hltb_main=15.0)
        assert sig.tier == "midway"

    def test_deep_ratio(self):
        sig = completion_signal(playtime_minutes=int(15 * 0.8 * 60), sources=[], achievement_count=0, achievement_unlocked=0, hltb_main=15.0)
        assert sig.tier == "deep"

    def test_past_main_story_ratio(self):
        sig = completion_signal(playtime_minutes=int(15 * 1.5 * 60), sources=[], achievement_count=0, achievement_unlocked=0, hltb_main=15.0)
        assert sig.tier == "past_main_story"

    def test_states_real_hour_figures_not_a_derived_percentage(self):
        sig = completion_signal(playtime_minutes=720, sources=[], achievement_count=0, achievement_unlocked=0, hltb_main=15.0)
        assert sig.hours_played == 12.0
        assert sig.hltb_main_hours == 15.0
        assert sig.percent is None


class TestUnknownFallback:
    def test_no_achievements_and_no_hltb_data_is_unknown(self):
        sig = completion_signal(playtime_minutes=600, sources=[], achievement_count=0, achievement_unlocked=0, hltb_main=None)
        assert sig.kind == "unknown"
        assert sig.tier is None

    def test_zero_playtime_with_no_achievements_is_unknown_even_with_hltb_data(self):
        sig = completion_signal(playtime_minutes=0, sources=[], achievement_count=0, achievement_unlocked=0, hltb_main=15.0)
        assert sig.kind == "unknown"

    def test_none_playtime_is_unknown(self):
        sig = completion_signal(playtime_minutes=None, sources=[], achievement_count=0, achievement_unlocked=0, hltb_main=15.0)
        assert sig.kind == "unknown"


class TestNextLockedAchievementName:
    def test_defaults_to_none(self):
        sig = completion_signal(playtime_minutes=600, sources=[], achievement_count=51, achievement_unlocked=47, hltb_main=None)
        assert sig.next_locked_achievement_name is None

    def test_caller_can_attach_it_via_replace(self):
        sig = completion_signal(playtime_minutes=600, sources=[], achievement_count=51, achievement_unlocked=47, hltb_main=None)
        with_name = replace(sig, next_locked_achievement_name="Finish The Story")
        assert with_name.next_locked_achievement_name == "Finish The Story"
        assert with_name.percent == sig.percent  # everything else untouched
