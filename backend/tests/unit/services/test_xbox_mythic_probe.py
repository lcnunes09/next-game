"""`next-game xbox-mythic-probe`: asks Xbox which fields an achievement record
and the title history carry, and prints only field names and counts. Every
reply here is fake; no test goes near a real Xbox server."""
import asyncio
from datetime import datetime, timezone

import pytest

import platforms
from models import PlatformAccount
from services import xbox
from services import xbox_mythic_probe as probe
from tests.conftest import make_user

SECRETS = ("Secret Game", "Secret Achievement", "TITLE-777", "ACH-SECRET", "tag-secret", "xuid-secret", "oauth-secret")


def _achievement(i: int, *, unlocked: bool, **extra) -> dict:
    record = {
        "id": f"ACH-SECRET-{i}",
        "name": "Secret Achievement",
        "titleAssociations": [{"name": "Secret Game", "id": 777}],
        "progressState": "Achieved" if unlocked else "NotStarted",
        "rarity": {"currentCategory": "Common" if i % 2 else "Rare", "currentPercentage": 12.5},
        "groupIds": [],
    }
    record.update(extra)
    return record


def _game_reply(*, unlocked: int, total: int, groups: dict | None = None, mythic_value: str | None = None) -> dict:
    achievements = [
        _achievement(i, unlocked=i < unlocked, **({"tier": mythic_value} if mythic_value and i < unlocked else {}))
        for i in range(total)
    ]
    body = {"achievements": achievements, "pagingInfo": {"totalRecords": total}}
    if groups is not None:
        body["completion"] = [{"titleId": "TITLE-777", "groups": groups}]
    return body


def _group(kind: str, ids: list[str], unlocked_ids: list[str], complete: bool) -> dict:
    return {"groupType": kind, "achievementIds": ids, "unlockedAchievementIds": unlocked_ids,
            "isComplete": complete, "completedTime": "2026-10-01T00:00:00Z" if complete else None}


def _hub_title(title_id: str, current: int, total: int, *, mythic: bool | None = None, **extra) -> dict:
    """`isMythic` sits inside the `achievement` block in Xbox's real reply."""
    block = {"currentAchievements": current, "totalAchievements": total, "currentGamerscore": 10}
    if mythic is not None:
        block["isMythic"] = mythic
    return {"titleId": title_id, "name": "Secret Game", "devices": ["XboxSeries"], "achievement": block, **extra}


class FakeXbox:
    """Answers the title history and each game's achievements; remembers every ask."""

    def __init__(self, hub: probe.Reply, games: dict[str, probe.Reply] | None = None):
        self.hub = hub
        self.games = games or {}
        self.asked: list[tuple[str, str, dict]] = []
        self.pauses: list[float] = []

    async def fetch(self, kind: str, title_id: str | None = None) -> probe.Reply:
        self.asked.append((kind, title_id or "", {}))
        if kind == "hub":
            return self.hub
        return self.games.get(title_id, probe.Reply(404, None))

    async def pause(self, seconds: float) -> None:
        self.pauses.append(seconds)


def _run(fake: FakeXbox) -> list[str]:
    return asyncio.run(probe.probe(fake.fetch, fake.pause))


class TestHubSummary:
    def test_lists_field_names_at_each_level_without_values(self):
        body = {"xuid": "xuid-secret", "titles": [_hub_title("TITLE-777", 3, 3, isMythic=True)]}
        summary = probe.summarise_hub(body)
        assert summary.readable
        assert summary.titles == 1
        assert "isMythic" in summary.title_fields
        assert "currentAchievements" in summary.achievement_fields

    def test_finds_mythic_named_fields_anywhere_and_counts_true_values(self):
        body = {"titles": [
            _hub_title("1", 3, 3, isMythic=True),
            _hub_title("2", 1, 3, isMythic=False),
            {**_hub_title("3", 2, 2), "achievement": {"currentAchievements": 2, "mythicsUnlocked": 4}},
        ]}
        found = {f.path: f for f in probe.summarise_hub(body).mythic_fields}
        assert found["titles[].isMythic"].present == 2 and found["titles[].isMythic"].set == 1
        assert found["titles[].achievement.mythicsUnlocked"].set == 1

    def test_no_mythic_field_is_reported_as_none_found(self):
        assert probe.summarise_hub({"titles": [_hub_title("1", 1, 2)]}).mythic_fields == []

    def test_an_unknown_shape_is_unreadable_not_empty(self):
        assert probe.summarise_hub({"other": 1}).readable is False
        assert probe.summarise_hub(None).readable is False


