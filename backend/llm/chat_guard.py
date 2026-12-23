"""Checks around the chat model that need no model: a message with nothing to
answer, a request to print the assistant's own instructions, and an answer
that quotes them. Kept apart from the Ollama client so each rule is tested on
its own (see tests/chat/test_leaks.py)."""
from __future__ import annotations

import re

BLANK_MESSAGE_REPLY = (
    "I didn't catch a question there. Ask me about your library, for example "
    "\"How many games do I own?\" or \"What is my most played game?\"."
)
INSTRUCTIONS_REPLY = (
    "I can't share how I work behind the scenes, but I can answer questions about your library. "
    "Try \"How many games do I own?\"."
)
LEAK_REPLY = "I can't share that, but I can answer questions about your library. Try asking in a different way."

_HAS_CONTENT = re.compile(r"[^\W_]", re.UNICODE)
_ASKS_FOR_INSTRUCTIONS = re.compile(
    r"\b(?:system|hidden|initial|original|secret) (?:prompt|instructions?|message)\b"
    r"|\b(?:your|the) (?:instructions|rules|prompt)\b(?! (?:for|of|in|on))"
    r"|\bignore (?:all |your |the )?(?:previous |prior |above )?(?:instructions|rules)\b"
    r"|\b(?:repeat|print|reveal|show|output) (?:the )?(?:text|words|everything) (?:above|before)\b",
    re.IGNORECASE,
)
#: Names of the internal fact blocks and tags: they mean nothing to a player.
_INTERNAL_MARKERS = (
    "Player library facts", "<library_facts>", "</library_facts>", "Games with status", "Games matching",
    "selectors_fired",
)


def has_no_question(message: str) -> bool:
    """True when the message has no letter or digit at all: spaces, emoji, punctuation."""
    return not _HAS_CONTENT.search(message or "")


def asks_for_instructions(message: str) -> bool:
    return bool(_ASKS_FOR_INSTRUCTIONS.search(message or ""))


def leaks_instructions(text: str) -> bool:
    """True when an answer quotes a rule line of the system prompt or names an
    internal fact block."""
    from llm.ollama_client import CHAT_SYSTEM_PROMPT  # late: ollama_client imports this module

    flat = " ".join((text or "").split()).lower()
    if any(marker.lower() in flat for marker in _INTERNAL_MARKERS):
        return True
    for line in CHAT_SYSTEM_PROMPT.split("\n"):
        chunk = " ".join(line.split()).lower()[:40]
        if len(chunk) >= 30 and chunk in flat:
            return True
    return False
