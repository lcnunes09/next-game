"""
The PlayStation reading rules.

Each of these encodes something the phase-00 spike confirmed against a real
account rather than assumed from documentation. Every network-touching
function is tested by patching `_make_client` — nothing here reaches PSNAWP's
internals or a real server, the same discipline as `test_xbox.py`.
"""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from services import psn, psn_rate_limit, sync_messages


def _title(name="Bloodborne", title_id="PPSA00001_00", hours=10, last_played=None, image_url=None, category=None):
    return SimpleNamespace(
        name=name,
        title_id=title_id,
        play_duration=timedelta(hours=hours),
        last_played_date_time=last_played or datetime(2026, 8, 1, tzinfo=timezone.utc),
        image_url=image_url,
        category=category,
    )


def _trophy_title(name="Bloodborne", np_id="NPWR00001_00", earned=None, defined=None, title_icon_url=None, title_platform=None):
    return SimpleNamespace(
        title_name=name,
        np_communication_id=np_id,
        earned_trophies=SimpleNamespace(**(earned or {"bronze": 0, "silver": 0, "gold": 0, "platinum": 0})),
        defined_trophies=SimpleNamespace(**(defined or {"bronze": 2, "silver": 7, "gold": 9, "platinum": 1})),
        title_icon_url=title_icon_url,
        title_platform=title_platform if title_platform is not None else frozenset(),
    )


def _trophy(trophy_id=1, name="First Steps", detail="Take your first step.",
            earned=True, earned_date_time=None, trophy_group_id="default"):
    return SimpleNamespace(
        trophy_id=trophy_id,
        trophy_name=name,
        trophy_detail=detail,
        earned=earned,
        earned_date_time=earned_date_time,
        trophy_group_id=trophy_group_id,
    )


class _FakeClient:
    def __init__(self, titles=None, trophy_titles=None, online_id="Sonctka-US", account_id="abc123", trophies=None):
        self._titles = titles or []
        self._trophy_titles = trophy_titles or []
        self.online_id = online_id
        self.account_id = account_id
        self._trophies = trophies if trophies is not None else []
        self.last_trophies_call = None

    def title_stats(self, limit=None):
        return self._titles[:limit] if limit else self._titles

    def trophy_titles(self, limit=None):
        return self._trophy_titles[:limit] if limit else self._trophy_titles

    def trophy_summary(self):
        return SimpleNamespace(trophy_level=100)

    def trophies(self, np_communication_id, platform, include_progress=False, trophy_group_id="default"):
        self.last_trophies_call = {
            "np_communication_id": np_communication_id, "platform": platform,
            "include_progress": include_progress, "trophy_group_id": trophy_group_id,
        }
        return iter(self._trophies)


class _FakePSNAWP:
    def __init__(self, client, authenticator=None):
        self._client = client
        self.authenticator = authenticator or SimpleNamespace(
            refresh_token_expiration_time=datetime(2026, 9, 1, tzinfo=timezone.utc).timestamp()
        )

    def me(self):
        return self._client


# ── Trophy point tallying ───────────────────────────────────────────────────
# PSN's own points system: Bronze 15, Silver 30, Gold 90, Platinum 300. Not
# returned as a number by the API — trophy_titles() gives tier counts, so
# these get computed here, the way Xbox sums Gamerscore from achievements.

class TestTrophyTally:
    def test_points_are_computed_from_tier_counts(self):
        title = psn.PSNTitle(title_id="1", name="Bloodborne")
        psn._apply_trophies(title, _trophy_title(
            earned={"bronze": 1, "silver": 1, "gold": 0, "platinum": 0},
        ))
        assert title.points_earned == 15 + 30  # bronze + silver

    def test_a_legitimate_zero_tier_count_reads_as_zero_not_missing(self):
        """The ordinary case for a freshly-started game — every tier at 0."""
        title = psn.PSNTitle(title_id="1", name="New Game")
        psn._apply_trophies(title, _trophy_title(
            earned={"bronze": 0, "silver": 0, "gold": 0, "platinum": 0},
            defined={"bronze": 5, "silver": 3, "gold": 1, "platinum": 1},
        ))
        assert title.trophies_unlocked == 0
        assert title.trophies_total == 10

    def test_works_against_a_plain_dict_shape_too(self):
        """Defensive: PSNAWP's real return type wasn't fully pinned down from
        docs alone, so both a dataclass-like object and a dict are handled."""
        title = psn.PSNTitle(title_id="1", name="Bloodborne")
        trophy_title = SimpleNamespace(
            title_name="Bloodborne",
            np_communication_id="NPWR1",
            earned_trophies={"bronze": 2, "silver": 0, "gold": 0, "platinum": 0},
            defined_trophies={"bronze": 2, "silver": 7, "gold": 9, "platinum": 1},
        )
        psn._apply_trophies(title, trophy_title)
        assert title.trophies_unlocked == 2
        assert title.points_earned == 30

    def test_completion_pct_matches_unlocked_over_total(self):
        title = psn.PSNTitle(title_id="1", name="X", trophies_unlocked=5, trophies_total=20)
        assert title.completion_pct == 25.0

    def test_completion_pct_is_none_without_any_defined_trophies(self):
        title = psn.PSNTitle(title_id="1", name="X")
        assert title.completion_pct is None


