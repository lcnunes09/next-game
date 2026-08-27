"""
Integration tests for /internal/hltb/* endpoints.

Tests cover:
- POST /internal/hltb/enrich/{steam_appid} — enriches a single game, 404 on unknown
- POST /internal/hltb/enrich-all          — bulk enrich unenriched games
- fetch_hltb_times / enrich_game_hltb     — unit-level behaviour
"""
import pytest
from unittest.mock import patch, AsyncMock
from httpx import AsyncClient

from tests.conftest import UNKNOWN_STEAM_APPID, make_game


@pytest.mark.asyncio
class TestEnrichHltbEndpoint:
    async def test_returns_404_for_unknown_game(self, client: AsyncClient):
        response = await client.post(f"/internal/hltb/enrich/{UNKNOWN_STEAM_APPID}")
        assert response.status_code == 404
        assert response.json()["detail"] == "Game not found"

    async def test_enriches_game_with_hltb_data(self, client: AsyncClient, db):
        make_game(db, steam_appid=400, name="Hollow Knight")

        with patch(
            "api.hltb.fetch_hltb_times",
            new=AsyncMock(return_value={"hltb_main": 25.0, "hltb_extra": 40.0, "hltb_completionist": 55.0}),
        ):
            response = await client.post("/internal/hltb/enrich/400")

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["steam_appid"] == 400
        assert data["hltb_main"] == 25.0
        assert data["hltb_extra"] == 40.0

    async def test_handles_game_with_no_hltb_match(self, client: AsyncClient, db):
        make_game(db, steam_appid=401, name="Obscure Game")

        with patch("api.hltb.fetch_hltb_times", new=AsyncMock(return_value=None)):
            response = await client.post("/internal/hltb/enrich/401")

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is False
        assert data["hltb_main"] is None


@pytest.mark.asyncio
class TestEnrichAllHltb:
    async def test_enriches_unenriched_games(self, client: AsyncClient, db):
        make_game(db, steam_appid=500, name="Game A")
        make_game(db, steam_appid=501, name="Game B")

        with patch(
            "api.hltb.fetch_hltb_times",
            new=AsyncMock(return_value={"hltb_main": 10.0}),
        ):
            response = await client.post("/internal/hltb/enrich-all")

        assert response.status_code == 200
        data = response.json()
        assert "enriched" in data
        assert data["enriched"] >= 2

    async def test_returns_zero_when_all_games_already_enriched(self, client: AsyncClient):
        response = await client.post("/internal/hltb/enrich-all")
        assert response.status_code == 200
        assert response.json()["enriched"] == 0


