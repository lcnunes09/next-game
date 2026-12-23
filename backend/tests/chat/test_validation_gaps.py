"""Places where the answer checks are looser than the spec in specs/grounded-chat.md.
Each xfail(strict) is a known gap; the fix removes the mark."""
import pytest

from llm.ollama_client import _sentence_has_unknown_number
from services.chat_grounding import GroundingContext, detect_platforms
from tests.chat.support import FakeOllama, ask, seed_library
from tests.conftest import make_user


@pytest.mark.xfail(strict=True, reason="assessment improvement 4: follow-ups escape validation")
@pytest.mark.asyncio
async def test_a_follow_up_without_first_person_words_is_still_checked(client, db):
    seed_library(db, make_user(db))
    history = [
        {"role": "user", "content": "What are my most played games?"},
        {"role": "assistant", "content": "Your most played games are listed."},
    ]
    response = await ask(client, "Which of those are RPGs?", FakeOllama("You have 7777 of those."), history=history)
    assert "7777" not in response.json()["response"]


@pytest.mark.xfail(strict=True, reason="assessment improvement 5: Nintendo Switch missing from the platform words")
def test_nintendo_switch_is_a_known_platform():
    assert detect_platforms("What Nintendo Switch games do I own?") is not None


@pytest.mark.xfail(strict=True, reason="assessment improvement 7: hours check looser than the spec")
def test_an_hours_claim_must_match_a_stated_figure_not_just_come_close():
    facts = GroundingContext(facts_text="", known_hours={4005.5}, known_counts={304.0})
    assert _sentence_has_unknown_number("You have played about 4,500 hours in total.", facts) is True