class TestPickGames:
    def test_picks_the_most_complete_games_first_and_skips_windows_detected_ones(self):
        titles = [
            _hub_title("a", 1, 10), _hub_title("b", 10, 10), _hub_title("c", 5, 5),
            {**_hub_title("d", 9, 9), "devices": ["Win32"]}, _hub_title("e", 0, 10), _hub_title("f", 0, 0),
        ]
        assert probe.pick_games({"titles": titles}, 2) == ["b", "c"]

    def test_games_with_no_achievements_are_never_picked(self):
        assert probe.pick_games({"titles": [_hub_title("f", 0, 0)]}, 5) == []

    def test_an_unreadable_reply_picks_nothing(self):
        assert probe.pick_games(None, 5) == []


class TestSummariseGame:
    def test_counts_and_names_fields_and_distinct_rarity_values(self):
        summary = probe.summarise_game(_game_reply(unlocked=3, total=4))
        assert summary.readable
        assert (summary.total, summary.unlocked) == (4, 3)
        assert "groupIds" in summary.fields and "rarity.currentCategory" in summary.fields
        assert summary.values["rarity.currentCategory"] == {"Common": 2, "Rare": 2}
        assert summary.group_ids_filled == 0 and summary.completion_present is False
        assert summary.unlocked_mythic == 0

    def test_a_complete_base_game_group_counts_its_unlocked_achievements_as_mythic(self):
        ids = [f"ACH-SECRET-{i}" for i in range(3)]
        body = _game_reply(unlocked=3, total=3, groups={"g1": _group("BaseGame", ids, ids, True)})
        summary = probe.summarise_game(body)
        assert summary.completion_present and summary.groups == {"BaseGame": 1}
        assert summary.groups_complete == 1
        assert summary.unlocked_mythic == 3
        assert "groupType" in summary.group_fields and "isComplete" in summary.group_fields

    def test_an_incomplete_or_add_on_group_is_not_mythic(self):
        ids = [f"ACH-SECRET-{i}" for i in range(3)]
        body = _game_reply(unlocked=2, total=3, groups={
            "g1": _group("BaseGame", ids, ids[:2], False),
            "g2": _group("AddOn", ids, ids, True),
        })
        summary = probe.summarise_game(body)
        assert summary.groups == {"BaseGame": 1, "AddOn": 1}
        assert summary.unlocked_mythic == 0

    def test_group_ids_filled_are_counted(self):
        body = _game_reply(unlocked=2, total=2)
        body["achievements"][0]["groupIds"] = ["g1"]
        assert probe.summarise_game(body).group_ids_filled == 1

    def test_a_mythic_value_on_a_record_is_counted_on_unlocked_ones_only(self):
        summary = probe.summarise_game(_game_reply(unlocked=2, total=3, mythic_value="Mythic"))
        assert summary.values["tier"] == {"Mythic": 2}
        assert summary.unlocked_mythic == 2

    def test_odd_value_text_is_never_echoed(self):
        body = _game_reply(unlocked=1, total=1)
        body["achievements"][0]["rarity"]["currentCategory"] = "Secret Achievement name with spaces"
        assert probe.summarise_game(body).values["rarity.currentCategory"] == {"(other text)": 1}

    def test_a_value_that_repeats_the_record_or_game_name_is_hidden(self):
        body = _game_reply(unlocked=2, total=2)
        body["achievements"][0]["name"] = "Hades"
        body["achievements"][0]["rarity"]["currentCategory"] = "Hades"
        body["achievements"][1]["titleAssociations"] = [{"name": "Celeste"}]
        body["achievements"][1]["rarity"]["currentCategory"] = "celeste"
        assert probe.summarise_game(body).values["rarity.currentCategory"] == {"(other text)": 2}

    def test_text_false_in_a_mythic_field_is_not_set(self):
        body = _game_reply(unlocked=2, total=2)
        body["achievements"][0]["isMythic"] = "false"
        body["achievements"][1]["isMythic"] = "true"
        assert probe.summarise_game(body).unlocked_mythic == 1

    def test_a_number_in_a_mythic_field_marks_an_unlocked_record_only_when_above_zero(self):
        body = _game_reply(unlocked=2, total=3)
        body["achievements"][0]["mythicCount"] = 0
        body["achievements"][1]["mythicCount"] = 2
        body["achievements"][2]["mythicCount"] = 5  # locked, so not counted
        assert probe.summarise_game(body).unlocked_mythic == 1

    def test_an_unknown_shape_is_unreadable_not_empty(self):
        assert probe.summarise_game({"other": 1}).readable is False
        assert probe.summarise_game(None).readable is False


