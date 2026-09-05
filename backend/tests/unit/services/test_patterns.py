"""
services/patterns.py — the Insights "Patterns" findings.

Every section builder is exercised on all three outcomes (found /
no_pattern / no_data) with synthetic rows, so the headlines are proven to
be generated from the data rather than tuned to any one account. The pure
builders take plain LibraryRow values; only the two DB tests at the bottom
touch SQLAlchemy.
"""
from datetime import datetime, timedelta, timezone

from services.patterns import (
    ACTIVE_SHARE_MAX,
    EXAMPLE_LIMIT,
    FINISH_GAP_POINTS,
    MIN_OWNED_FOR_NEVER_PLAYED,
    MIN_OWNED_PER_GENRE,
    MIN_PLAYED_FOR_LENGTH,
    MIN_PLAYING_FOR_SHELVED,
    LibraryRow,
    _length_band,
    _recency_band,
    build_patterns,
    length_vs_finishing,
    load_library_rows,
    never_played,
    shelved_playing,
)
from tests.conftest import make_game, make_user, make_user_game

NOW = datetime(2026, 9, 4, tzinfo=timezone.utc)


def row(
    name="Game", *, hours=1.0, status="playing", last_played=None, rating=None, hltb=None, genres=(), game_id=None,
):
    return LibraryRow(
        game_id=game_id or abs(hash(name)) % 100_000,
        name=name,
        playtime_minutes=int(hours * 60),
        status=status,
        last_played=last_played,
        personal_rating=rating,
        hltb_main=hltb,
        genres=tuple(genres),
    )


def days_ago(n: int) -> datetime:
    return NOW - timedelta(days=n)


# ── Length vs. finishing ────────────────────────────────────────────────

class TestLengthBand:
    def test_boundaries_are_lower_inclusive_upper_exclusive(self):
        assert _length_band(4.99)[0] == "<5h"
        assert _length_band(5.0)[0] == "5-15h"
        assert _length_band(29.99)[0] == "15-30h"
        assert _length_band(60.0)[0] == "60h+"
        assert _length_band(500.0)[0] == "60h+"


class TestLengthVsFinishing:
    def test_no_data_below_minimum_played_with_hltb(self):
        rows = [row(f"g{i}", hltb=3.0, status="played") for i in range(MIN_PLAYED_FOR_LENGTH - 1)]
        result = length_vs_finishing(rows)
        assert result.status == "no_data"
        assert str(MIN_PLAYED_FOR_LENGTH) in result.note

    def test_games_without_hltb_or_playtime_do_not_count(self):
        rows = [row(f"g{i}", hltb=None, status="played") for i in range(30)]
        rows += [row(f"u{i}", hours=0, hltb=3.0, status="backlog") for i in range(30)]
        assert length_vs_finishing(rows).status == "no_data"

    def test_found_when_short_games_finish_far_more_than_long_ones(self):
        short = [row(f"s{i}", hltb=3.0, status="played") for i in range(12)]
        long = [row(f"l{i}", hltb=80.0, status="playing") for i in range(12)]
        result = length_vs_finishing(short + long)

        assert result.status == "found"
        assert "100% of games under 5h" in result.headline
        assert "0% of games over 60h" in result.headline
        by_label = {b.label: b for b in result.buckets}
        assert by_label["<5h"].finished_pct == 100.0
        assert by_label["60h+"].finished_pct == 0.0
        assert by_label["<5h"].games == 12

    def test_found_wording_flips_when_long_games_finish_more(self):
        short = [row(f"s{i}", hltb=3.0, status="playing") for i in range(12)]
        long = [row(f"l{i}", hltb=80.0, status="played") for i in range(12)]
        result = length_vs_finishing(short + long)
        assert result.status == "found"
        assert result.headline.startswith("You finish 100% of games over 60h")

    def test_no_pattern_when_the_ends_are_within_the_gap(self):
        # 50% finished in both bands — a gap of 0 < FINISH_GAP_POINTS.
        short = [row(f"s{i}", hltb=3.0, status="played" if i % 2 else "playing") for i in range(12)]
        long = [row(f"l{i}", hltb=80.0, status="played" if i % 2 else "playing") for i in range(12)]
        result = length_vs_finishing(short + long)
        assert result.status == "no_pattern"
        assert "doesn't change whether you finish" in result.headline
        assert FINISH_GAP_POINTS > 0

    def test_rating_sentence_uses_the_longest_band_with_enough_ratings(self):
        # 60h+ is played but unrated; 15-30h is the longest *rated* band.
        short = [row(f"s{i}", hltb=3.0, status="played", rating=7) for i in range(12)]
        mid = [row(f"m{i}", hltb=20.0, status="played", rating=9) for i in range(4)]
        long = [row(f"l{i}", hltb=80.0, status="playing") for i in range(6)]
        result = length_vs_finishing(short + mid + long)

        assert "rate highest (9.0 for 15-30h long vs 7.0 for under 5h)" in result.headline
        by_label = {b.label: b for b in result.buckets}
        assert by_label["60h+"].avg_rating is None  # no ratings, so none quoted

    def test_rating_sentence_omitted_when_too_few_rated_per_band(self):
        short = [row(f"s{i}", hltb=3.0, status="played", rating=7 if i < 2 else None) for i in range(12)]
        long = [row(f"l{i}", hltb=80.0, status="playing", rating=10 if i < 2 else None) for i in range(12)]
        result = length_vs_finishing(short + long)
        assert "rate" not in result.headline

    def test_single_populated_band_is_no_data_not_a_fake_comparison(self):
        rows = [row(f"g{i}", hltb=3.0, status="played") for i in range(25)]
        result = length_vs_finishing(rows)
        assert result.status == "no_data"
        assert "one length" in result.headline


