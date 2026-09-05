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
        assert result.rating_scale.status == "no_data"
        assert result.rating_scale.vs_critics.status == "no_data"
        assert result.hours_vs_love.status == "no_data"


# ── Shared helpers for findings 4 and 5 ─────────────────────────────────

from services.patterns import (  # noqa: E402
    CRITIC_DISAGREEMENT_POINTS,
    DISAGREEMENT_LIMIT,
    MIN_PAIRS_FOR_CRITICS,
    MIN_RATED_FOR_SCALE,
    MIN_RATED_PLAYED_FOR_HOURS,
    _is_run_based,
    _median,
    _pearson,
    hours_vs_love,
    rating_scale,
    vs_critics,
)


def rrow(name, *, rating, hours=10.0, igdb=None, tags=(), genres=(), game_id=None):
    """A rated, played row — the input findings 4 and 5 read."""
    return LibraryRow(
        game_id=game_id or abs(hash(name)) % 100_000,
        name=name,
        playtime_minutes=int(hours * 60),
        status="played",
        last_played=None,
        personal_rating=rating,
        hltb_main=None,
        genres=tuple(genres),
        igdb_rating=igdb,
        steam_tags=tuple(tags),
    )


class TestHelpers:
    def test_pearson_perfect_positive_and_negative(self):
        assert _pearson([1, 2, 3, 4], [10, 20, 30, 40]) == 1.0
        assert _pearson([1, 2, 3, 4], [40, 30, 20, 10]) == -1.0

    def test_pearson_is_none_without_variance_or_enough_points(self):
        assert _pearson([10, 10, 10], [50, 60, 70]) is None
        assert _pearson([1], [2]) is None

    def test_median_even_and_odd(self):
        assert _median([3, 1, 2]) == 2
        assert _median([1, 2, 3, 4]) == 2.5

    def test_is_run_based_by_tag_by_genre_and_case_insensitive(self):
        assert _is_run_based(("Roguelike",), ("Adventure",))
        assert _is_run_based(("Story Rich",), ("Card & Board Game",))
        assert _is_run_based(("survivors-like",), ())
        assert not _is_run_based(("Story Rich", "Open World"), ("Adventure", "RPG"))


# ── Rating scale ────────────────────────────────────────────────────────

class TestRatingScale:
    def test_no_data_below_minimum_ratings(self):
        rows = [rrow(f"g{i}", rating=10) for i in range(MIN_RATED_FOR_SCALE - 1)]
        out = rating_scale(rows)
        assert out.status == "no_data"
        assert f"({MIN_RATED_FOR_SCALE - 1} so far)" in out.note
        assert out.vs_critics.status == "no_data"

    def test_found_when_one_score_dominates_and_reads_the_score_below(self):
        rows = [rrow(f"ten{i}", rating=10) for i in range(7)] + [rrow("a", rating=9), rrow("b", rating=8), rrow("c", rating=6)]
        out = rating_scale(rows)
        assert out.status == "found"
        assert out.headline == "70% of your ratings are a 10 — a 9 from you is a real reservation."
        assert out.modal_score == 10 and out.modal_share_pct == 70
        assert out.median == 10
        assert [b.score for b in out.histogram] == list(range(1, 11))
        assert {b.score: b.count for b in out.histogram}[10] == 7
        assert {b.score: b.count for b in out.histogram}[1] == 0

    def test_found_uses_an_before_eight(self):
        rows = [rrow(f"n{i}", rating=9) for i in range(6)] + [rrow(f"m{i}", rating=7) for i in range(4)]
        assert "an 8 from you is a real reservation" in rating_scale(rows).headline

    def test_found_with_a_low_modal_score_does_not_talk_about_reservations(self):
        rows = [rrow(f"n{i}", rating=6) for i in range(6)] + [rrow(f"m{i}", rating=3 + i) for i in range(4)]
        out = rating_scale(rows)
        assert out.status == "found"
        assert "sits tightly around 6" in out.headline

    def test_no_pattern_when_the_whole_scale_is_used(self):
        rows = [rrow(f"n{i}", rating=(i % 8) + 3) for i in range(16)]
        out = rating_scale(rows)
        assert out.status == "no_pattern"
        assert "You use the whole scale" in out.headline
        assert "run from 3 to 10" in out.headline
        assert out.histogram and out.modal_score is not None


