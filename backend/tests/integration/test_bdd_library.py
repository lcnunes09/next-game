"""
pytest-bdd step definitions for tests/features/library.feature

Each step maps directly to a Gherkin step and uses the shared
sync_client + in-memory SQLite fixtures from conftest.py.

Note: pytest-bdd does NOT support async steps.
      All HTTP calls use the synchronous `sync_client` fixture.
"""
import pytest
from pytest_bdd import given, when, then, scenarios, parsers
from httpx import Client

from tests.conftest import DEFAULT_STEAM_ID, UNKNOWN_STEAM_ID, make_user, make_game, make_user_game

scenarios("../features/library.feature")


@pytest.fixture
def context():
    return {}


# ── Given steps ──────────────────────────────────────────────────────────────

@given(parsers.parse('a user with steam_id "{steam_id}" exists in the system'))
def user_exists(steam_id, db, context):
    # The id in the feature file is descriptive only: identity now comes from
    # the session headers the client fixture sends, not from the URL.
    context["user"] = make_user(db, steam_id=DEFAULT_STEAM_ID)
    context["steam_id"] = DEFAULT_STEAM_ID


@given(parsers.parse('the user has a game "{name}" with steam_appid {appid:d}'))
def user_has_game(name, appid, db, context):
    game = make_game(db, steam_appid=appid, name=name)
    context["game"] = game
    make_user_game(db, context["user"], game)
    context.setdefault("games", {})[appid] = game


@given(parsers.parse('the user has a game "{name}" with steam_appid {appid:d} that is hidden'))
def user_has_hidden_game(name, appid, db, context):
    game = make_game(db, steam_appid=appid, name=name)
    context["game"] = game
    make_user_game(db, context["user"], game, hidden=True)


# ── When steps ────────────────────────────────────────────────────────────────

@when(parsers.parse('I request the library for steam_id "{steam_id}"'))
def request_library(steam_id, sync_client: Client, context):
    context["response"] = sync_client.get(f"/api/library")


@when("I request the library for an unknown steam user")
def request_library_unknown_user(sync_client: Client, context):
    context["response"] = sync_client.get(f"/api/library")


@when(parsers.parse('I request the library for steam_id "{steam_id}" with include_hidden=true'))
def request_library_with_hidden(steam_id, sync_client: Client, context):
    context["response"] = sync_client.get(f"/api/library?include_hidden=true")


@when(parsers.parse('I update steam_appid {appid:d} for steam_id "{steam_id}" with status "{status}"'))
def update_game_status(appid, steam_id, status, sync_client: Client, context):
    context["response"] = sync_client.patch(
        f"/api/library/game/{context['game'].id}",
        json={"status": status}
    )


@when(parsers.parse('I update steam_appid {appid:d} for steam_id "{steam_id}" with personal_rating {rating:d}'))
def update_game_rating(appid, steam_id, rating, sync_client: Client, context):
    context["response"] = sync_client.patch(
        f"/api/library/game/{context['game'].id}",
        json={"personal_rating": rating}
    )


# ── Then steps ────────────────────────────────────────────────────────────────

@then(parsers.parse("the response status is {status:d}"))
def response_status(status, context):
    assert context["response"].status_code == status


@then("the response is an empty list")
def response_is_empty(context):
    assert context["response"].json() == []


@then(parsers.parse('the library contains a game named "{name}"'))
def library_contains_game(name, context):
    games = context["response"].json()
    names = [g["game"]["name"] for g in games]
    assert name in names, f"Expected '{name}' in {names}"


@then(parsers.parse('the library does not contain a game named "{name}"'))
def library_not_contains_game(name, context):
    games = context["response"].json()
    names = [g["game"]["name"] for g in games]
    assert name not in names


@then(parsers.parse('the game status is "{status}"'))
def game_status_is(status, context):
    assert context["response"].json()["status"] == status


@then("the game status_locked is true")
def game_status_locked(context):
    assert context["response"].json()["status_locked"] is True


@then(parsers.parse("the game personal_rating is {rating:d}"))
def game_rating_is(rating, context):
    assert context["response"].json()["personal_rating"] == rating