# ── Console mapping ──────────────────────────────────────────────────────────
# PSNAWP's title_platform field on trophy data — real per-title evidence of
# which console(s) a title's trophies were earned on, confirmed to exist on
# the real API. A cross-gen title with one shared trophy list can legitimately
# report both PS4 and PS5 activity.

class TestConsoleMapping:
    def test_a_single_console_maps_to_our_platform_constant(self):
        title = psn.PSNTitle(title_id="1", name="Returnal")
        psn._apply_trophies(title, _trophy_title(title_platform=frozenset({"PS5"})))
        assert title.consoles == frozenset({"ps5"})

    def test_a_cross_gen_title_reports_both_consoles(self):
        """The exact real-world case that makes this a frozenset, not a
        single value: a shared trophy list spanning PS4 and PS5 activity."""
        title = psn.PSNTitle(title_id="1", name="Elden Ring")
        psn._apply_trophies(title, _trophy_title(title_platform=frozenset({"PS4", "PS5"})))
        assert title.consoles == frozenset({"ps4", "ps5"})

    def test_works_against_a_real_enum_like_value_attribute(self):
        """PSNAWP's actual PlatformType is an enum with a .value attribute,
        not a plain string — confirmed against the real library."""
        title = psn.PSNTitle(title_id="1", name="Bloodborne")
        psn._apply_trophies(title, _trophy_title(title_platform=(SimpleNamespace(value="PS4"),)))
        assert title.consoles == frozenset({"ps4"})

    def test_an_unrecognized_platform_type_is_dropped_not_raised(self):
        """Forward-compatible: a future PSNAWP release adding a console this
        map doesn't know about yet must not break sync for that title."""
        title = psn.PSNTitle(title_id="1", name="Some Future Title")
        psn._apply_trophies(title, _trophy_title(title_platform=frozenset({"PS7"})))
        assert title.consoles == frozenset()

    def test_pspc_is_dropped_even_though_psnawp_reports_it(self):
        """PSNAWP's title_platform describes "platforms this title
        belongs to" (its own docstring) — trophy-list metadata, not
        confirmed account evidence. Ghost of Tsushima, Spider-Man 2, and
        God of War Ragnarök can all report PSPC purely because Sony
        unifies the PS5 and PC trophy lists, even on an account that
        never touched the PC release. Must never be treated as ownership
        evidence."""
        title = psn.PSNTitle(title_id="1", name="Ghost of Tsushima")
        psn._apply_trophies(title, _trophy_title(title_platform=frozenset({"PSPC"})))
        assert title.consoles == frozenset()

    def test_pspc_is_dropped_but_a_real_console_in_the_same_set_is_kept(self):
        title = psn.PSNTitle(title_id="1", name="God of War Ragnarök")
        psn._apply_trophies(title, _trophy_title(title_platform=frozenset({"PS5", "PSPC"})))
        assert title.consoles == frozenset({"ps5"})

    def test_no_title_platform_at_all_leaves_consoles_empty(self):
        title = psn.PSNTitle(title_id="1", name="X")
        psn._apply_trophies(title, SimpleNamespace(
            title_name="X", np_communication_id="NPWR1",
            earned_trophies={"bronze": 0, "silver": 0, "gold": 0, "platinum": 0},
            defined_trophies={"bronze": 1, "silver": 0, "gold": 0, "platinum": 0},
        ))
        assert title.consoles == frozenset()

    def test_console_is_still_captured_when_trophy_tiers_are_missing(self):
        """_apply_trophies returns early when earned/defined trophy data is
        absent — consoles must be set before that early return, not after."""
        title = psn.PSNTitle(title_id="1", name="X")
        psn._apply_trophies(title, SimpleNamespace(
            title_name="X", np_communication_id="NPWR1",
            earned_trophies=None, defined_trophies=None,
            title_platform=frozenset({"PS5"}),
        ))
        assert title.consoles == frozenset({"ps5"})


# ── Category fallback ────────────────────────────────────────────────────────
# title_stats()'s own category field — a second, independent per-title
# console signal from PSNAWP, distinct from trophy data's title_platform.
# Used only when trophy data left consoles empty: a played title with no
# trophy match at all, or a matched one whose title_platform reported
# nothing recognized.

