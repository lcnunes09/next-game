"""
Matching a game to IGDB by name.

A wrong match is silent: the game acquires another game's genres, the
recommender learns from them, and nothing errors. So the cases that matter most
here are the ones that must be *refused*.
"""
from services import igdb_match
from services.igdb_match import EXACT, MIN_CONFIDENCE, best_match, normalise, search_term, similarity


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


def test_psns_trophy_list_suffix_is_dropped():
    """
    Confirmed on a real account: PSN lists a game's own trophy list as a
    separate catalog entry named "<Game> Trophy Set" — not a real second
    product, and without this the internal title_stats<->trophy_titles join
    in psn.fetch_library() never connects the two, leaving one entry with
    playtime and no trophies and a second with trophies and no playtime.
    """
    assert normalise("Risk of Rain 2 Trophy Set") == normalise("Risk of Rain 2")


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


def test_a_remaster_prefers_its_own_dedicated_igdb_entry_over_the_base_game():
    """
    IGDB sometimes catalogs a remaster as its own distinct entry rather than
    folding it into the base game's — confirmed live: "Mystic Pillars:
    Remastered" (igdb id 291150) is separate from base "Mystic Pillars" (id
    127589), linked only via parent_game. Stripping "remastered" as noise
    (as the other edition words below still are) made both the query and
    the exact-named remaster candidate collapse to the identical normalised
    string as the base game's own name, so similarity() short-circuited to
    an EXACT tie and best_match() picked whichever candidate IGDB happened
    to list first — the base game, silently the wrong one.
    """
    candidates = [_candidate("Mystic Pillars"), _candidate("Mystic Pillars: Remastered")]
    match, score, method = best_match("Mystic Pillars - Remastered", candidates)
    assert match is not None
    assert match["name"] == "Mystic Pillars: Remastered"
    assert score == EXACT


def test_a_remaster_with_no_dedicated_igdb_entry_still_matches_the_base_game():
    """The common case — IGDB folds a remaster into one entry with the base
    game — must still work via the whole-word-prefix bonus, without needing
    "remastered" stripped as noise."""
    match, score, method = best_match(
        "Assassin's Creed III Remastered", [_candidate("Assassin's Creed III")]
    )
    assert match is not None
    assert score >= MIN_CONFIDENCE


def test_an_arabic_and_roman_numeral_entry_are_the_same_game():
    """A platform catalog spells the series number differently than IGDB's
    canonical title — "Assassin's Creed 2" locally, "Assassin's Creed II" on
    IGDB — and that must not be treated as a different entry in the series."""
    assert similarity("Assassin's Creed 2", "Assassin's Creed II") >= MIN_CONFIDENCE
    assert similarity("Final Fantasy 7", "Final Fantasy VII") >= MIN_CONFIDENCE
    match, score, method = best_match("Assassin's Creed 2", [_candidate("Assassin's Creed II")])
    assert match is not None
    assert score >= MIN_CONFIDENCE


def test_numeral_equivalence_does_not_defeat_the_series_disambiguation():
    """The roman/arabic equivalence must compare *values*, not just accept
    any numeral pairing — a real difference in series number still
    disqualifies the match even when one side spells it in roman numerals."""
    assert similarity("Final Fantasy 7", "Final Fantasy XV") < MIN_CONFIDENCE
    assert similarity("Assassin's Creed 2", "Assassin's Creed III") < MIN_CONFIDENCE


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


# ── Trailing platform-name noise ────────────────────────────────────────────
# Verified live: IGDB returns 0 candidates for "It Takes Two PS4 & PS5" while
# "It Takes Two" alone finds it — the same failure mode as trademark symbols,
# just a different source (a PSN cross-buy suffix, not a symbol).

def test_a_psn_cross_buy_suffix_is_stripped_from_the_search_term():
    assert search_term("It Takes Two  PS4™ & PS5™") == "It Takes Two"


def test_a_bracketed_platform_suffix_is_stripped_too():
    assert search_term("God of War Ragnarök (PS5)") == "God of War Ragnarök"


