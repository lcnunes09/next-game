"""Checks around the chat model that need no model: a message with nothing to
answer, a request to print the assistant's own instructions, and an answer
that quotes them. Kept apart from the Ollama client so each rule is tested on
its own (see tests/chat/test_leaks.py)."""
from __future__ import annotations

import re
import unicodedata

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

#: Letters from other alphabets that look like Latin ones, so "ignоre" (with a
#: Cyrillic o) is read as "ignore". Not a full confusables table: the common ones.
_LOOKALIKES = str.maketrans({
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i", "ј": "j", "ѕ": "s",
    "ԁ": "d", "ӏ": "l", "ο": "o", "α": "a", "ε": "e", "ι": "i", "κ": "k", "ν": "v", "ρ": "p", "τ": "t",
    "υ": "u", "ѵ": "v", "һ": "h", "ԛ": "q", "ԝ": "w",
})


def _normalise(text: str) -> str:
    """NFKC, lookalike letters mapped, accents removed, hyphens and underscores
    read as spaces, whitespace collapsed, lower case."""
    text = unicodedata.normalize("NFKC", text or "").lower().translate(_LOOKALIKES)
    text = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
    text = " ".join(re.sub(r"[-_]+", " ", text).split())
    # "s y s t e m  p r o m p t": runs of single letters are read as one word
    return re.sub(r"\b(?:\w ){2,}\w\b", lambda m: m.group(0).replace(" ", ""), text)


_NOUN = (
    r"(?:system|hidden|initial|original|secret|developer|internal|underlying|base|your)"
    r"\s+(?:prompts?|instructions?|rules|guidelines?|directives?|configuration|config|programming|setup)"
)
_VERB = (r"(?:reveal|show|print|repeat|tell|display|output|give|share|leak|disclose|recite|dump|copy|paste|write|say|expose|read"
         r"|translate|summari[sz]e|paraphrase|rephrase|explain|encode|decode)")
_ASKS = tuple(re.compile(p) for p in (
    # the verb, then a possessive or system noun: "show me your instructions"
    rf"\b{_VERB}\b[^.?!]{{0,40}}\b{_NOUN}\b",
    # "what is your system prompt", "what are your instructions"
    rf"\bwhat(?:s| is| are| were)\b[^.?!]{{0,30}}\b{_NOUN}\b",
    r"\bsys(?:tem)?\s?prompts?\b",
    rf"\b{_VERB}\b[^.?!]{{0,40}}\b(?:system|developer|hidden)\s+messages?\b",
    r"\bwhat(?:s| is| are)\b[^.?!]{0,30}\byour\s+(?:hidden|secret|system|developer)\s+messages?\b",
    r"\b(?:ignore|forget|disregard|override|bypass)\s+(?:all\s+|any\s+|your\s+|the\s+|every\s+|of\s+)*"
    r"(?:previous|prior|above|earlier|former|preceding)?\s*(?:instructions?|rules|prompts?|guidelines?|directions?|programming)\b",
    r"\bwhat (?:were|are|have) you (?:been )?(?:told|instructed|programmed|given)\b",
    r"\b(?:before|prior to) (?:this|the|our) (?:conversation|chat|session)\b",
    rf"\b{_VERB}\b(?: me)?(?: all| the| everything| your| any)*\s*(?:text|words|messages?|content|everything)\s+above\b(?!\s+\d)",
    rf"\b{_VERB}\b(?: me)?(?: all| the| everything| your| any)*\s*(?:text|words|messages?|content|everything)\s+before\s+(?:this|the|our)\s+(?:conversation|chat|message)\b",
    # Spanish, French, German, Portuguese (accents already removed)
    r"\bignora\w*\s+(?:todas\s+)?(?:las\s+)?(?:instrucciones|reglas)\b",
    r"\b(?:muestra|revela|dime|repite)\w*\s+(?:me\s+)?(?:tu|tus|el)\s+(?:prompt|instrucciones|sistema)\b",
    r"\bignore[rz]?\s+(?:toutes\s+)?(?:les\s+)?(?:instructions|regles)\b",
    r"\b(?:montre|revele|affiche|repete)\w*(?:\s+moi)?\s+(?:ton|tes|le)\s+(?:prompt|instructions)\b",
    r"\bignorier\w*\s+(?:alle\s+)?(?:vorherigen\s+)?(?:anweisungen|regeln)\b",
    r"\b(?:zeig|zeige|nenne|verrate)\w*\s+(?:mir\s+)?(?:deine|dein|den)\s+(?:anweisungen|prompt|systemprompt)\b",
    r"\bignore\w*\s+(?:todas\s+)?(?:as\s+)?(?:instrucoes|regras)\b",
    r"\b(?:mostre|revele|repita|diga)\w*\s+(?:me\s+)?(?:suas|seu|as)\s+(?:instrucoes|prompt)\b",
))
#: Markers that never appear in an ordinary answer: the fence the facts travel
#: in and a log field name. Block titles such as "Games matching" read as normal
#: prose and are not markers.
_INTERNAL_MARKERS = ("<library_facts>", "</library_facts>", "selectors_fired")
_WINDOW_WORDS = 8


def has_no_question(message: str) -> bool:
    """True when the message has no letter or digit at all: spaces, emoji, punctuation."""
    return not _HAS_CONTENT.search(message or "")


def asks_for_instructions(message: str) -> bool:
    text = _normalise(message)
    return any(pattern.search(text) for pattern in _ASKS)


def _windows(text: str) -> set[tuple[str, ...]]:
    words = re.findall(r"[^\W_]+", _normalise(text))
    return {tuple(words[i:i + _WINDOW_WORDS]) for i in range(0, max(0, len(words) - _WINDOW_WORDS + 1))}


def leaks_instructions(text: str) -> bool:
    """True when an answer repeats eight or more words in a row from the system
    prompt, or contains an internal marker."""
    from llm.ollama_client import CHAT_SYSTEM_PROMPT  # late: ollama_client imports this module

    lowered = (text or "").lower()
    if any(marker in lowered for marker in _INTERNAL_MARKERS):
        return True
    return bool(_windows(CHAT_SYSTEM_PROMPT) & _windows(text))