class TestCategoryFallback:
    def test_a_ps5_category_resolves_a_title_with_no_trophy_match(self, monkeypatch):
        client = _FakeClient(titles=[_title(name="Returnal", category="ps5_native_game")], trophy_titles=[])
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert result["titles"][0].consoles == frozenset({"ps5"})

    def test_a_ps4_category_resolves_a_title_with_no_trophy_match(self, monkeypatch):
        client = _FakeClient(titles=[_title(name="Bloodborne", category="ps4_game")], trophy_titles=[])
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert result["titles"][0].consoles == frozenset({"ps4"})

    def test_real_trophy_based_consoles_are_never_overridden_by_category(self, monkeypatch):
        """A conflicting category must never win over real trophy evidence —
        the fallback only fires when trophy data left consoles empty."""
        client = _FakeClient(
            titles=[_title(name="Elden Ring", category="ps5_native_game")],
            trophy_titles=[_trophy_title(name="Elden Ring", title_platform=frozenset({"PS4"}))],
        )
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert result["titles"][0].consoles == frozenset({"ps4"})

    def test_a_trophy_matched_title_with_unrecognized_platform_still_falls_back_to_category(self, monkeypatch):
        client = _FakeClient(
            titles=[_title(name="Some Future Title", category="ps5_native_game")],
            trophy_titles=[_trophy_title(name="Some Future Title", title_platform=frozenset({"PS7"}))],
        )
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert result["titles"][0].consoles == frozenset({"ps5"})

    def test_an_unknown_category_and_no_trophy_match_leaves_consoles_empty(self, monkeypatch):
        """The irreducible case: PS3/Vita/PSPC titles (category doesn't
        distinguish these) with no trophy match still land generic — no
        signal exists to resolve them from."""
        client = _FakeClient(titles=[_title(name="Old PS3 Game", category="unknown")], trophy_titles=[])
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert result["titles"][0].consoles == frozenset()

    def test_no_category_at_all_leaves_consoles_empty(self, monkeypatch):
        client = _FakeClient(titles=[_title(name="No Category Field")], trophy_titles=[])
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert result["titles"][0].consoles == frozenset()

    def test_works_against_a_real_enum_like_category_value(self, monkeypatch):
        """PSNAWP's real PlatformCategory is an enum with a .value attribute,
        not a plain string — same defensive shape as title_platform's own
        enum members."""
        client = _FakeClient(
            titles=[_title(name="Ghost of Tsushima", category=SimpleNamespace(value="ps4_game"))],
            trophy_titles=[],
        )
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert result["titles"][0].consoles == frozenset({"ps4"})


# ── Playtime parsing ─────────────────────────────────────────────────────────
# Confirmed against a real account: play_duration is already a timedelta, not
# the ISO 8601 string ("PT228H56M33S") the platform's own docs describe.

class TestPlaytimeParsing:
    def test_a_real_timedelta_converts_to_minutes(self, monkeypatch):
        client = _FakeClient(titles=[_title(hours=10)])
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert result["titles"][0].playtime_minutes == 600

    def test_no_playtime_is_none_not_zero(self, monkeypatch):
        """None means unknown, not "never played" — a real 0 would tell the
        recommender the game was never touched."""
        title = _title()
        title.play_duration = None
        client = _FakeClient(titles=[title])
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert result["titles"][0].playtime_minutes is None


# ── The name join ─────────────────────────────────────────────────────────────
# title_stats and trophy_titles carry no shared id — title_id and
# np_communication_id are two separate Sony namespaces for the same game,
# confirmed against a real account. They only join by name.