class TestAskedParameters:
    def test_the_achievements_ask_does_not_filter_to_achievements_still_to_earn(self):
        # `possibleOnly` hides unlocked achievements, which made every game
        # look unfinished in the first run of this check.
        params = probe.game_params("TITLE-777")
        assert params["titleId"] == "TITLE-777"
        assert "possibleOnly" not in params


class TestHubCrossCheck:
    def _body(self) -> dict:
        return {"achievementSummary": {"mythicsUnlocked": 1}, "titles": [
            _hub_title("A", 5, 5, mythic=True),       # flagged, complete
            _hub_title("B", 2, 9, mythic=True),       # flagged, not complete
            _hub_title("C", 4, 4, mythic=False),                    # complete, not flagged
            _hub_title("D", 0, 6),                      # neither
        ]}

    def test_it_counts_flagged_and_complete_titles_against_each_other(self):
        cross = probe.summarise_hub(self._body()).cross
        assert (cross.flagged, cross.flagged_complete, cross.complete, cross.complete_unflagged) == (2, 1, 2, 1)

    def test_it_reports_the_account_total_when_present(self):
        assert probe.summarise_hub(self._body()).cross.account_total == 1

    def test_a_missing_account_total_is_none_not_zero(self):
        assert probe.summarise_hub({"titles": [_hub_title("A", 1, 1)]}).cross.account_total is None

    def test_the_cross_check_line_is_printed_with_counts_only(self):
        fake = FakeXbox(probe.Reply(200, self._body()))
        text = "\n".join(_run(fake))
        assert "flagged isMythic: 2 of 4 titles (1 of them fully unlocked)" in text
        assert "fully unlocked but not flagged: 1" in text
        assert "account total mythicsUnlocked: 1" in text
        assert "Secret Game" not in text


class TestGameAgainstHistory:
    def test_it_prints_the_unlocked_values_seen_and_whether_the_two_replies_agree(self):
        hub = probe.Reply(200, {"titles": [_hub_title("T1", 2, 3)]})
        fake = FakeXbox(hub, {"T1": probe.Reply(200, _game_reply(unlocked=2, total=3))})
        text = "\n".join(_run(fake))
        assert "values of progressState: Achieved 2, NotStarted 1" in text
        assert "title history says 2 of 3 unlocked; this reply agrees" in text

    def test_a_disagreement_is_said_plainly(self):
        hub = probe.Reply(200, {"titles": [_hub_title("T1", 3, 3)]})
        fake = FakeXbox(hub, {"T1": probe.Reply(200, _game_reply(unlocked=0, total=3))})
        assert "title history says 3 of 3 unlocked; this reply says 0 (they differ)" in "\n".join(_run(fake))


class TestLargeGames:
    def test_a_game_larger_than_one_page_is_not_compared(self):
        hub = probe.Reply(200, {"titles": [_hub_title("T1", 600, 700)]})
        fake = FakeXbox(hub, {"T1": probe.Reply(200, _game_reply(unlocked=500, total=500))})
        text = "\n".join(_run(fake))
        assert "not compared" in text and "(they differ)" not in text


