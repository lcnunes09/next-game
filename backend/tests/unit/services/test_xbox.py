"""
The Xbox reading rules.

Each of these encodes something the phase-00 spike discovered the hard way, and
that produces confidently wrong data rather than an error when got wrong. The
values come from a real account's response shapes.
"""
from datetime import datetime, timezone

from services import xbox


# ── Windows-detected titles ───────────────────────────────────────────────────
# The Xbox app records Windows games it merely notices running. It knows the
# launch date but no playtime, and on a real account every such title was
# already in the user's Steam library. Importing them would create duplicate
# entries with no playtime, next to the Steam rows that have the real numbers.

def test_win32_title_is_treated_as_detected_not_owned():
    title = xbox.parse_title({"titleId": "1", "name": "Undertale", "devices": ["Win32"]})
    assert title.is_detected_windows_game


def test_xbox_native_title_is_not_treated_as_detected():
    for devices in (["PC", "XboxSeries"], ["XboxOne", "XboxSeries"], ["PC"]):
        title = xbox.parse_title({"titleId": "2", "name": "Avowed", "devices": devices})
        assert not title.is_detected_windows_game, devices


def test_playable_titles_drops_only_the_detected_ones():
    titles = [
        xbox.parse_title({"titleId": "1", "name": "Balatro", "devices": ["Win32"]}),
        xbox.parse_title({"titleId": "2", "name": "Forza Horizon 6", "devices": ["PC", "XboxSeries"]}),
        xbox.parse_title({"titleId": "3", "name": "Counter-Strike 2", "devices": ["Win32"]}),
    ]
    kept = xbox.playable_titles(titles)
    assert [t.name for t in kept] == ["Forza Horizon 6"]


# ── Achievement pagination ────────────────────────────────────────────────────
# The service pages at 32 by default and the short response is well-formed, so
# a game with 46 achievements reports "32/32 = 100%" and looks correct.

def test_truncated_response_is_reported(caplog):
    payload = {
        "achievements": [{"progressState": "Achieved", "rewards": [{"type": "Gamerscore", "value": "10"}]}] * 32,
        "pagingInfo": {"totalRecords": 46},
    }
    with caplog.at_level("WARNING"):
        xbox.parse_achievements(payload, "Beast of Reincarnation")

    assert "truncated" in caplog.text
    assert "Beast of Reincarnation" in caplog.text
    assert "32" in caplog.text and "46" in caplog.text


def test_complete_response_is_not_reported(caplog):
    payload = {
        "achievements": [{"progressState": "Achieved", "rewards": [{"type": "Gamerscore", "value": "20"}]}] * 46,
        "pagingInfo": {"totalRecords": 46},
    }
    with caplog.at_level("WARNING"):
        result = xbox.parse_achievements(payload, "Beast of Reincarnation")

    assert "truncated" not in caplog.text
    assert result["achievements_unlocked"] == 46
    assert result["achievements_total"] == 46
    assert result["gamerscore"] == 920


def test_only_achieved_entries_count_as_unlocked():
    payload = {
        "achievements": [
            {"progressState": "Achieved", "rewards": [{"type": "Gamerscore", "value": "10"}]},
            {"progressState": "NotStarted", "rewards": [{"type": "Gamerscore", "value": "90"}]},
            {"progressState": "InProgress", "rewards": [{"type": "Gamerscore", "value": "50"}]},
        ],
        "pagingInfo": {"totalRecords": 3},
    }
    result = xbox.parse_achievements(payload)

    assert result["achievements_unlocked"] == 1
    assert result["achievements_total"] == 3
    assert result["gamerscore"] == 10
    assert result["gamerscore_total"] == 150


# ── Per-achievement detail ────────────────────────────────────────────────────
# Unlike Steam and PSN, Xbox's own achievements call already returns full
# per-achievement detail alongside the counts — no separate schema/detail
# call needed, just persisting what's already being fetched.