class TestNameJoin:
    def test_playtime_and_trophies_combine_for_the_same_game(self, monkeypatch):
        client = _FakeClient(
            titles=[_title(name="Bloodborne", hours=40)],
            trophy_titles=[_trophy_title(name="Bloodborne", earned={"bronze": 2, "silver": 0, "gold": 0, "platinum": 0})],
        )
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert len(result["titles"]) == 1
        title = result["titles"][0]
        assert title.playtime_minutes == 2400
        assert title.trophies_unlocked == 2
        assert title.np_communication_id == "NPWR00001_00"

    def test_the_join_survives_edition_noise_the_way_igdb_matching_needed_to(self):
        """Reuses igdb_match.normalise() specifically so this doesn't have to
        rediscover the same trap Xbox hit matching names to IGDB."""
        from services.igdb_match import normalise
        assert normalise("Bloodborne: Game of the Year Edition") == normalise("Bloodborne")

    def test_a_played_title_with_no_trophy_match_still_has_its_playtime(self, monkeypatch):
        client = _FakeClient(titles=[_title(name="Journey", hours=3)], trophy_titles=[])
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert result["titles"][0].playtime_minutes == 180
        assert result["titles"][0].trophies_total is None

    def test_psns_own_trophy_set_listing_joins_to_the_real_game(self, monkeypatch):
        """
        Confirmed on a real account: PSN listed "Risk of Rain 2 Trophy Set" as
        its own trophy_titles entry, separate from "Risk of Rain 2" in
        title_stats. Left unhandled, the sync produced two library entries —
        one with playtime and no trophies, one with trophies and no playtime
        — for a game the user owns once.
        """
        client = _FakeClient(
            titles=[_title(name="Risk of Rain 2", hours=1)],
            trophy_titles=[_trophy_title(
                name="Risk of Rain 2 Trophy Set",
                earned={"bronze": 3, "silver": 2, "gold": 0, "platinum": 0},
            )],
        )
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert len(result["titles"]) == 1
        title = result["titles"][0]
        assert title.playtime_minutes == 60
        assert title.trophies_unlocked == 5

    def test_a_directors_cut_trophy_list_joins_to_the_base_title_stats_entry(self, monkeypatch):
        """
        Confirmed on a real account: title_stats reported "DEATH STRANDING™"
        (playtime, no trophy data) while trophy_titles separately reported
        "Death Stranding: Director's Cut" (trophy data, no playtime) for one
        PS5 purchase. "director's cut" isn't edition noise normalise() strips
        (unlike "game of the year edition" above) — IGDB can legitimately
        catalog a Director's Cut as its own distinct entry, so normalise()
        must leave it alone for that use. Left unhandled here, the sync split
        one owned game into two library entries.
        """
        client = _FakeClient(
            titles=[_title(name="DEATH STRANDING™", hours=12)],
            trophy_titles=[_trophy_title(
                name="Death Stranding: Director's Cut",
                earned={"bronze": 4, "silver": 1, "gold": 0, "platinum": 0},
            )],
        )
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert len(result["titles"]) == 1
        title = result["titles"][0]
        assert title.playtime_minutes == 720
        assert title.trophies_unlocked == 5

    def test_a_directors_cut_played_separately_from_its_base_game_stays_separate(self, monkeypatch):
        """The edition-stripped fallback must only catch an UNMATCHED trophy
        title — if both the base game and its Director's Cut are each
        played with their own exact-matching trophy list, they stay two
        distinct titles, not collapsed into one."""
        client = _FakeClient(
            titles=[
                _title(name="Death Stranding", title_id="PPSA00001_00", hours=5),
                _title(name="Death Stranding: Director's Cut", title_id="PPSA00002_00", hours=8),
            ],
            trophy_titles=[
                _trophy_title(name="Death Stranding", np_id="NPWR00001_00"),
                _trophy_title(name="Death Stranding: Director's Cut", np_id="NPWR00002_00"),
            ],
        )
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert len(result["titles"]) == 2
        assert {t.np_communication_id for t in result["titles"]} == {"NPWR00001_00", "NPWR00002_00"}


class TestCoverImageFallback:
    """
    IGDB's cover is preferred (via enrichment, when a confident match
    exists), but a title that never matches would otherwise show no image at
    all — the same gap Xbox's own display_image already fills for its titles.
    """

    def test_a_played_titles_own_image_is_captured(self, monkeypatch):
        client = _FakeClient(titles=[_title(name="Journey", image_url="https://psn.example/journey.jpg")])
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert result["titles"][0].image_url == "https://psn.example/journey.jpg"

    def test_a_trophy_only_titles_icon_is_captured(self, monkeypatch):
        client = _FakeClient(
            titles=[],
            trophy_titles=[_trophy_title(name="Crimson Desert", title_icon_url="https://psn.example/crimson.jpg")],
        )
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert result["titles"][0].image_url == "https://psn.example/crimson.jpg"

    def test_the_collapsed_titles_image_comes_from_the_primary_entry(self, monkeypatch):
        """When two title_stats entries collapse into one (the Astro Bot
        case), the image should follow the entry that was actually kept."""
        real = _title(name="Astro Bot", title_id="1", hours=22, image_url="https://psn.example/real.jpg")
        demo = _title(name="ASTRO BOT", title_id="2", hours=0, image_url="https://psn.example/demo.jpg")
        client = _FakeClient(titles=[real, demo], trophy_titles=[_trophy_title(name="Astro Bot")])
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert result["titles"][0].image_url == "https://psn.example/real.jpg"