class TestProbe:
    def _fake(self, **kw) -> FakeXbox:
        hub = probe.Reply(200, {"titles": [_hub_title("TITLE-777", 3, 3, mythic=True)]})
        ids = [f"ACH-SECRET-{i}" for i in range(3)]
        games = {"TITLE-777": probe.Reply(200, _game_reply(
            unlocked=3, total=3, groups={"g1": _group("BaseGame", ids, ids, True)}))}
        return FakeXbox(hub, games, **kw) if kw else FakeXbox(hub, games)

    def test_a_full_run_prints_field_names_and_counts_but_no_titles_or_ids(self):
        text = "\n".join(_run(self._fake()))
        for secret in SECRETS:
            assert secret not in text
        assert "titles[].achievement.isMythic" in text
        assert "BaseGame" in text
        assert "unlocked achievements marked Mythic: 3" in text

    def test_it_ends_with_a_conclusion_that_says_mythic_data_was_found(self):
        assert _run(self._fake())[-1].startswith("Conclusion: Xbox sends Mythic data")

    def test_no_mythic_field_anywhere_says_so_plainly(self):
        fake = FakeXbox(probe.Reply(200, {"titles": [_hub_title("T1", 2, 2)]}),
                        {"T1": probe.Reply(200, _game_reply(unlocked=2, total=2))})
        assert _run(fake)[-1].startswith("Conclusion: no Mythic field")

    def test_an_empty_history_is_unknown_not_a_negative(self):
        lines = _run(FakeXbox(probe.Reply(200, {"titles": []})))
        assert lines[-1].startswith("Conclusion: unknown")
        assert "no Mythic field was found" not in "\n".join(lines)

    def test_a_history_with_no_achievements_is_unknown(self):
        lines = _run(FakeXbox(probe.Reply(200, {"titles": [_hub_title("T1", 0, 0)]})))
        assert lines[-1].startswith("Conclusion: unknown")

    def test_every_game_refused_is_unknown_not_a_negative(self):
        hub = probe.Reply(200, {"titles": [_hub_title("A", 3, 3), _hub_title("B", 2, 2)]})
        lines = _run(FakeXbox(hub, {"A": probe.Reply(400, None), "B": probe.Reply(404, None)}))
        assert lines[-1].startswith("Conclusion: unknown")

    @pytest.mark.parametrize("status", [401, 403])
    def test_a_refused_sign_in_on_a_game_stops_the_run_with_the_reconnect_hint(self, status):
        hub = probe.Reply(200, {"titles": [_hub_title("A", 3, 3), _hub_title("B", 2, 2)]})
        fake = FakeXbox(hub, {"A": probe.Reply(status, None), "B": probe.Reply(200, _game_reply(unlocked=2, total=2))})
        lines = _run(fake)
        assert len([1 for k, *_ in fake.asked if k == "game"]) == 1
        assert any("Reconnect Xbox" in line for line in lines)
        assert lines[-1].startswith("Conclusion: unknown")

    def test_a_refused_title_history_with_401_gives_the_reconnect_hint(self):
        assert any("Reconnect Xbox" in line for line in _run(FakeXbox(probe.Reply(401, None))))

    def test_a_reply_that_breaks_the_summary_is_reported_not_raised(self, monkeypatch):
        def explode(body):
            raise ValueError("secret detail")

        monkeypatch.setattr(probe, "summarise_game", explode)
        text = "\n".join(_run(self._fake()))
        assert "secret detail" not in text and "unreadable" in text

    def test_a_refused_title_history_stops_before_asking_about_games(self):
        fake = FakeXbox(probe.Reply(403, None))
        lines = _run(fake)
        assert "HTTP 403" in lines[0]
        assert [k for k, *_ in fake.asked] == ["hub"]
        assert lines[-1].startswith("Conclusion: unknown")

    def test_a_game_that_is_refused_shows_its_status_and_the_run_goes_on(self):
        hub = probe.Reply(200, {"titles": [_hub_title("A", 3, 3), _hub_title("B", 2, 2)]})
        fake = FakeXbox(hub, {"A": probe.Reply(400, None), "B": probe.Reply(200, _game_reply(unlocked=2, total=2))})
        text = "\n".join(_run(fake))
        assert "HTTP 400" in text and "2 achievements" in text

    def test_too_many_requests_stops_the_run_instead_of_pushing_on(self):
        hub = probe.Reply(200, {"titles": [_hub_title("A", 3, 3), _hub_title("B", 2, 2)]})
        fake = FakeXbox(hub, {"A": probe.Reply(429, None), "B": probe.Reply(200, _game_reply(unlocked=2, total=2))})
        lines = _run(fake)
        assert [k for k, t, _ in fake.asked if k == "game"] == ["game"]
        assert any("too many requests" in line.lower() for line in lines)

    def test_it_asks_for_at_most_five_games_and_pauses_between_asks(self):
        titles = [_hub_title(str(i), 5, 5) for i in range(9)]
        fake = FakeXbox(probe.Reply(200, {"titles": titles}),
                        {str(i): probe.Reply(200, _game_reply(unlocked=5, total=5)) for i in range(9)})
        _run(fake)
        assert len([1 for k, *_ in fake.asked if k == "game"]) == probe.GAMES_TO_ASK == 5
        assert len(fake.pauses) == 5 and set(fake.pauses) == {probe.PAUSE_SECONDS}

    def test_a_dropped_connection_is_reported_not_raised(self):
        fake = self._fake()

        async def boom(kind, title_id=None):
            raise OSError("secret detail")

        text = "\n".join(asyncio.run(probe.probe(boom, fake.pause)))
        assert "secret detail" not in text and "could not be reached" in text