# ── Shelved, not playing ────────────────────────────────────────────────

class TestRecencyBand:
    def test_bands(self):
        assert _recency_band(days_ago(1), NOW) == "active"
        assert _recency_band(days_ago(29), NOW) == "active"
        assert _recency_band(days_ago(30), NOW) == "recent"
        assert _recency_band(days_ago(89), NOW) == "recent"
        assert _recency_band(days_ago(90), NOW) == "stale"
        assert _recency_band(days_ago(364), NOW) == "stale"
        assert _recency_band(days_ago(365), NOW) == "shelved"

    def test_missing_last_played_counts_as_shelved(self):
        assert _recency_band(None, NOW) == "shelved"

    def test_naive_datetimes_are_treated_as_utc(self):
        assert _recency_band(NOW.replace(tzinfo=None) - timedelta(days=1), NOW) == "active"


class TestShelvedPlaying:
    def test_no_data_below_minimum_playing(self):
        rows = [row(f"g{i}", status="playing", last_played=days_ago(1)) for i in range(MIN_PLAYING_FOR_SHELVED - 1)]
        rows += [row(f"p{i}", status="played", last_played=days_ago(500)) for i in range(20)]
        result = shelved_playing(rows, now=NOW)
        assert result.status == "no_data"
        assert result.total_playing == MIN_PLAYING_FOR_SHELVED - 1

    def test_found_when_most_playing_games_are_shelved(self):
        rows = [row("Active One", status="playing", last_played=days_ago(3), hours=5)]
        rows += [row(f"Stale {i}", status="playing", last_played=days_ago(120), hours=10 + i) for i in range(2)]
        rows += [row(f"Shelved {i}", status="playing", last_played=days_ago(400), hours=20 + i) for i in range(7)]
        rows += [row("Finished", status="played", last_played=days_ago(2))]  # ignored: not Playing
        result = shelved_playing(rows, now=NOW)

        assert result.status == "found"
        assert result.total_playing == 10
        assert "10 games are marked Playing" in result.headline
        assert "only 1 was touched" in result.headline
        assert "7 haven't been opened in over a year" in result.headline
        by_label = {b.label: b for b in result.buckets}
        assert (by_label["active"].games, by_label["stale"].games, by_label["shelved"].games) == (1, 2, 7)

    def test_top_shelved_is_stale_plus_shelved_by_hours_capped(self):
        rows = [row(f"Shelved {i}", status="playing", last_played=days_ago(400), hours=i) for i in range(1, 9)]
        rows += [row("Active", status="playing", last_played=days_ago(1), hours=100)]
        result = shelved_playing(rows, now=NOW)

        assert len(result.top_shelved) == EXAMPLE_LIMIT
        assert [g.name for g in result.top_shelved][:2] == ["Shelved 8", "Shelved 7"]
        assert all(g.name != "Active" for g in result.top_shelved)

    def test_no_pattern_when_the_playing_list_is_active(self):
        rows = [row(f"g{i}", status="playing", last_played=days_ago(i)) for i in range(10)]
        result = shelved_playing(rows, now=NOW)
        assert result.status == "no_pattern"
        assert "genuinely active" in result.headline
        assert ACTIVE_SHARE_MAX < 1.0

    def test_plural_were_when_more_than_one_active(self):
        rows = [row(f"a{i}", status="playing", last_played=days_ago(1)) for i in range(2)]
        rows += [row(f"s{i}", status="playing", last_played=days_ago(400)) for i in range(8)]
        assert "only 2 were touched" in shelved_playing(rows, now=NOW).headline