class TestParseAchievementEntries:
    def test_extracts_name_description_and_unlock_state(self):
        payload = {
            "achievements": [
                {
                    "id": "1", "name": "First Steps", "description": "Take your first step.",
                    "lockedDescription": "???", "progressState": "Achieved",
                    "progression": {"timeUnlocked": "2026-01-15T10:30:00.0000000Z"},
                },
                {
                    "id": "2", "name": "Finish The Story", "description": "Complete the campaign.",
                    "lockedDescription": "Complete the campaign.", "progressState": "NotStarted",
                },
            ],
        }
        entries = xbox.parse_achievement_entries(payload)
        assert len(entries) == 2

        first = next(e for e in entries if e["external_key"] == "1")
        assert first["name"] == "First Steps"
        assert first["description"] == "Take your first step."
        assert first["unlocked"] is True
        assert first["unlocked_at"] == datetime(2026, 1, 15, 10, 30, tzinfo=timezone.utc)

        second = next(e for e in entries if e["external_key"] == "2")
        assert second["unlocked"] is False
        assert second["unlocked_at"] is None

    def test_falls_back_to_locked_description_when_no_unlocked_one_given(self):
        payload = {"achievements": [{
            "id": "1", "name": "Secret", "progressState": "NotStarted",
            "lockedDescription": "A mysterious achievement.",
        }]}
        entries = xbox.parse_achievement_entries(payload)
        assert entries[0]["description"] == "A mysterious achievement."

    def test_skips_entries_with_no_id(self):
        payload = {"achievements": [{"name": "No Id", "progressState": "Achieved"}]}
        assert xbox.parse_achievement_entries(payload) == []

    def test_empty_payload_returns_empty_list(self):
        assert xbox.parse_achievement_entries({}) == []

    def test_malformed_unlock_timestamp_is_ignored_not_raised(self):
        payload = {"achievements": [{
            "id": "1", "progressState": "Achieved",
            "progression": {"timeUnlocked": "not-a-real-timestamp"},
        }]}
        entries = xbox.parse_achievement_entries(payload)
        assert entries[0]["unlocked"] is True
        assert entries[0]["unlocked_at"] is None


def test_a_title_with_no_achievements_reports_no_completion():
    """Evony and MUDANG expose no achievements at all — that is unknown, not 0%."""
    title = xbox.parse_title({"titleId": "9", "name": "Evony", "devices": ["PC"]})
    assert title.completion_pct is None


def test_completion_is_a_percentage_of_the_real_total():
    title = xbox.parse_title({"titleId": "4", "name": "Clair Obscur", "devices": ["PC", "XboxSeries"]})
    title.achievements_unlocked, title.achievements_total = 14, 55
    assert title.completion_pct == 25.45


# ── Title parsing ─────────────────────────────────────────────────────────────

def test_parses_the_fields_the_library_needs():
    played = datetime(2026, 8, 20, 21, 3, 11, tzinfo=timezone.utc)
    title = xbox.parse_title({
        "titleId": "1884582337",
        "name": "Beast of Reincarnation",
        "devices": ["PC", "XboxSeries"],
        "displayImage": "https://example.invalid/cover.jpg",
        "titleHistory": {"lastTimePlayed": played},
        "detail": {"genres": ["Action & adventure"], "releaseDate": datetime(2026, 3, 1, tzinfo=timezone.utc)},
    })

    assert title.title_id == "1884582337"
    assert title.name == "Beast of Reincarnation"
    assert title.last_played == played
    assert title.genres == ["Action & adventure"]
    assert title.release_year == 2026
    assert title.display_image.endswith("cover.jpg")


def test_missing_optional_sections_do_not_raise():
    """Not every title carries history or detail; a sync must not die on one."""
    title = xbox.parse_title({"titleId": "7", "name": "Sparse Title", "devices": []})
    assert title.last_played is None
    assert title.genres == []
    assert title.release_year is None


def test_parse_achievement_entries_extracts_rarity_points_and_icon():
    payload = {
        "achievements": [
            {
                "id": "101",
                "name": "Rare Hero",
                "description": "Defeat the secret boss",
                "progressState": "Achieved",
                "progression": {"timeUnlocked": "2026-05-01T12:00:00Z"},
                "rarity": {"currentCategory": "Rare", "currentPercentage": 4.5},
                "rewards": [{"type": "Gamerscore", "value": "50"}],
                "mediaAssets": [
                    {"type": "Banner", "url": "https://img.example/banner.png"},
                    {"type": "Icon", "url": "https://img.example/icon.png"},
                ],
            },
            {
                "id": "102",
                "name": "Common Start",
                "progressState": "NotStarted",
                "rarity": {"currentCategory": "Common", "currentPercentage": 78.2},
                "rewards": [{"type": "Gamerscore", "value": "10"}],
            },
            {
                "id": "103",
                "name": "Malformed Rarity",
                "progressState": "NotStarted",
                "rarity": {"currentPercentage": "not-a-number"},
            },
        ]
    }
    entries = xbox.parse_achievement_entries(payload)
    by_key = {e["external_key"]: e for e in entries}

    assert by_key["101"]["rarity_pct"] == 4.5
    assert by_key["101"]["is_rare"] is True
    assert by_key["101"]["points"] == 50
    assert by_key["101"]["icon_url"] == "https://img.example/icon.png"

    assert by_key["102"]["rarity_pct"] == 78.2
    assert by_key["102"]["is_rare"] is False
    assert by_key["102"]["points"] == 10
    assert by_key["102"]["icon_url"] is None

    assert by_key["103"]["rarity_pct"] is None
    assert by_key["103"]["is_rare"] is None
    assert by_key["103"]["points"] == 0