@pytest.mark.asyncio
class TestFetchHltbTimes:
    async def test_returns_empty_on_no_results(self):
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(return_value=[])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            result = await fetch_hltb_times("Nonexistent Game XYZ")

        assert result is None

    async def test_returns_empty_when_similarity_too_low_and_not_a_prefix_match(self):
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        low_sim = MagicMock()
        low_sim.similarity = 0.5
        low_sim.game_name = "A Completely Different Game"
        low_sim.main_story = 10.0
        low_sim.main_extra = None
        low_sim.completionist = None

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(return_value=[low_sim])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            result = await fetch_hltb_times("Obscure Game")

        assert result is None

    async def test_accepts_a_prefix_match_below_the_similarity_bar(self):
        """
        Regression test for a real user report: "Wagotabi" only scores
        ~0.44 similarity against HLTB's actual listing, "Wagotabi: A
        Japanese Journey" — SequenceMatcher's char-overlap ratio penalizes
        the subtitle HLTB lists that the game's own storefront name omits,
        even though it's obviously the same game to a human.
        """
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        prefix_match = MagicMock()
        prefix_match.similarity = 0.44
        prefix_match.game_name = "Wagotabi: A Japanese Journey"
        prefix_match.main_story = 8.0
        prefix_match.main_extra = 12.0
        prefix_match.completionist = 20.0
        prefix_match.coop_time = 0.0
        prefix_match.mp_time = 0.0

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(return_value=[prefix_match])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            result = await fetch_hltb_times("Wagotabi")

        assert result == {"hltb_main": 8.0, "hltb_extra": 12.0, "hltb_completionist": 20.0, "hltb_coop": None}

    async def test_accepts_a_prefix_match_across_a_diacritic_HLTB_uses_but_steam_does_not(self):
        """
        Regression test for a real user report: HLTB lists the game as
        "ŌKAMI" (macron over the O); Steam's own name, "Okami HD", scores
        only 0.435 similarity against it — low enough that only the
        boundary-prefix fallback can save the match, and a plain .lower()
        alone doesn't get there, since "okami hd" does not start with
        "ōkami" while the two O's are different codepoints.
        """
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        diacritic_match = MagicMock()
        diacritic_match.similarity = 0.435
        diacritic_match.game_name = "ŌKAMI"
        diacritic_match.main_story = 33.04
        diacritic_match.main_extra = 40.5
        diacritic_match.completionist = 53.0
        diacritic_match.coop_time = 0.0
        diacritic_match.mp_time = 0.0

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(return_value=[diacritic_match])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            result = await fetch_hltb_times("Okami HD")

        assert result == {"hltb_main": 33.04, "hltb_extra": 40.5, "hltb_completionist": 53.0, "hltb_coop": None}

    async def test_does_not_accept_a_same_prefix_different_word_as_a_match(self):
        """
        "Doom" must not match "Doomsday" — the next character continues the
        same word rather than starting a subtitle, so this is a different
        game, not a subtitle variation of the query.
        """
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        false_prefix = MagicMock()
        false_prefix.similarity = 0.5
        false_prefix.game_name = "Doomsday"
        # Explicit, not left as an unconfigured MagicMock attribute: an
        # unconfigured mock's `> 0` comparison raises TypeError, which would
        # make this test fail with an unrelated error instead of cleanly
        # asserting whether the boundary check itself let "Doom"/"Doomsday"
        # through.
        false_prefix.main_story = 10.0
        false_prefix.main_extra = None
        false_prefix.completionist = None

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(return_value=[false_prefix])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            result = await fetch_hltb_times("Doom")

        assert result is None

    async def test_does_not_accept_a_prefix_match_below_hltbs_own_similarity_floor(self):
        """Even a clean prefix boundary must still clear HLTB's own 0.4
        internal floor — a very short, coincidental prefix overlap (e.g. a
        one-word title happening to start another unrelated title) with
        near-zero similarity should not be accepted just because it's a
        boundary prefix."""
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        weak_prefix = MagicMock()
        weak_prefix.similarity = 0.1
        weak_prefix.game_name = "Ever: A Sprawling 200-Hour Epic Unrelated to the Query"
        # Explicit for the same reason as the "Doom"/"Doomsday" test above.
        weak_prefix.main_story = 200.0
        weak_prefix.main_extra = None
        weak_prefix.completionist = None

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(return_value=[weak_prefix])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            result = await fetch_hltb_times("Ever")

        assert result is None

    async def test_does_not_accept_a_too_short_prefix_even_with_a_clean_boundary(self):
        """A short, generic query like "Up" is a clean boundary-prefix of
        many unrelated titles ("Up: A Journey", say) purely by coincidence
        — the length floor exists so a two-or-three-letter overlap alone
        never counts as a real match."""
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        short_prefix = MagicMock()
        short_prefix.similarity = 0.45
        short_prefix.game_name = "Up: A Journey"
        short_prefix.main_story = 5.0
        short_prefix.main_extra = None
        short_prefix.completionist = None

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(return_value=[short_prefix])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            result = await fetch_hltb_times("Up")

        assert result is None

    async def test_returns_times_for_good_match(self):
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        good_match = MagicMock()
        good_match.similarity = 0.95
        good_match.main_story = 20.0
        good_match.main_extra = 35.0
        good_match.completionist = 50.0
        good_match.coop_time = 0.0
        good_match.mp_time = 0.0

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(return_value=[good_match])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            result = await fetch_hltb_times("Elden Ring")

        assert result["hltb_main"] == 20.0
        assert result["hltb_extra"] == 35.0
        assert result["hltb_completionist"] == 50.0

    async def test_a_confident_match_with_zero_hours_everywhere_still_returns_the_match(self):
        """
        Regression test for a real user report: "MUDANG: Two Hearts" matches
        HLTB's own listing at 0.72 similarity (a confident match), but every
        duration field is 0 — nobody has submitted a completion time for it
        yet. This is a distinct outcome from "no match at all" (None,
        asserted elsewhere in this file): the game IS listed, it just has no
        hours yet. Collapsing both into the same return value told the user
        Recheck found nothing, when HLTB actually has the game — telling
        them apart is enrich_game_hltb's job (see its own tests), which
        needs the dict here, not None, to know a match happened.
        """
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        zero_hours_match = MagicMock()
        zero_hours_match.similarity = 0.72
        zero_hours_match.main_story = 0.0
        zero_hours_match.main_extra = 0.0
        zero_hours_match.completionist = 0.0
        zero_hours_match.coop_time = 0.0
        zero_hours_match.mp_time = 0.0

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(return_value=[zero_hours_match])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            result = await fetch_hltb_times("MUDANG: Two Hearts")

        assert result == {"hltb_main": None, "hltb_extra": None, "hltb_completionist": None, "hltb_coop": None}

    async def test_a_confident_match_with_only_one_duration_field_still_counts_as_a_match(self):
        """The fix above must not overcorrect: one real submitted duration
        is still a real match, even if the other two fields are empty."""
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        partial_match = MagicMock()
        partial_match.similarity = 0.9
        partial_match.main_story = None
        partial_match.main_extra = None
        partial_match.completionist = 12.0
        partial_match.coop_time = 0.0
        partial_match.mp_time = 0.0

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(return_value=[partial_match])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            result = await fetch_hltb_times("Some Niche Game")

        assert result == {"hltb_main": None, "hltb_extra": None, "hltb_completionist": 12.0, "hltb_coop": None}

    async def test_a_multiplayer_game_with_no_single_player_time_still_returns_its_coop_time(self):
        """
        Regression test for a real user report: "Project: Gorgon" (an MMO)
        matches HLTB confidently, but main_story/main_extra/completionist
        are all 0 — those are single-player categories, and this game has
        none. The real number sits under coop_time (56.13h, shown on HLTB's
        own page as "Co-Op"), which nothing here read before this field
        existed, so the game reported no data despite having real,
        community-submitted hours.
        """
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        multi_match = MagicMock()
        multi_match.similarity = 1.0
        multi_match.main_story = 0.0
        multi_match.main_extra = 0.0
        multi_match.completionist = 0.0
        multi_match.coop_time = 56.13
        multi_match.mp_time = 0.0

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(return_value=[multi_match])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            result = await fetch_hltb_times("Project: Gorgon")

        assert result == {
            "hltb_main": None, "hltb_extra": None, "hltb_completionist": None, "hltb_coop": 56.13,
        }

    async def test_falls_back_to_mp_time_when_coop_time_is_empty(self):
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        vs_match = MagicMock()
        vs_match.similarity = 1.0
        vs_match.main_story = 0.0
        vs_match.main_extra = 0.0
        vs_match.completionist = 0.0
        vs_match.coop_time = 0.0
        vs_match.mp_time = 12.5

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(return_value=[vs_match])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            result = await fetch_hltb_times("Some Versus Game")

        assert result["hltb_coop"] == 12.5

    async def test_normalizes_unicode_dashes_before_searching(self):
        """
        Regression test for a real user report: HLTB's search returns *zero*
        results for a name containing an en dash ("... Elusive Age –
        Definitive Edition"), while the same string with a plain hyphen
        finds a confident match — confirmed live against howlongtobeatpy.
        """
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(return_value=[])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            await fetch_hltb_times("Slay the Princess – The Pristine Cut")

        # The dash-normalized name is the *first* attempt — this name also
        # triggers the trailing-subtitle fallback (see its own tests below)
        # since the mock reports no results either way, so a second call
        # follows; only the first call's normalization is this test's concern.
        assert mock_instance.async_search.await_args_list[0].args == ("Slay the Princess - The Pristine Cut",)

    async def test_normalizes_curly_quotes_before_searching(self):
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(return_value=[])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            await fetch_hltb_times("Assassin’s Creed Chronicles")

        mock_instance.async_search.assert_awaited_once_with("Assassin's Creed Chronicles")

    async def test_strips_a_trademark_symbol_that_returns_nothing(self):
        """
        Regression test for a real user report: "Dragon Age™ Inquisition"
        found 0 results verbatim (confirmed live), the same all-or-nothing
        failure trademark symbols cause for IGDB — HLTB now reuses IGDB's
        search_term() rather than needing this discovered and fixed one
        symbol/game at a time.
        """
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(return_value=[])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            await fetch_hltb_times("Dragon Age™ Inquisition")

        mock_instance.async_search.assert_awaited_once_with("Dragon Age Inquisition")

    async def test_trims_a_dangling_separator_that_edition_noise_leaves_behind(self):
        """
        search_term() strips "Gold Edition" but deliberately leaves the
        dash in front of it ("... Black Flag -") — IGDB's search tolerates
        that fine. HLTB's does not: confirmed live, that trailing dash won
        a wrong match (a DLC listing that also carries a "- <something>"
        suffix) over the correct base game, while trimming it off matched
        the base game correctly. A wrong match is worse than no match, so
        this trim is load-bearing, not cosmetic.
        """
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(return_value=[])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            await fetch_hltb_times("Assassin's Creed IV Black Flag - Gold Edition")

        mock_instance.async_search.assert_awaited_once_with("Assassin's Creed IV Black Flag")

    async def test_retries_an_all_caps_name_in_title_case_when_the_first_search_finds_nothing(self):
        """
        Regression test for a real user report: "SCUM" (Steam's all-caps
        name) finds 0 results verbatim, while "Scum" finds a 1.0-similarity
        match — confirmed live, same for "CARRION" and "CHRONO TRIGGER".
        """
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        good_match = MagicMock()
        good_match.similarity = 1.0
        good_match.main_story = 20.0
        good_match.main_extra = 30.0
        good_match.completionist = 45.0
        good_match.coop_time = 0.0
        good_match.mp_time = 0.0

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(side_effect=[[], [good_match]])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            result = await fetch_hltb_times("SCUM")

        assert mock_instance.async_search.await_args_list[0].args == ("SCUM",)
        assert mock_instance.async_search.await_args_list[1].args == ("Scum",)
        assert result == {"hltb_main": 20.0, "hltb_extra": 30.0, "hltb_completionist": 45.0, "hltb_coop": None}

    async def test_does_not_retry_an_all_caps_name_that_already_matched(self):
        """The fallback must not overcorrect: a genuine acronym title
        ("XCOM 2") is also all-caps but already matches verbatim — retrying
        it title-cased would only spend a second HLTB request for nothing
        (confirmed live: "Xcom 2" scores a *weaker* 0.5 than "XCOM 2"'s 1.0)."""
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        good_match = MagicMock()
        good_match.similarity = 1.0
        good_match.main_story = 33.0
        good_match.main_extra = 48.0
        good_match.completionist = 89.0
        good_match.coop_time = 0.0
        good_match.mp_time = 0.0

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(return_value=[good_match])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            await fetch_hltb_times("XCOM 2")

        mock_instance.async_search.assert_awaited_once_with("XCOM 2")

    async def test_does_not_retry_a_mixed_case_name_that_found_nothing(self):
        """The fallback only fires for an all-caps query — a normally-cased
        name that genuinely has no match must not spend a second HLTB
        request retrying a title-case transform of itself."""
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(return_value=[])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            result = await fetch_hltb_times("Some Obscure Game")

        mock_instance.async_search.assert_awaited_once_with("Some Obscure Game")
        assert result is None

    async def test_retries_without_a_trailing_subtitle_when_the_full_name_finds_nothing(self):
        """
        Regression test for a real user report: "Slay the Princess - The
        Pristine Cut" finds 0 results verbatim, while "Slay the Princess"
        alone finds the real listing at 1.0 similarity — HLTB tracks this
        re-release under the base game's own entry, not a separate one.
        """
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        good_match = MagicMock()
        good_match.similarity = 1.0
        good_match.main_story = 3.27
        good_match.main_extra = 5.59
        good_match.completionist = 18.02
        good_match.coop_time = 0.0
        good_match.mp_time = 0.0

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(side_effect=[[], [good_match]])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            result = await fetch_hltb_times("Slay the Princess - The Pristine Cut")

        assert mock_instance.async_search.await_args_list[0].args == ("Slay the Princess - The Pristine Cut",)
        assert mock_instance.async_search.await_args_list[1].args == ("Slay the Princess",)
        assert result == {"hltb_main": 3.27, "hltb_extra": 5.59, "hltb_completionist": 18.02, "hltb_coop": None}

    async def test_the_trailing_subtitle_fallback_only_drops_the_right_most_segment(self):
        """A name can have a real subtitle *and* an edition tag — dropping
        at the first separator would discard part of the actual title, not
        just the noise at the end."""
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        good_match = MagicMock()
        good_match.similarity = 1.0
        good_match.main_story = 10.0
        good_match.main_extra = None
        good_match.completionist = None
        good_match.coop_time = 0.0
        good_match.mp_time = 0.0

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(side_effect=[[], [good_match]])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            await fetch_hltb_times("Foo: Real Subtitle - Some Bonus Pack")

        assert mock_instance.async_search.await_args_list[1].args == ("Foo: Real Subtitle",)

    async def test_does_not_retry_a_name_with_no_separator_to_strip(self):
        """The fallback only fires when there's actually a colon/dash to
        drop — a plain no-match name must not spend a second HLTB request
        retrying itself unchanged."""
        from unittest.mock import MagicMock
        from api.hltb import fetch_hltb_times

        mock_instance = MagicMock()
        mock_instance.async_search = AsyncMock(return_value=[])
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            result = await fetch_hltb_times("Nonexistent Game XYZ")

        mock_instance.async_search.assert_awaited_once_with("Nonexistent Game XYZ")
        assert result is None

    async def test_a_search_failure_propagates_instead_of_being_swallowed(self):
        """
        Regression test for a real production case: "007 First Light" was
        stamped hltb_enriched_at with no data from one failed search, then
        found real hours on the very next attempt with nothing else
        changed — a network hiccup or scraper break must not be recorded
        the same way as "HLTB genuinely has nothing for this game", or
        nothing ever retries it.
        """
        from api.hltb import fetch_hltb_times

        with patch("howlongtobeatpy.HowLongToBeat", side_effect=RuntimeError("connection reset")):
            with pytest.raises(RuntimeError):
                await fetch_hltb_times("007 First Light")