class TestSameGameListedTwiceByPSN:
    """
    Confirmed on a real account: PSN listed "Astro Bot" under two title_stats
    entries with different title_ids — one at 0 minutes, one at 1323 — and
    both mapped to the exact same trophy list (55/63, identical). Left
    unhandled, the sync created two library entries for what was one real
    game. The signal used here is deliberately narrower than name alone: two
    entries are only collapsed when they share the same matched trophy list,
    Sony's own trophy system agreeing they're one game — not when they merely
    look similarly named, which stays separate the way the Steam merge guard
    keeps a base game and its Definitive Edition apart.
    """

    def test_two_title_stats_entries_sharing_one_trophy_list_become_one_title(self, monkeypatch):
        real = _title(name="Astro Bot", title_id="PPSA21564_00", hours=22)
        demo = _title(name="ASTRO BOT", title_id="PPSA23687_00", hours=0)
        shared_trophies = _trophy_title(name="Astro Bot", earned={"bronze": 5, "silver": 0, "gold": 0, "platinum": 0})
        client = _FakeClient(titles=[real, demo], trophy_titles=[shared_trophies])
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert len(result["titles"]) == 1

    def test_the_higher_playtime_is_kept_not_summed_or_lost(self, monkeypatch):
        real = _title(name="Astro Bot", title_id="PPSA21564_00", hours=22)
        demo = _title(name="ASTRO BOT", title_id="PPSA23687_00", hours=0)
        shared_trophies = _trophy_title(name="Astro Bot")
        client = _FakeClient(titles=[real, demo], trophy_titles=[shared_trophies])
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert result["titles"][0].playtime_minutes == 22 * 60

    def test_the_trophy_data_is_applied_once_not_double_counted(self, monkeypatch):
        real = _title(name="Astro Bot", title_id="PPSA21564_00", hours=22)
        demo = _title(name="ASTRO BOT", title_id="PPSA23687_00", hours=0)
        shared_trophies = _trophy_title(name="Astro Bot", earned={"bronze": 2, "silver": 0, "gold": 0, "platinum": 0})
        client = _FakeClient(titles=[real, demo], trophy_titles=[shared_trophies])
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert result["titles"][0].trophies_unlocked == 2  # not 4

    def test_the_title_id_of_the_real_played_entry_is_kept_not_the_zero_minute_one(self, monkeypatch):
        real = _title(name="Astro Bot", title_id="PPSA21564_00", hours=22)
        demo = _title(name="ASTRO BOT", title_id="PPSA23687_00", hours=0)
        client = _FakeClient(titles=[real, demo], trophy_titles=[_trophy_title(name="Astro Bot")])
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert result["titles"][0].title_id == "PPSA21564_00"

    def test_two_titles_with_similar_names_but_no_shared_trophy_list_stay_separate(self, monkeypatch):
        """
        Name similarity alone must not trigger a merge — this is the same
        caution as the Steam base-game-vs-Definitive-Edition guard. Two
        distinct trophy lists means two real games, whatever the names look
        like.
        """
        a = _title(name="Uncharted 4", title_id="1", hours=10)
        b = _title(name="Uncharted 4: A Thief's End", title_id="2", hours=5)
        client = _FakeClient(
            titles=[a, b],
            trophy_titles=[
                _trophy_title(name="Uncharted 4", np_id="NPWR1"),
                _trophy_title(name="Uncharted 4: A Thief's End", np_id="NPWR2"),
            ],
        )
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert len(result["titles"]) == 2

    def test_an_unmatched_title_with_no_trophy_data_is_unaffected(self, monkeypatch):
        """The common case — one title_stats entry, no collision — must not
        change behaviour."""
        client = _FakeClient(titles=[_title(name="Journey", hours=3)], trophy_titles=[])
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert len(result["titles"]) == 1
        assert result["titles"][0].playtime_minutes == 180


    def test_a_trophy_title_with_no_playtime_match_is_still_imported(self, monkeypatch):
        """
        Trophy progress with no matching played-title entry is still real
        evidence of ownership — different pagination order between the two
        independent lists, or a title that genuinely never reports playtime.
        """
        client = _FakeClient(
            titles=[],
            trophy_titles=[_trophy_title(name="Crimson Desert", earned={"bronze": 1, "silver": 0, "gold": 0, "platinum": 0})],
        )
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert len(result["titles"]) == 1
        assert result["titles"][0].name == "Crimson Desert"
        assert result["titles"][0].trophies_unlocked == 1
        assert result["titles"][0].playtime_minutes is None


# ── Authentication ────────────────────────────────────────────────────────────

class TestExchangeNpsso:
    def test_a_working_npsso_returns_identity_and_a_real_expiry(self, monkeypatch):
        client = _FakeClient(online_id="Sonctka-US", account_id="abc123")
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.exchange_npsso("fake-npsso")

        assert result["online_id"] == "Sonctka-US"
        assert result["account_id"] == "abc123"
        assert result["expires_at"] is not None

    def test_a_bad_npsso_raises_a_clear_error_not_a_raw_library_exception(self, monkeypatch):
        class _BrokenClient(_FakeClient):
            def trophy_summary(self):
                raise _psnawp_error("PSNAWPUnauthorizedError")

        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(_BrokenClient()))

        with pytest.raises(psn.PSNAuthenticationError):
            psn.exchange_npsso("bad-npsso")

    def test_a_sync_time_auth_failure_also_raises_the_domain_error(self, monkeypatch):
        class _BrokenClient(_FakeClient):
            def title_stats(self, limit=None):
                raise _psnawp_error("PSNAWPUnauthorizedError")

        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(_BrokenClient()))

        with pytest.raises(psn.PSNAuthenticationError):
            psn.fetch_library("expired-npsso")

    def test_the_sync_time_message_explains_why_not_just_that(self, monkeypatch):
        """
        By far the most common cause at sync time, not a generic failure — the
        code expires roughly every 10 days with no silent renewal. Naming that
        up front means the next occurrence reads as expected, not alarming.
        """
        class _BrokenClient(_FakeClient):
            def title_stats(self, limit=None):
                raise _psnawp_error("PSNAWPUnauthorizedError")

        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(_BrokenClient()))

        with pytest.raises(psn.PSNAuthenticationError, match="10 days"):
            psn.fetch_library("expired-npsso")


