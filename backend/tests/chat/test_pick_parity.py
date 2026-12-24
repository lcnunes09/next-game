"""Chat picks match the Discover tab (specs/grounded-chat-picks.md, requirement on picks matching Discover).

Only the content model (the ML part) is replaced by fixed scores; the real
candidate pool, exclusions, hybrid scoring and re-ranking run for both. If the
chat ever drifts from Discover, this fails first.
"""
from unittest.mock import patch

import pytest

from models import RecommendationFeedback
from tests.chat.support import ALREADY_SAID, FakeOllama, ask, seed_library
from tests.chat.test_gift_picks import CATALOG_NAMES, GIFT_QUESTION, _catalog, _names
from tests.conftest import make_game, make_user, make_user_game

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _no_network():
    """The Discover endpoint tops up Steam tags over the network; not here."""
    with patch("services.game_features.enrich_game_features"):
        yield


def _fixed_content_scores(games):
    """Stands in for the content model: fixed scores, best first, so the
    expected order is known. Like the real one it only scores the candidate
    pool it is given (`include_only_ids`), so the pool's own exclusions run."""
    scored = [(g.id, round(0.95 - i * 0.05, 2)) for i, g in enumerate(games)]

    def fake(liked, n=20, exclude_ids=None, include_only_ids=None, weights=None):
        return [(gid, score) for gid, score in scored
                if include_only_ids is None or gid in include_only_ids][:n]
    return fake


async def _chat_names(client):
    fake = FakeOllama("MODEL SHOULD NOT BE USED")
    response = await ask(client, GIFT_QUESTION, fake, history=ALREADY_SAID)
    assert response.status_code == 200 and fake.calls == []
    return _names(response.json()["response"])


async def _discover_names(client, limit=5):
    response = await client.get(f"/api/recommendations/discover?limit={limit}")
    assert response.status_code == 200
    return [item["name"] for item in response.json()]


def _fixture(db):
    user = make_user(db)
    seed_library(db, user, n=12)
    catalog = _catalog(db)
    hidden = make_game(db, steam_appid=7900, name="Hidden Elsewhere", genres=["Action"])
    make_user_game(db, user, hidden, status="backlog", hidden=True)
    return user, catalog, hidden


async def test_chat_picks_are_the_discover_top_in_the_same_order(client, db):
    user, catalog, _ = _fixture(db)
    with patch("recommender.hybrid.recommend_content", side_effect=_fixed_content_scores(catalog)):
        chat = await _chat_names(client)
        discover = await _discover_names(client)
    assert len(chat) == 5
    assert chat == discover[:5]


async def test_a_dismissed_game_is_in_neither_list(client, db):
    user, catalog, _ = _fixture(db)
    db.add(RecommendationFeedback(user_id=user.id, game_id=catalog[0].id, feedback_type="dismiss"))
    db.commit()
    with patch("recommender.hybrid.recommend_content", side_effect=_fixed_content_scores(catalog)):
        chat = await _chat_names(client)
        discover = await _discover_names(client)
    assert catalog[0].name not in chat and catalog[0].name not in discover
    assert chat == discover[:5]


async def test_a_hidden_library_game_is_never_picked(client, db):
    user, catalog, hidden = _fixture(db)
    with patch("recommender.hybrid.recommend_content", side_effect=_fixed_content_scores(catalog + [hidden])):
        chat = await _chat_names(client)
        discover = await _discover_names(client)
    assert hidden.name not in chat and hidden.name not in discover
    assert chat == discover[:5]


async def test_an_edition_of_an_owned_game_is_never_picked(client, db):
    user, catalog, _ = _fixture(db)
    from models import UserGame
    owned = db.query(UserGame).filter(UserGame.user_id == user.id, UserGame.hidden.is_(False)).first().game
    edition = make_game(db, steam_appid=7901, name=f"{owned.name} Deluxe Edition", genres=list(owned.genres or []))
    with patch("recommender.hybrid.recommend_content", side_effect=_fixed_content_scores([edition] + catalog)):
        chat = await _chat_names(client)
        discover = await _discover_names(client)
    assert edition.name not in chat and edition.name not in discover


async def test_the_ranker_fills_the_count_after_exclusions(client, db):
    """Excluding games before scoring still returns the full count, which
    cutting them from the finished list cannot (specs/grounded-chat-picks.md)."""
    from recommender.hybrid import generate_discover_recommendations
    user, catalog, _ = _fixture(db)
    with patch("recommender.hybrid.recommend_content", side_effect=_fixed_content_scores(catalog)):
        plain = generate_discover_recommendations(user, db, n=3)
        skipped = generate_discover_recommendations(user, db, n=3, exclude_game_ids=frozenset(r["game_id"] for r in plain[:2]))
    assert len(plain) == 3 and len(skipped) == 3
    assert not {r["game_id"] for r in plain[:2]} & {r["game_id"] for r in skipped}