@pytest.mark.asyncio
class TestEnrichGameHltb:
    async def test_a_search_failure_leaves_the_game_unstamped_for_a_future_retry(self, db):
        from api.hltb import enrich_game_hltb

        game = make_game(db, steam_appid=402, name="007 First Light", hltb_enriched_at=None)

        with patch("api.hltb.fetch_hltb_times", new=AsyncMock(side_effect=RuntimeError("scraper broke"))):
            with pytest.raises(RuntimeError):
                await enrich_game_hltb(game, db)

        assert game.hltb_enriched_at is None

    async def test_a_real_match_is_not_marked_listed_no_data(self, db):
        game = make_game(db, steam_appid=403, name="Hollow Knight", hltb_enriched_at=None)

        with patch(
            "api.hltb.fetch_hltb_times",
            new=AsyncMock(return_value={"hltb_main": 25.0, "hltb_extra": 40.0, "hltb_completionist": 55.0}),
        ):
            from api.hltb import enrich_game_hltb
            matched = await enrich_game_hltb(game, db)

        assert matched is True
        assert game.hltb_listed_no_data is False

    async def test_a_coop_only_match_is_saved_and_not_marked_listed_no_data(self, db):
        """
        Regression test for a real user report: "Project: Gorgon" (an MMO)
        has real hours only under hltb_coop — enrich_game_hltb must save
        that and report a real match, not "listed, no data" (which would
        be wrong: there IS data, just not in the single-player fields).
        """
        game = make_game(db, steam_appid=406, name="Project: Gorgon", hltb_enriched_at=None)

        with patch(
            "api.hltb.fetch_hltb_times",
            new=AsyncMock(return_value={
                "hltb_main": None, "hltb_extra": None, "hltb_completionist": None, "hltb_coop": 56.13,
            }),
        ):
            from api.hltb import enrich_game_hltb
            matched = await enrich_game_hltb(game, db)

        assert matched is True
        assert game.hltb_coop == 56.13
        assert game.hltb_listed_no_data is False

    async def test_a_confident_match_with_zero_hours_is_marked_listed_no_data(self, db):
        """
        Regression test for a real user report: "MUDANG: Two Hearts" is
        listed on HLTB (a confident title match) but has no submitted
        completion times — enrich_game_hltb must record that distinction
        (hltb_listed_no_data=True) rather than leave it indistinguishable
        from a game HLTB has no match for at all.
        """
        game = make_game(db, steam_appid=404, name="MUDANG: Two Hearts", hltb_enriched_at=None)

        with patch(
            "api.hltb.fetch_hltb_times",
            new=AsyncMock(return_value={"hltb_main": None, "hltb_extra": None, "hltb_completionist": None}),
        ):
            from api.hltb import enrich_game_hltb
            matched = await enrich_game_hltb(game, db)

        assert matched is False
        assert game.hltb_listed_no_data is True
        assert game.hltb_enriched_at is not None

    async def test_no_match_at_all_is_not_marked_listed_no_data(self, db):
        game = make_game(db, steam_appid=405, name="Some Unlisted Game", hltb_enriched_at=None)

        with patch("api.hltb.fetch_hltb_times", new=AsyncMock(return_value=None)):
            from api.hltb import enrich_game_hltb
            matched = await enrich_game_hltb(game, db)

        assert matched is False
        assert game.hltb_listed_no_data is False
        assert game.hltb_enriched_at is not None