class TestLinkingReportsWhyItStopped:
    """Linking with a fresh code must not say "code rejected" when the real reason
    was the app's own budget or a Sony outage."""

    def _link_failing_with(self, monkeypatch, error):
        class _BrokenClient(_FakeClient):
            def trophy_summary(self):
                raise error

        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(_BrokenClient()))
        return psn.exchange_npsso("fresh-npsso")

    def test_a_rejected_code_still_says_so(self, monkeypatch):
        with pytest.raises(psn.PSNAuthenticationError) as caught:
            self._link_failing_with(monkeypatch, _psnawp_error("PSNAWPAuthenticationError"))
        assert str(caught.value) == sync_messages.PSN_CODE_REJECTED

    def test_an_unrecognised_failure_keeps_the_old_rejected_message(self, monkeypatch):
        with pytest.raises(psn.PSNAuthenticationError) as caught:
            self._link_failing_with(monkeypatch, ValueError("surprise"))
        assert str(caught.value) == sync_messages.PSN_CODE_REJECTED

    @pytest.mark.parametrize("error", [
        psn_rate_limit.PSNRateLimitExceeded("full"),
        psn_rate_limit.PSNRateLimitUnavailable("down"),
    ])
    def test_a_budget_stop_is_not_called_a_rejected_code(self, monkeypatch, error):
        with pytest.raises(psn.PSNBudgetStopped):
            self._link_failing_with(monkeypatch, error)

    def test_a_slow_down_and_an_outage_are_not_called_a_rejected_code(self, monkeypatch):
        with pytest.raises(psn.PSNThrottled):
            self._link_failing_with(monkeypatch, _psnawp_error("PSNAWPTooManyRequestsError"))
        with pytest.raises(psn.PSNUnavailable):
            self._link_failing_with(monkeypatch, _psnawp_error("PSNAWPServerError"))

    def test_all_three_stops_share_one_base_class(self):
        for cls in (psn.PSNThrottled, psn.PSNBudgetStopped, psn.PSNUnavailable):
            assert issubclass(cls, psn.PSNStopped)
            assert not issubclass(cls, psn.PSNAuthenticationError)


# ── Rate limiting ─────────────────────────────────────────────────────────────

class TestRateLimitHookIsAlwaysInstalled:
    def test_fetch_library_installs_the_hook_before_any_client_is_built(self, monkeypatch):
        calls = []
        monkeypatch.setattr(psn.psn_rate_limit, "install_hook", lambda url: calls.append(url))
        monkeypatch.setattr(psn, "PSNAWP", lambda npsso: _FakePSNAWP(_FakeClient()), raising=False)
        # _make_client does the real "from psnawp_api import PSNAWP" locally,
        # so patch the module-level name it resolves through instead.
        import psnawp_api
        monkeypatch.setattr(psnawp_api, "PSNAWP", lambda npsso: _FakePSNAWP(_FakeClient()))

        psn.fetch_library("fake-npsso")

        assert calls == [psn.settings.redis_url]


# ── Per-trophy detail ─────────────────────────────────────────────────────────
# Unlike title_stats()/trophy_titles() above (tier-count aggregates only),
# Client.trophies(..., include_progress=True) returns individual trophy
# name/description/earned-state/group — used lazily, only for one specific
# title, since include_progress doubles PSNAWP's own request count.