class TestVsCritics:
    def test_no_data_below_minimum_pairs_counts_only_rows_with_both_scores(self):
        rows = [rrow(f"n{i}", rating=8, igdb=80) for i in range(MIN_PAIRS_FOR_CRITICS - 1)] + [rrow("x", rating=9)]
        out = vs_critics(rows)
        assert out.status == "no_data"
        assert out.pairs == MIN_PAIRS_FOR_CRITICS - 1

    def test_no_data_when_ratings_have_no_variance(self):
        rows = [rrow(f"n{i}", rating=10, igdb=50 + i) for i in range(12)]
        out = vs_critics(rows)
        assert out.status == "no_data"
        assert "all the same score" in out.headline

    def test_mostly_agree_names_the_two_biggest_gaps(self):
        rows = [rrow(f"n{i}", rating=5 + (i % 5), igdb=50 + (i % 5) * 10) for i in range(30)]
        rows += [rrow("Forspoken", rating=10, igdb=59), rrow("Overhyped", rating=5, igdb=90)]
        out = vs_critics(rows)
        assert out.status == "found"
        assert out.correlation is not None and out.correlation >= 0.6
        assert out.headline.startswith("You mostly agree with critics")
        assert "Forspoken (you 10/10, IGDB 59)" in out.headline
        assert "Overhyped (you 5/10, IGDB 90)" in out.headline
        assert [d.name for d in out.disagreements[:2]] == ["Forspoken", "Overhyped"]
        assert out.disagreements[0].delta == 41 and out.disagreements[1].delta == -40

    def test_disagreements_need_the_gap_and_are_capped(self):
        rows = [rrow(f"n{i}", rating=5 + (i % 5), igdb=50 + (i % 5) * 10) for i in range(10)]
        rows += [rrow(f"gap{i}", rating=10, igdb=100 - CRITIC_DISAGREEMENT_POINTS - i) for i in range(DISAGREEMENT_LIMIT + 3)]
        rows += [rrow("small", rating=8, igdb=80 - CRITIC_DISAGREEMENT_POINTS + 1)]
        out = vs_critics(rows)
        assert len(out.disagreements) == DISAGREEMENT_LIMIT
        assert all(abs(d.delta) >= CRITIC_DISAGREEMENT_POINTS for d in out.disagreements)
        assert "small" not in [d.name for d in out.disagreements]

    def test_does_not_track_critics_wording(self):
        rows = [rrow(f"n{i}", rating=5 + (i % 5), igdb=90 - (i % 3) * 25) for i in range(15)]
        out = vs_critics(rows)
        assert out.status == "found"
        assert out.correlation is not None and abs(out.correlation) < 0.3
        assert out.headline.startswith("Your taste doesn't track critic scores")


# ── Hours vs. love ──────────────────────────────────────────────────────

class TestHoursVsLove:
    def test_no_data_below_minimum_rated_played(self):
        rows = [rrow(f"n{i}", rating=8, hours=5) for i in range(MIN_RATED_PLAYED_FOR_HOURS - 1)]
        rows.append(LibraryRow(game_id=1, name="unplayed", playtime_minutes=0, status="backlog", last_played=None, personal_rating=9, hltb_main=None, genres=()))
        out = hours_vs_love(rows)
        assert out.status == "no_data"
        assert out.rated_played == MIN_RATED_PLAYED_FOR_HOURS - 1

    def test_no_data_when_all_ratings_identical(self):
        rows = [rrow(f"n{i}", rating=10, hours=2 + i * 5) for i in range(12)]
        assert hours_vs_love(rows).status == "no_data"

    def test_found_groups_split_at_the_users_own_medians(self):
        # Seven 10s and seven 8s (median 9) with hours chosen so the hours
        # median is 23.5 and long play shows up on both scores — hours
        # should not predict the rating here.
        rows = [
            rrow("Long love", rating=10, hours=100),
            rrow("Long love 2", rating=10, hours=60),
            rrow("Long love 3", rating=10, hours=45),
            rrow("Quick love", rating=10, hours=5),
            rrow("Quick love 2", rating=10, hours=6),
            rrow("Quick love 3", rating=10, hours=7),
            rrow("Quick love 4", rating=10, hours=1),
            rrow("Sunk", rating=8, hours=80),
            rrow("Sunk 2", rating=8, hours=50),
            rrow("Cheap 8", rating=8, hours=2),
            rrow("Cheap 8 b", rating=8, hours=3),
            rrow("Cheap 8 c", rating=8, hours=4),
            rrow("Hades II", rating=8, hours=90, tags=("Roguelike", "Action")),
            rrow("Brotato", rating=8, hours=40, genres=("Indie",), tags=("Survivors-like",)),
        ]
        out = hours_vs_love(rows)
        assert out.status == "found"
        assert out.correlation is not None and abs(out.correlation) < 0.4
        assert out.median_rating == 9.0 and out.median_hours == 23.5
        by_key = {g.key: g for g in out.groups}
        assert [e.name for e in by_key["loved_and_played"].examples] == ["Long love", "Long love 2", "Long love 3"]
        assert set(e.name for e in by_key["quick_loves"].examples) == {"Quick love", "Quick love 2", "Quick love 3", "Quick love 4"}
        assert [e.name for e in by_key["long_hours_cooler"].examples] == ["Sunk", "Sunk 2"]
        assert by_key["long_hours_cooler"].count == 2
        assert [g.name for g in out.run_based] == ["Hades II", "Brotato"]
        assert "4 of your top-rated games took under 23.5h" in out.headline
        assert "2 you played for 23.5h+ scored below your usual 9" in out.headline

    def test_no_pattern_when_hours_and_rating_move_together(self):
        rows = [rrow(f"n{i}", rating=min(10, 3 + i), hours=2 ** i) for i in range(10)]
        out = hours_vs_love(rows)
        assert out.status == "no_pattern"
        assert out.headline.startswith("You rate what you play most")
        assert out.groups and out.correlation is not None and out.correlation >= 0.4

    def test_examples_are_capped(self):
        rows = [rrow(f"big{i}", rating=10, hours=100 + i) for i in range(EXAMPLE_LIMIT + 3)]
        rows += [rrow(f"small{i}", rating=6, hours=1 + i) for i in range(EXAMPLE_LIMIT + 3)]
        out = hours_vs_love(rows)
        loved = next(g for g in out.groups if g.key == "loved_and_played")
        assert loved.count == EXAMPLE_LIMIT + 3
        assert len(loved.examples) == EXAMPLE_LIMIT