def test_a_leading_platform_word_that_is_part_of_the_real_title_survives():
    """The regression this guards against: a naive strip-anywhere rule would
    eat "PC" from a title that legitimately starts with it."""
    assert search_term("PC Building Simulator") == "PC Building Simulator"
    assert normalise("PC Building Simulator") == "pc building simulator"


def test_the_suffix_strip_also_applies_to_normalise():
    assert normalise("It Takes Two  PS4™ & PS5™") == normalise("It Takes Two")


def test_stripping_the_suffix_turns_a_fuzzy_match_into_an_exact_one():
    """0.9 before this fix — comfortably over MIN_CONFIDENCE, but a guessed
    match rather than a confident one."""
    assert similarity("It Takes Two  PS4™ & PS5™", "It Takes Two") == EXACT


def test_a_platform_name_that_is_the_whole_title_does_not_normalise_to_nothing():
    """Defensive: no real game is literally titled "PS5", but the fallback
    that keeps normalise() from ever returning an empty string is tested
    elsewhere for articles — this is the platform-suffix path's version."""
    assert search_term("PS5") == "PS5"


# ── Edition/bundle noise in the search term ─────────────────────────────────
# Verified live against 145 real Xbox/PC library titles stuck with no IGDB
# match: "Avowed Standard Edition" returns 0 candidates while "Avowed" finds
# 2, and the same for every "(Game Preview)"/"(Windows)" Xbox Game Pass
# listing in the same shape. normalise() already stripped this noise for
# scoring; search_term() never did, so IGDB's own search never got a chance
# to find the real game at all. Re-running the recheck task with this fix
# took the stuck count from 145 to 46.

def test_edition_noise_is_stripped_from_the_search_term_too():
    assert search_term("Avowed Standard Edition") == "Avowed"
    assert search_term("Forza Motorsport Standard Edition") == "Forza Motorsport"


def test_a_bracketed_aside_is_stripped_from_the_search_term():
    assert search_term("Descenders Next (Game Preview)") == "Descenders Next"
    assert search_term("Dead Island 2 (Windows)") == "Dead Island 2"


def test_xbox_bundle_noise_is_stripped_from_the_search_term():
    assert search_term("Call of Duty®: Black Ops 6 - Cross-Gen Bundle") == "Call of Duty: Black Ops 6 -"
    assert search_term("It Takes Two - Digital Version") == "It Takes Two -"


def test_bare_windows_is_stripped_as_platform_noise():
    assert search_term("Dead by Daylight Windows") == "Dead by Daylight"
    assert search_term("Cooking Simulator Windows") == "Cooking Simulator"


def test_standalone_suffix_is_stripped_as_store_listing_noise():
    """
    Confirmed live: "Assassin's Creed Freedom Cry - Standalone" (the DLC sold
    on its own) returned zero IGDB search candidates with the word present,
    one without it — same zero-results failure mode as the other noise
    phrases above, not a fuzzy-matching problem.
    """
    assert search_term("Assassin's Creed Freedom Cry - Standalone") == "Assassin's Creed Freedom Cry -"
    assert normalise("Assassin's Creed Freedom Cry - Standalone") == normalise("Assassin's Creed: Freedom Cry")


def test_a_title_stripped_down_to_nothing_falls_back_to_the_original():
    """Defensive, mirroring the platform-suffix fallback above: a query that
    strips to empty is worse than the un-stripped original, never better."""
    assert search_term("(Windows)") == "(Windows)"


# ── Cover image extraction ──────────────────────────────────────────────────
# Shared between catalog ingestion and library enrichment. The enrichment path
# (Xbox/PlayStation titles matched by name) never extracted this before — a
# confidently-matched non-Steam game could sit with no cover at all even
# though IGDB had one, because nothing ever asked for it.