class TestFetchTrophyDetail:
    def test_returns_name_description_and_unlock_state(self, monkeypatch):
        trophies = [
            _trophy(trophy_id=1, name="First Steps", earned=True,
                    earned_date_time=datetime(2026, 1, 1, tzinfo=timezone.utc), trophy_group_id="default"),
            _trophy(trophy_id=2, name="Finish The Story", earned=False,
                    earned_date_time=None, trophy_group_id="default"),
        ]
        client = _FakeClient(trophies=trophies)
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        entries = psn.fetch_trophy_detail("npsso", "NPWR00001_00", "ps5")

        assert len(entries) == 2
        first = next(e for e in entries if e["external_key"] == "1")
        assert first["name"] == "First Steps"
        assert first["unlocked"] is True
        assert first["unlocked_at"] == datetime(2026, 1, 1, tzinfo=timezone.utc)
        second = next(e for e in entries if e["external_key"] == "2")
        assert second["unlocked"] is False

    def test_includes_trophy_group_id_for_dlc_attribution(self, monkeypatch):
        """A non-default group id is PSN's own signal that this trophy
        belongs to a specific DLC/expansion's own trophy list."""
        trophies = [_trophy(trophy_id=1, trophy_group_id="001")]
        client = _FakeClient(trophies=trophies)
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        entries = psn.fetch_trophy_detail("npsso", "NPWR00001_00", "ps5")

        assert entries[0]["trophy_group_id"] == "001"

    def test_calls_with_progress_and_all_trophy_groups(self, monkeypatch):
        client = _FakeClient(trophies=[])
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        psn.fetch_trophy_detail("npsso", "NPWR00001_00", "ps5")

        assert client.last_trophies_call["np_communication_id"] == "NPWR00001_00"
        assert client.last_trophies_call["include_progress"] is True
        assert client.last_trophies_call["trophy_group_id"] == "all"

    def test_returns_none_for_an_unrecognized_console(self, monkeypatch):
        client = _FakeClient(trophies=[_trophy()])
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        assert psn.fetch_trophy_detail("npsso", "NPWR00001_00", "ps_console_unknown") is None

    def test_returns_none_on_any_failure(self, monkeypatch):
        class _BrokenClient(_FakeClient):
            def trophies(self, *a, **k):
                raise RuntimeError("expired npsso")

        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(_BrokenClient()))

        assert psn.fetch_trophy_detail("npsso", "NPWR00001_00", "ps5") is None


# ── Why a library fetch failed ──────────────────────────────────────────────
# specs/platform-call-safety.md, Phase 2. Only a rejected sign-in may be
# reported as one: that report stops the daily sync until the user links again.
# A budget stop, a slow-down from Sony, or a Sony outage must say what it was.

class _FailingClient(_FakeClient):
    def __init__(self, error):
        super().__init__()
        self._error = error

    def title_stats(self, limit=None):
        raise self._error


def _fetch_failing_with(monkeypatch, error):
    monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(_FailingClient(error)))
    return psn.fetch_library("fake-npsso")


def _psnawp_error(name):
    from psnawp_api.core import psnawp_exceptions

    return getattr(psnawp_exceptions, name)("{}")


class TestFetchFailureReasons:
    @pytest.mark.parametrize("name", [
        "PSNAWPAuthenticationError", "PSNAWPUnauthorizedError", "PSNAWPInvalidTokenError",
    ])
    def test_a_rejected_sign_in_stays_a_sign_in_failure(self, monkeypatch, name):
        with pytest.raises(psn.PSNAuthenticationError) as caught:
            _fetch_failing_with(monkeypatch, _psnawp_error(name))
        assert str(caught.value) == sync_messages.PSN_CODE_STOPPED

    def test_a_429_from_sony_is_throttled_not_a_sign_in_failure(self, monkeypatch):
        with pytest.raises(psn.PSNThrottled) as caught:
            _fetch_failing_with(monkeypatch, _psnawp_error("PSNAWPTooManyRequestsError"))
        assert str(caught.value) == sync_messages.PSN_THROTTLED

    def test_the_apps_own_budget_stop_is_not_a_sign_in_failure(self, monkeypatch):
        error = psn_rate_limit.PSNRateLimitExceeded("100 requests already made")
        with pytest.raises(psn.PSNBudgetStopped) as caught:
            _fetch_failing_with(monkeypatch, error)
        assert str(caught.value) == sync_messages.PSN_BUDGET_STOPPED

    def test_an_unreachable_budget_store_is_its_own_reason(self, monkeypatch):
        error = psn_rate_limit.PSNRateLimitUnavailable("Redis is unreachable")
        with pytest.raises(psn.PSNBudgetStopped) as caught:
            _fetch_failing_with(monkeypatch, error)
        assert str(caught.value) == sync_messages.PSN_BUDGET_UNAVAILABLE

    @pytest.mark.parametrize("make_error", [
        lambda: _psnawp_error("PSNAWPServerError"),
        lambda: __import__("requests").ConnectionError("reset"),
        lambda: __import__("requests").Timeout("slow"),
    ])
    def test_an_outage_is_unavailable_not_a_sign_in_failure(self, monkeypatch, make_error):
        with pytest.raises(psn.PSNUnavailable) as caught:
            _fetch_failing_with(monkeypatch, make_error())
        assert str(caught.value) == sync_messages.PSN_UNAVAILABLE

    def test_anything_unrecognised_is_not_called_a_sign_in_failure(self, monkeypatch):
        """Unknown errors surface as themselves (recorded as a failed sync), never as an
        expired code."""
        with pytest.raises(ValueError):
            _fetch_failing_with(monkeypatch, ValueError("surprise"))

    def test_none_of_the_new_messages_count_as_a_failed_sign_in(self):
        for name in ("PSN_THROTTLED", "PSN_BUDGET_STOPPED", "PSN_BUDGET_UNAVAILABLE", "PSN_UNAVAILABLE"):
            assert getattr(sync_messages, name) not in sync_messages.LEGACY_SIGN_IN_MESSAGES, name