# ── Bought but never played ─────────────────────────────────────────────

class TestNeverPlayed:
    def test_no_data_below_minimum_owned(self):
        rows = [row(f"g{i}", hours=0) for i in range(MIN_OWNED_FOR_NEVER_PLAYED - 1)]
        result = never_played(rows)
        assert result.status == "no_data"
        assert result.owned == MIN_OWNED_FOR_NEVER_PLAYED - 1

    def test_found_with_genre_breakdown_in_headline(self):
        rows = [row(f"vn{i}", hours=0, genres=("Visual Novel",)) for i in range(4)]
        rows += [row("vn played", hours=2, genres=("Visual Novel",))]           # 4/5 = 80%
        rows += [row(f"sh{i}", hours=0, genres=("Shooter",)) for i in range(3)]
        rows += [row(f"sh played {i}", hours=2, genres=("Shooter",)) for i in range(2)]  # 3/5 = 60%
        rows += [row(f"rpg{i}", hours=5, genres=("RPG",)) for i in range(10)]   # 0%
        rows += [row(f"tiny{i}", hours=0, genres=("Tactical",)) for i in range(2)]  # <5 owned: excluded
        result = never_played(rows)

        assert result.status == "found"
        assert result.owned == 22 and result.untouched == 9
        assert result.untouched_pct == round(100 * 9 / 22)
        assert result.headline.startswith("9 of 22 games (41%) have never been opened")
        assert "most often Visual Novel (80%) and Shooter (60%)" in result.headline
        assert [g.genre for g in result.by_genre][:2] == ["Visual Novel", "Shooter"]
        assert all(g.genre != "Tactical" for g in result.by_genre)
        assert all(g.owned >= MIN_OWNED_PER_GENRE for g in result.by_genre)

    def test_no_pattern_when_the_library_is_mostly_played(self):
        rows = [row(f"g{i}", hours=3, genres=("RPG",)) for i in range(28)]
        rows += [row(f"u{i}", hours=0, genres=("RPG",)) for i in range(2)]
        result = never_played(rows)
        assert result.status == "no_pattern"
        assert "You play what you buy" in result.headline

    def test_by_genre_is_capped_and_sorted_by_untouched_share(self):
        rows = []
        for gi in range(8):
            rows += [row(f"g{gi}-u{i}", hours=0, genres=(f"Genre{gi}",)) for i in range(gi + 1)]
            rows += [row(f"g{gi}-p{i}", hours=1, genres=(f"Genre{gi}",)) for i in range(9 - gi)]
        result = never_played(rows)
        assert len(result.by_genre) == EXAMPLE_LIMIT
        pcts = [g.untouched_pct for g in result.by_genre]
        assert pcts == sorted(pcts, reverse=True)


# ── DB-backed loading and assembly ──────────────────────────────────────

class TestLoadLibraryRows:
    def test_maps_fields_and_excludes_hidden_games(self, db):
        user = make_user(db)
        shown = make_game(db, steam_appid=1, name="Shown", genres=["RPG"], hltb_main=12.5)
        hidden = make_game(db, steam_appid=2, name="Hidden")
        make_user_game(db, user, shown, playtime_minutes=90, status="playing", personal_rating=8)
        make_user_game(db, user, hidden, playtime_minutes=90, hidden=True)

        rows = load_library_rows(user, db)

        assert [r.name for r in rows] == ["Shown"]
        r = rows[0]
        assert (r.playtime_minutes, r.status, r.personal_rating, r.hltb_main, r.genres) == (90, "playing", 8, 12.5, ("RPG",))
        assert r.hours == 1.5 and r.played and not r.finished


class TestBuildPatterns:
    def test_fresh_account_yields_no_data_everywhere_never_a_fabricated_headline(self, db):
        user = make_user(db)
        result = build_patterns(user, db)
        assert result.length_vs_finishing.status == "no_data"
        assert result.shelved_playing.status == "no_data"
        assert result.never_played.status == "no_data"
