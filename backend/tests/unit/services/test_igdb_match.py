"""
Matching a game to IGDB by name.

A wrong match is silent: the game acquires another game's genres, the
recommender learns from them, and nothing errors. So the cases that matter most
here are the ones that must be *refused*.
"""
from services import igdb_match
from services.igdb_match import MIN_CONFIDENCE, best_match, normalise, search_term, similarity


def _candidate(name: str, year: int | None = None) -> dict:
    from datetime import datetime, timezone

    out = {"id": abs(hash(name)) % 100000, "name": name}
    if year:
        out["first_release_date"] = int(datetime(year, 6, 1, tzinfo=timezone.utc).timestamp())
    return out


# ── Normalisation ─────────────────────────────────────────────────────────────

def test_trademark_symbols_do_not_become_letters():
    """NFKD turns "™" into "TM", which would weld itself onto the last word."""
    assert normalise("Halo: The Master Chief Collection™") == "halo the master chief collection"
    assert "tm" not in normalise("LEGO® Star Wars™: The Skywalker Saga").split()


def test_accents_are_folded():
    assert normalise("Pokémon Infinite Fusion") == "pokemon infinite fusion"


def test_edition_noise_is_dropped():
    assert normalise("Forza Horizon 5 Premium Edition") == "forza horizon 5"
    assert normalise("The Witcher 3 Game of the Year Edition") == "witcher 3"


def test_a_title_that_is_only_an_article_survives():
    """Stripping "The" from "The Order" must not leave nothing."""
    assert normalise("The Order") == "order"
    assert normalise("The") != ""


# ── Matches that must be refused ──────────────────────────────────────────────

def test_a_different_entry_in_a_series_is_not_a_match():
    """
    Sequence similarity is nearly blind to this: raw ratios put these at 0.93
    and 0.91, comfortably over the threshold, which is why numerals are
    compared separately.
    """
    assert similarity("Forza Horizon 5", "Forza Horizon 4") < MIN_CONFIDENCE
    assert similarity("Final Fantasy VII", "Final Fantasy XV") < MIN_CONFIDENCE
    assert similarity("Portal", "Portal 2") < MIN_CONFIDENCE


def test_superficially_similar_names_are_not_matched():
    assert similarity("Jusant", "Just Cause") < MIN_CONFIDENCE


def test_a_weak_best_candidate_yields_no_match():
    match, score, method = best_match("Cocoon", [_candidate("Jade Cocoon: Story of the Tamamayu")])
    assert match is None
    assert method == "none"
    assert score < MIN_CONFIDENCE


# ── Matches that must be made ─────────────────────────────────────────────────

def test_an_edition_suffix_still_matches():
    match, score, method = best_match("Forza Horizon 5", [_candidate("Forza Horizon 5: Premium Edition")])
    assert match is not None
    assert score >= MIN_CONFIDENCE


def test_the_best_candidate_wins_not_the_first():
    """
    IGDB's own ordering is not reliable: searching "Cocoon" returns "Jade
    Cocoon: Story of the Tamamayu" first. Taking the top hit would have given
    Cocoon another game's metadata.
    """
    candidates = [_candidate("Jade Cocoon: Story of the Tamamayu"), _candidate("Cocoon")]
    match, score, method = best_match("Cocoon", candidates)
    assert match["name"] == "Cocoon"
    assert method == "name_exact"


def test_release_year_breaks_a_tie_between_same_named_games():
    candidates = [_candidate("Doom", 1993), _candidate("Doom", 2016)]
    match, score, _ = best_match("Doom", candidates, release_year=2016)
    assert match is not None
    assert igdb_match._year_of(match) == 2016


def test_release_year_cannot_rescue_a_bad_name():
    match, _, method = best_match("Jusant", [_candidate("Just Cause", 2023)], release_year=2023)
    assert match is None
    assert method == "none"


# ── The IGDB search term ──────────────────────────────────────────────────────

def test_search_term_strips_symbols_that_return_nothing():
    """
    Verified live: "LEGO® Star Wars™: The Skywalker Saga" returns 0 candidates
    from IGDB while the same name without the symbols returns 8. It fails by
    finding nothing, not by erroring.
    """
    assert search_term("LEGO® Star Wars™: The Skywalker Saga") == "LEGO Star Wars: The Skywalker Saga"


def test_search_term_keeps_punctuation_igdb_tolerates():
    assert search_term("Clair Obscur: Expedition 33") == "Clair Obscur: Expedition 33"


def test_search_term_removes_quotes_that_would_break_the_query():
    assert '"' not in search_term('Some "Quoted" Game')
