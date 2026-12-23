"""Property tests for the answer validators: whatever text a model produces,
what comes out never carries a number the facts did not state."""
from hypothesis import given, strategies as st

from llm.ollama_client import (
    CHAT_HISTORY_MAX_CHARS,
    CHAT_HISTORY_MAX_TURNS,
    _check_chat_numbers,
    _sentence_has_unknown_number,
    _trim_history,
)
from services.chat_grounding import GroundingContext

GROUNDING = GroundingContext(
    facts_text="Games owned: 12\nTotal hours played: 40.5h",
    known_counts={12.0},
    known_hours={40.5},
    known_ratings={9.0},
    injected_names=["Hades II"],
    direct_answers=["Games owned: 12."],
    is_personal=True,
)

#: Sentences built from words and numerals, the shapes a model produces.
_pieces = st.one_of(
    st.sampled_from(["You", "own", "have", "played", "about", "games", "hours", "10/10", "12", "40.5h",
                     "3", "1,000", "2026", "two", "twenty", "225.7 hours", "Hades II", "7777"]),
    st.text(alphabet="abcdefghij .,!?0123456789", max_size=12),
)
_replies = st.lists(_pieces, min_size=0, max_size=25).map(" ".join)


@given(_replies)
def test_checked_text_never_holds_an_unknown_number(reply):
    checked, _ = _check_chat_numbers(reply, GROUNDING)
    assert checked.strip() != ""
    if checked != "\n".join(GROUNDING.direct_answers):
        for line in checked.split("\n"):
            assert not _sentence_has_unknown_number(line, GROUNDING) or line == ""


@given(_replies)
def test_checking_twice_changes_nothing(reply):
    once, _ = _check_chat_numbers(reply, GROUNDING)
    twice, _ = _check_chat_numbers(once, GROUNDING)
    assert once == twice


@given(st.lists(st.fixed_dictionaries({
    "role": st.sampled_from(["user", "assistant", "system", ""]),
    "content": st.one_of(st.none(), st.text(max_size=3000)),
}), max_size=12))
def test_history_trim_respects_both_caps(history):
    trimmed = _trim_history(history)
    assert len(trimmed) <= CHAT_HISTORY_MAX_TURNS
    assert sum(len(t["content"]) for t in trimmed) <= CHAT_HISTORY_MAX_CHARS
    assert all(t["role"] in ("user", "assistant") and t["content"] for t in trimmed)