@pytest.mark.asyncio
class TestParseHltbId:
    async def test_extracts_the_id_from_a_real_link(self):
        from api.hltb import parse_hltb_id

        assert parse_hltb_id("https://howlongtobeat.com/game/99305") == "99305"

    async def test_extracts_the_id_when_a_slug_follows(self):
        from api.hltb import parse_hltb_id

        assert parse_hltb_id("https://howlongtobeat.com/game/99305/Sword-and-Fairy-7") == "99305"

    async def test_returns_none_for_an_unrelated_url(self):
        from api.hltb import parse_hltb_id

        assert parse_hltb_id("https://store.steampowered.com/app/1332010") is None

    async def test_returns_none_for_empty_input(self):
        from api.hltb import parse_hltb_id

        assert parse_hltb_id("") is None
        assert parse_hltb_id(None) is None


@pytest.mark.asyncio
class TestApplyManualHltbMatch:
    async def test_applies_the_linked_entry_at_full_confidence(self, db):
        from unittest.mock import MagicMock
        from api.hltb import apply_manual_hltb_match

        game = make_game(db, name="Sword and Fairy 7", hltb_enriched_at=None)

        entry = MagicMock()
        entry.main_story = 21.36
        entry.main_extra = 28.34
        entry.completionist = 35.96
        entry.coop_time = 0.0
        entry.mp_time = 0.0

        mock_instance = MagicMock()
        mock_instance.async_search_from_id = AsyncMock(return_value=entry)
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            result = await apply_manual_hltb_match(game, db, "https://howlongtobeat.com/game/99305")

        assert result.hltb_main == 21.36
        assert result.hltb_extra == 28.34
        assert result.hltb_completionist == 35.96
        assert result.hltb_listed_no_data is False
        assert result.hltb_enriched_at is not None
        mock_instance.async_search_from_id.assert_awaited_once_with("99305")

    async def test_raises_for_an_unrecognized_url(self, db):
        from api.hltb import apply_manual_hltb_match, HltbUrlError

        game = make_game(db, hltb_enriched_at=None)

        with pytest.raises(HltbUrlError):
            await apply_manual_hltb_match(game, db, "https://store.steampowered.com/app/1332010")

    async def test_raises_when_the_id_resolves_to_nothing(self, db):
        from unittest.mock import MagicMock
        from api.hltb import apply_manual_hltb_match, HltbUrlError

        game = make_game(db, hltb_enriched_at=None)

        mock_instance = MagicMock()
        mock_instance.async_search_from_id = AsyncMock(return_value=None)
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            with pytest.raises(HltbUrlError):
                await apply_manual_hltb_match(game, db, "https://howlongtobeat.com/game/999999999")

    async def test_marks_listed_no_data_when_the_linked_entry_has_zero_hours(self, db):
        """The same rule fetch_hltb_times applies: a confident match with
        nothing submitted yet is a distinct outcome from no match at all."""
        from unittest.mock import MagicMock
        from api.hltb import apply_manual_hltb_match

        game = make_game(db, hltb_enriched_at=None)

        entry = MagicMock()
        entry.main_story = 0.0
        entry.main_extra = 0.0
        entry.completionist = 0.0
        entry.coop_time = 0.0
        entry.mp_time = 0.0

        mock_instance = MagicMock()
        mock_instance.async_search_from_id = AsyncMock(return_value=entry)
        mock_cls = MagicMock(return_value=mock_instance)

        with patch("howlongtobeatpy.HowLongToBeat", mock_cls):
            result = await apply_manual_hltb_match(game, db, "https://howlongtobeat.com/game/12345")

        assert result.hltb_main is None
        assert result.hltb_listed_no_data is True