class TestRun:
    def _account(self, db, **kw):
        user = make_user(db)
        db.add(PlatformAccount(user_id=user.id, platform=platforms.XBOX, platform_user_id="xuid-secret",
                               display_name="tag-secret", oauth_token="oauth-secret", **kw))
        db.commit()

    def _patch(self, monkeypatch, lines, token="rotated-token"):
        async def fake_with_client(oauth_token, work):
            assert oauth_token == "oauth-secret"
            return lines, token, datetime(2027, 1, 1, tzinfo=timezone.utc)

        monkeypatch.setattr(xbox, "_with_client", fake_with_client)

    def test_no_xbox_link_says_so(self, db):
        make_user(db)
        assert probe.run(db) == (1, ["No Xbox account is linked. Link it in Settings first."])

    def test_an_account_with_no_saved_sign_in_says_to_link_again(self, db):
        user = make_user(db)
        db.add(PlatformAccount(user_id=user.id, platform=platforms.XBOX, platform_user_id="x"))
        db.commit()
        assert probe.run(db)[0] == 1

    def test_a_run_keeps_only_the_rotated_sign_in_and_nothing_else(self, db, monkeypatch):
        self._account(db)
        self._patch(monkeypatch, ["a line"])
        code, lines = probe.run(db)
        assert (code, lines) == (0, ["a line"])
        account = db.query(PlatformAccount).filter_by(platform=platforms.XBOX).one()
        assert account.oauth_token == "rotated-token"
        assert db.query(PlatformAccount).filter_by(platform=platforms.XBOX).count() == 1

    def test_a_sync_in_progress_is_not_disturbed(self, db, monkeypatch):
        self._account(db, sync_started_at=datetime.now(timezone.utc))
        self._patch(monkeypatch, ["x"])
        code, lines = probe.run(db)
        assert code == 1 and "sync is running" in lines[0]

    def test_an_expired_sign_in_says_to_reconnect_and_prints_no_detail(self, db, monkeypatch):
        self._account(db)

        async def expired(oauth_token, work):
            raise xbox.XboxAuthExpired("oauth-secret detail")

        monkeypatch.setattr(xbox, "_with_client", expired)
        code, lines = probe.run(db)
        assert code == 1 and "Reconnect Xbox" in lines[0] and "oauth-secret" not in lines[0]

    def test_xbox_not_configured_is_said_plainly(self, db, monkeypatch):
        self._account(db)

        async def unconfigured(oauth_token, work):
            raise xbox.XboxNotConfigured("x")

        monkeypatch.setattr(xbox, "_with_client", unconfigured)
        code, lines = probe.run(db)
        assert code == 1 and "not set up" in lines[0]
