"""The glossary over HTTP (specs/chat-visible-grounding.md, L2 part c): list with
options, add, delete, and the suggestion the chat offers for a word it did not
recognise."""
import pytest

from models import ChatGlossaryEntry
from services import chat_learning
from tests.chat.support import FakeOllama, ask
from tests.conftest import make_game, make_user, make_user_game

pytestmark = pytest.mark.asyncio


@pytest.fixture
def user(db):
    u = make_user(db)
    for appid, name, genres in [(1, "Hades", ["Roguelike", "Card Battler"]), (2, "Stray", ["Adventure"])]:
        make_user_game(db, u, make_game(db, steam_appid=appid, name=name, genres=genres), playtime_minutes=60, status="played")
    return u


async def test_the_list_comes_with_the_choices_the_form_needs(client, user):
    body = (await client.get("/api/llm/chat/glossary")).json()
    assert body["entries"] == []
    assert "card battler" in body["options"]["genres"]
    assert set(body["options"]["statuses"]) == {"backlog", "played", "playing", "paused", "abandoned"}
    assert "xbox" in body["options"]["platforms"]
    assert body["enabled"] is True


async def test_adding_and_listing_an_entry(client, user):
    r = await client.post("/api/llm/chat/glossary", json={"phrase": "deck builders", "kind": "genre", "target": "card battler"})
    assert r.status_code == 201
    entries = (await client.get("/api/llm/chat/glossary")).json()["entries"]
    assert [(e["phrase"], e["kind"], e["target_label"], e["state"]) for e in entries] == [("deck builders", "genre", "card battler", "ok")]


async def test_a_refused_entry_says_why(client, user):
    r = await client.post("/api/llm/chat/glossary", json={"phrase": "backlog", "kind": "status", "target": "paused"})
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "built_in"
    assert "already means" in r.json()["detail"]["message"]


async def test_a_nickname_for_a_game(client, db, user):
    from models import Game
    hades = db.query(Game).filter_by(name="Hades").one()
    r = await client.post("/api/llm/chat/glossary", json={"phrase": "comfort pick", "kind": "game", "game_id": hades.id})
    assert r.status_code == 201


async def test_deleting_an_entry_only_deletes_your_own(client, db, user):
    other = make_user(db, steam_id="76561198000000010", name="Other")
    theirs = ChatGlossaryEntry(user_id=other.id, phrase="binned", kind="status", target="abandoned")
    db.add(theirs)
    db.commit()
    assert (await client.delete(f"/api/llm/chat/glossary/{theirs.id}")).status_code == 404
    mine = (await client.post("/api/llm/chat/glossary", json={"phrase": "binned too", "kind": "status", "target": "abandoned"})).json()
    assert (await client.delete(f"/api/llm/chat/glossary/{mine['id']}")).status_code == 204
    assert db.query(ChatGlossaryEntry).count() == 1


async def test_nothing_is_saved_while_learning_is_off(client, db, user):
    chat_learning.set_enabled(db, user, False)
    r = await client.post("/api/llm/chat/glossary", json={"phrase": "binned", "kind": "status", "target": "abandoned"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "learning_off"
    assert (await client.get("/api/llm/chat/glossary")).json()["enabled"] is False


async def test_an_unrecognised_word_comes_back_as_a_suggestion(client, user):
    r = await ask(client, "which of my deckbuilder games have I finished?", FakeOllama("none"))
    assert r.json()["suggest_word"] == "deckbuilder"


async def test_no_suggestion_when_the_word_is_known_or_learning_is_off(client, db, user):
    r = await ask(client, "which of my roguelike games have I finished?", FakeOllama("ok"))
    assert r.json()["suggest_word"] is None
    chat_learning.set_enabled(db, user, False)
    r = await ask(client, "which of my deckbuilder games have I finished?", FakeOllama("none"))
    assert r.json()["suggest_word"] is None


async def test_a_word_already_in_the_glossary_is_not_suggested_again(client, db, user):
    await client.post("/api/llm/chat/glossary", json={"phrase": "deckbuilder", "kind": "genre", "target": "card battler"})
    r = await ask(client, "which of my deckbuilder games have I finished?", FakeOllama("ok"))
    assert r.json()["suggest_word"] is None


async def test_only_words_that_could_be_saved_are_suggested(db, user):
    from api.llm_router import _suggestion
    assert _suggestion(db, user, "deckbuilder") == "deckbuilder"
    assert _suggestion(db, user, "4-") is None
    assert _suggestion(db, user, "x-") is None
    assert _suggestion(db, user, "a" * 41) is None