class TestCoverImageUrl:
    def test_a_dict_shaped_cover_upgrades_thumb_to_cover_big(self):
        from services.igdb_match import cover_image_url

        cover = {"url": "//images.igdb.com/igdb/image/upload/t_thumb/abc123.jpg"}
        assert cover_image_url(cover) == "https://images.igdb.com/igdb/image/upload/t_cover_big/abc123.jpg"

    def test_a_protocol_relative_url_gets_https_added(self):
        from services.igdb_match import cover_image_url

        cover = {"url": "//images.igdb.com/igdb/image/upload/t_cover_big/xyz.jpg"}
        assert cover_image_url(cover).startswith("https://")

    def test_an_id_only_cover_resolves_through_the_map(self):
        from services.igdb_match import cover_image_url

        assert cover_image_url(42, cover_map={42: "abc123"}) == \
            "https://images.igdb.com/igdb/image/upload/t_cover_big/abc123.jpg"

    def test_an_id_only_cover_with_no_map_entry_is_none(self):
        from services.igdb_match import cover_image_url

        assert cover_image_url(42, cover_map={}) is None

    def test_no_cover_is_none_not_an_error(self):
        from services.igdb_match import cover_image_url

        assert cover_image_url(None) is None
        assert cover_image_url({}) is None


class TestSelectArtworkCandidates:
    def test_picks_the_highest_resolution_landscape_entry_first(self):
        """Replaces the old "first entry wins" rule — confirmed live as a
        real bug: a low-resolution first-landscape pick renders blurry once
        stretched to fill a card. Resolution is a real quality proxy;
        position in the array is not."""
        from services.igdb_match import select_artwork_candidates

        artworks = [
            {"url": "//images.igdb.com/igdb/image/upload/t_thumb/small.jpg", "width": 1280, "height": 720},
            {"url": "//images.igdb.com/igdb/image/upload/t_thumb/big.jpg", "width": 1920, "height": 1080},
        ]
        result = select_artwork_candidates(artworks)
        assert result[0]["url"] == "https://images.igdb.com/igdb/image/upload/t_1080p/big.jpg"
        assert result[0]["width"] == 1920 and result[0]["height"] == 1080

    def test_a_protocol_relative_url_gets_https_added(self):
        from services.igdb_match import select_artwork_candidates

        artworks = [{"url": "//images.igdb.com/igdb/image/upload/t_1080p/xyz.jpg", "width": 1920, "height": 1080}]
        assert select_artwork_candidates(artworks)[0]["url"].startswith("https://")

    def test_no_artworks_is_empty_list_not_an_error(self):
        from services.igdb_match import select_artwork_candidates

        assert select_artwork_candidates(None) == []
        assert select_artwork_candidates([]) == []
        assert select_artwork_candidates([{}]) == []

    def test_excludes_a_portrait_entry_even_when_listed_first(self):
        """Confirmed live: "Assassin's Creed Odyssey"'s own first artwork
        entry is an 835x1080 portrait key-art poster, which a fixed-
        landscape thumbnail slot then crops into an unrecognizable close-up
        — IGDB's own featured-first ordering is a curation choice, not a
        shape guarantee."""
        from services.igdb_match import select_artwork_candidates

        artworks = [
            {"url": "//images.igdb.com/igdb/image/upload/t_thumb/portrait.jpg", "width": 835, "height": 1080},
            {"url": "//images.igdb.com/igdb/image/upload/t_thumb/landscape.jpg", "width": 1920, "height": 1080},
        ]
        result = select_artwork_candidates(artworks)
        assert len(result) == 1
        assert result[0]["url"] == "https://images.igdb.com/igdb/image/upload/t_1080p/landscape.jpg"

    def test_empty_when_no_entry_is_landscape(self):
        from services.igdb_match import select_artwork_candidates

        artworks = [
            {"url": "//images.igdb.com/igdb/image/upload/t_thumb/portrait1.jpg", "width": 800, "height": 1080},
            {"url": "//images.igdb.com/igdb/image/upload/t_thumb/portrait2.jpg", "width": 900, "height": 1200},
        ]
        assert select_artwork_candidates(artworks) == []

    def test_empty_when_no_dimensions_were_requested(self):
        """A caller that didn't query width/height gets an empty pool, not
        a blind guess — a candidate this function can't confirm is
        landscape and above the resolution floor is not a safe pick."""
        from services.igdb_match import select_artwork_candidates

        artworks = [
            {"url": "//images.igdb.com/igdb/image/upload/t_thumb/art1.jpg"},
            {"url": "//images.igdb.com/igdb/image/upload/t_thumb/art2.jpg"},
        ]
        assert select_artwork_candidates(artworks) == []

    def test_does_not_reject_a_landscape_entry_with_a_low_reported_metadata_width(self):
        """Regression test for a real, confirmed-live bug: an earlier
        version of this function rejected any candidate below a fixed
        metadata-width floor, on the theory that a low-resolution pick
        renders blurry once stretched to fill a card. That floor checked
        IGDB's *reported* artworks.width, which does not reliably match
        what the t_1080p CDN transform actually serves — "Code Vein II:
        Mask of Idris" reports 1120x740 but serves a genuinely sharp
        1635x1080 (confirmed live via a direct fetch-and-pixel-check), and
        the floor discarded it entirely, leaving the game with no artwork
        at all. Only the landscape check (width > height, which IS
        reliably preserved between metadata and served size) still gates."""
        from services.igdb_match import select_artwork_candidates

        artworks = [{"url": "//images.igdb.com/igdb/image/upload/t_thumb/lowmeta.jpg", "width": 1120, "height": 740}]
        result = select_artwork_candidates(artworks)
        assert len(result) == 1
        assert result[0]["url"] == "https://images.igdb.com/igdb/image/upload/t_1080p/lowmeta.jpg"

    def test_sorts_multiple_qualifying_candidates_by_resolution_descending(self):
        from services.igdb_match import select_artwork_candidates

        artworks = [
            {"url": "//images.igdb.com/igdb/image/upload/t_thumb/mid.jpg", "width": 1600, "height": 900},
            {"url": "//images.igdb.com/igdb/image/upload/t_thumb/highest.jpg", "width": 1920, "height": 1080},
            {"url": "//images.igdb.com/igdb/image/upload/t_thumb/lowest.jpg", "width": 1280, "height": 720},
        ]
        result = select_artwork_candidates(artworks)
        assert [c["url"] for c in result] == [
            "https://images.igdb.com/igdb/image/upload/t_1080p/highest.jpg",
            "https://images.igdb.com/igdb/image/upload/t_1080p/mid.jpg",
            "https://images.igdb.com/igdb/image/upload/t_1080p/lowest.jpg",
        ]

    def test_caps_the_pool_at_three_candidates(self):
        from services.igdb_match import select_artwork_candidates, ARTWORK_CANDIDATE_POOL_SIZE

        artworks = [
            {"url": f"//images.igdb.com/igdb/image/upload/t_thumb/art{i}.jpg", "width": 1920 - i, "height": 1080}
            for i in range(6)
        ]
        assert len(select_artwork_candidates(artworks)) == ARTWORK_CANDIDATE_POOL_SIZE