class TestTrophyMetadataCapture:
    def test_apply_trophies_preserves_tier_counts(self):
        title = psn.PSNTitle(title_id="PPSA1", name="Test")
        trophy_title = SimpleNamespace(
            title_platform=[],
            earned_trophies={"bronze": 10, "silver": 5, "gold": 2, "platinum": 1},
            defined_trophies={"bronze": 20, "silver": 10, "gold": 5, "platinum": 1},
            np_communication_id="NPWR1",
        )
        psn._apply_trophies(title, trophy_title)
        assert title.earned_tiers == {"bronze": 10, "silver": 5, "gold": 2, "platinum": 1}
        assert title.defined_tiers == {"bronze": 20, "silver": 10, "gold": 5, "platinum": 1}

    def test_fetch_trophy_detail_captures_rarity_points_set_and_icon(self, monkeypatch):
        trophies = [
            SimpleNamespace(
                trophy_id=1,
                trophy_name="Plat",
                trophy_detail="All trophies",
                earned=True,
                earned_date_time=datetime(2026, 4, 1, tzinfo=timezone.utc),
                trophy_group_id="default",
                trophy_type=SimpleNamespace(value="platinum"),
                trophy_earned_rate="2.5",
                trophy_rare=SimpleNamespace(value=0),
                trophy_icon_url="https://psn.example/plat.png",
            ),
            SimpleNamespace(
                trophy_id=2,
                trophy_name="DLC Bronze",
                trophy_detail="Beat DLC",
                earned=False,
                earned_date_time=None,
                trophy_group_id="001",
                trophy_type=SimpleNamespace(value="bronze"),
                trophy_earned_rate="45.0",
                trophy_rare=SimpleNamespace(value=3),
                trophy_icon_url="https://psn.example/dlc.png",
            ),
        ]
        client = _FakeClient(trophies=trophies)
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        entries = psn.fetch_trophy_detail("npsso", "NPWR00001_00", "ps5")
        by_key = {e["external_key"]: e for e in entries}

        assert by_key["1"]["rarity_pct"] == 2.5
        assert by_key["1"]["is_rare"] is True
        assert by_key["1"]["points"] == 300
        assert by_key["1"]["set_id"] == "default"
        assert by_key["1"]["is_base_game"] is True
        assert by_key["1"]["icon_url"] == "https://psn.example/plat.png"

        assert by_key["2"]["rarity_pct"] == 45.0
        assert by_key["2"]["is_rare"] is False
        assert by_key["2"]["points"] == 15
        assert by_key["2"]["set_id"] == "001"
        assert by_key["2"]["is_base_game"] is False

    def test_fetch_trophy_level_and_groups_summary(self, monkeypatch):
        class _MetaClient(_FakeClient):
            def trophy_summary(self):
                return SimpleNamespace(trophy_level=312)

            def trophy_groups_summary(self, np_comm_id, platform_type):
                return SimpleNamespace(trophy_groups=[
                    SimpleNamespace(trophy_group_id="default", trophy_group_name="Base Game"),
                    SimpleNamespace(trophy_group_id="001", trophy_group_name="Shadow Expansion"),
                ])

        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(_MetaClient()))
        assert psn.fetch_trophy_level("npsso") == 312
        assert psn.fetch_trophy_groups_summary("npsso", "NPWR1", "ps5") == {
            "default": "Base Game",
            "001": "Shadow Expansion",
        }

    def test_parse_rarity_pct_handles_percent_suffix_none_and_invalid(self):
        assert psn._parse_rarity_pct("12.3%") == 12.3
        assert psn._parse_rarity_pct(None) is None
        assert psn._parse_rarity_pct("invalid") is None

    def test_fetch_library_includes_trophy_level_in_snapshot(self, monkeypatch):
        class _SummaryClient(_FakeClient):
            def trophy_summary(self):
                return SimpleNamespace(trophy_level=312)

        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(_SummaryClient()))

        result = psn.fetch_library("fake-npsso")

        assert result["trophy_level"] == 312

    def test_fetch_library_sets_trophy_level_none_when_summary_fails(self, monkeypatch):
        class _BrokenSummaryClient(_FakeClient):
            def trophy_summary(self):
                raise RuntimeError("summary unavailable")

        client = _BrokenSummaryClient(titles=[_title(name="Bloodborne")])
        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(client))

        result = psn.fetch_library("fake-npsso")

        assert result["trophy_level"] is None
        assert len(result["titles"]) == 1

    def test_fetch_library_propagates_guard_stop_from_trophy_summary(self, monkeypatch):
        class _RateLimitedSummaryClient(_FakeClient):
            def trophy_summary(self):
                raise psn_rate_limit.PSNRateLimitExceeded("budget exhausted")

        monkeypatch.setattr(psn, "_make_client", lambda npsso: _FakePSNAWP(_RateLimitedSummaryClient()))

        with pytest.raises(psn.PSNBudgetStopped):
            psn.fetch_library("fake-npsso")
