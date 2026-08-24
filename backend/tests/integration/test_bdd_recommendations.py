"""
pytest-bdd step definitions for tests/features/recommendations.feature
Uses synchronous sync_client (pytest-bdd doesn't support async steps).
"""
import pytest
from pytest_bdd import given, when, then, scenarios, parsers
from httpx import Client
from datetime import datetime, timezone

from tests.conftest import DEFAULT_STEAM_ID, UNKNOWN_STEAM_ID, make_user, make_game, make_user_game

scenarios("../features/recommendations.feature")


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


@given(parsers.parse("the user has a stored recommendation for steam_appid {appid:d} with score {score:f}"))
def user_has_recommendation(appid, score, db, context):
    from models import Recommendation
    user = context["user"]
    game = make_game(db, steam_appid=appid, name=f"Game {appid}")
    rec = Recommendation(
        user_id=user.id,
        game_id=game.id,
        steam_appid=appid,
        name=game.name,
        score=score,
        content_score=score,
        als_score=0.0,
        generated_at=datetime.now(timezone.utc),
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    context.setdefault("recs", {})[appid] = rec


@given(parsers.parse('the recommendation for steam_appid {appid:d} has an explanation "{text}"'))
def recommendation_has_explanation(appid, text, db, context):
    from models import Recommendation
    rec = context["recs"][appid]
    db.query(Recommendation).filter(Recommendation.id == rec.id).update(
        {"explanation_text": text}
    )
    db.commit()


# ── When steps ────────────────────────────────────────────────────────────────

@when(parsers.parse('I request recommendations for steam_id "{steam_id}"'))
def request_recommendations(steam_id, sync_client: Client, context):
    context["response"] = sync_client.get(f"/api/recommendations")


@when("I request recommendations for an unknown steam user")
def request_recommendations_unknown_user(sync_client: Client, context):
    context["response"] = sync_client.get(f"/api/recommendations")


@when(parsers.parse('I request an explanation for steam_appid {appid:d} for steam_id "{steam_id}"'))
def request_explanation(appid, steam_id, sync_client: Client, db, context):
    from models import Game
    game = db.query(Game).filter(Game.steam_appid == appid).first()
    game_id = game.id if game else 999999
    context["response"] = sync_client.get(f"/api/recommendations/game/{game_id}/explanation")


# ── Then steps ────────────────────────────────────────────────────────────────

@then(parsers.parse("the response status is {status:d}"))
def response_status(status, context):
    assert context["response"].status_code == status


@then("the response is an empty list")
def response_is_empty(context):
    assert context["response"].json() == []


@then(parsers.parse("the recommendations contain an entry for steam_appid {appid:d}"))
def recs_contain_appid(appid, context):
    recs = context["response"].json()
    appids = [r["steam_appid"] for r in recs]
    assert appid in appids


@then(parsers.parse("the recommendation score is approximately {score:f}"))
def rec_score_approx(score, context):
    recs = context["response"].json()
    assert len(recs) > 0
    assert abs(recs[0]["score"] - score) < 0.01


@then("the recommendations are ordered by score descending")
def recs_ordered_desc(context):
    scores = [r["score"] for r in context["response"].json()]
    assert scores == sorted(scores, reverse=True)


@then(parsers.parse('the explanation text is "{text}"'))
def explanation_text_is(text, context):
    data = context["response"].json()
    assert data["explanation"] == text