class TestArtworkFields:
    def test_empty_pool_returns_all_nones(self):
        from services.igdb_match import artwork_fields

        result = artwork_fields(None)
        assert result == {
            "igdb_artwork_url": None,
            "igdb_artwork_width": None,
            "igdb_artwork_height": None,
            "igdb_artwork_candidates": None,
        }

    def test_single_candidate_has_no_runner_ups(self):
        from services.igdb_match import artwork_fields

        artworks = [{"url": "//images.igdb.com/igdb/image/upload/t_thumb/only.jpg", "width": 1920, "height": 1080}]
        result = artwork_fields(artworks)
        assert result["igdb_artwork_url"] == "https://images.igdb.com/igdb/image/upload/t_1080p/only.jpg"
        assert result["igdb_artwork_width"] == 1920
        assert result["igdb_artwork_height"] == 1080
        assert result["igdb_artwork_candidates"] is None

    def test_runner_ups_land_in_candidates_in_ranked_order(self):
        from services.igdb_match import artwork_fields

        artworks = [
            {"url": "//images.igdb.com/igdb/image/upload/t_thumb/second.jpg", "width": 1600, "height": 900},
            {"url": "//images.igdb.com/igdb/image/upload/t_thumb/first.jpg", "width": 1920, "height": 1080},
        ]
        result = artwork_fields(artworks)
        assert result["igdb_artwork_url"] == "https://images.igdb.com/igdb/image/upload/t_1080p/first.jpg"
        assert result["igdb_artwork_candidates"] == [
            {"url": "https://images.igdb.com/igdb/image/upload/t_1080p/second.jpg", "width": 1600, "height": 900},
        ]
