"""Shared pieces for the chat test harness (see docs/chat-testing.md).

Nothing here talks to a real model. `FakeOllama` stands in for the Ollama
client so a test can script exactly what the "model" says, how it fails and
how slow it is, then look at what the app actually sent it. `seed_library`
builds a library whose true figures are computed here, independently of the
app, so a test checks the app against the data and not against its own text.
"""
from __future__ import annotations

import random
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable, Optional, Union
from unittest.mock import patch

from tests.conftest import make_game, make_user_game

#: Rough characters per token for English text with names and digits. A
#: deliberately low figure, so the estimate errs towards "too big".
CHARS_PER_TOKEN = 3.0

_ADJECTIVES = [
    "Crimson", "Silent", "Hollow", "Golden", "Frozen", "Neon", "Lost", "Iron", "Velvet", "Wild",
    "Ancient", "Burning", "Hidden", "Broken", "Gentle", "Rusty", "Starlit", "Bitter", "Quiet", "Savage",
]
_NOUNS = [
    "Harbor", "Citadel", "Orchard", "Frontier", "Lantern", "Marsh", "Vault", "Meadow", "Bastion", "Tundra",
    "Canyon", "Reef", "Outpost", "Garden", "Fortress", "Valley", "Archive", "Summit", "Depot", "Grove",
]


def game_name(i: int) -> str:
    """A unique, digit-free title for game `i` (400 distinct names), so name
    matching is never decided by a number inside the title."""
    return f"{_ADJECTIVES[i % 20]} {_NOUNS[(i // 20 + i) % 20]}"


GENRES = ["Role-playing (RPG)", "Adventure", "Action", "Strategy", "Puzzle", "Shooter"]
#: Status for game i is chosen from this cycle, so every status is present.
STATUSES = ["backlog", "playing", "played", "paused", "abandoned", "backlog"]


@dataclass
class LibraryTruth:
    """The real figures of a seeded library, computed from the spec list."""
    games: list[dict] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.games)

    @property
    def total_hours(self) -> float:
        return round(sum(g["minutes"] for g in self.games) / 60, 1)

    def count(self, status: str) -> int:
        return sum(1 for g in self.games if g["status"] == status)

    def count_genre(self, genre: str, status: Optional[str] = None) -> int:
        return sum(
            1 for g in self.games
            if genre in g["genres"] and (status is None or g["status"] == status)
        )

    @property
    def most_played(self) -> dict:
        return max(self.games, key=lambda g: g["minutes"])

    @property
    def rated(self) -> list[dict]:
        return [g for g in self.games if g["rating"] is not None]

    def hours(self, game: dict) -> str:
        return f"{round(game['minutes'] / 60, 1)}h"


def seed_library(db, user, n: int = 12, seed: int = 7) -> LibraryTruth:
    """`n` games with a spread of statuses, hours, ratings and genres. The
    same `seed` always gives the same library. Every minute count is unique
    so "most played" has one right answer."""
    rng = random.Random(seed)
    truth = LibraryTruth()
    base = datetime(2026, 9, 1)
    # Unique minute counts, drawn up front so no two games tie.
    unique_minutes = rng.sample(range(60, 6000), n)
    for i in range(n):
        status = STATUSES[i % len(STATUSES)]
        minutes = 0 if status == "backlog" else unique_minutes[i]
        rating = rng.randrange(5, 11) if status in ("played", "playing") and i % 2 == 0 else None
        genres = [GENRES[i % len(GENRES)]]
        last_played = base + timedelta(days=i) if minutes else None
        spec = {
            "name": game_name(i),
            "minutes": minutes, "status": status, "rating": rating,
            "genres": genres, "last_played": last_played,
        }
        game = make_game(db, steam_appid=9000 + i, name=spec["name"], genres=genres)
        make_user_game(
            db, user, game, playtime_minutes=minutes, status=status,
            personal_rating=rating, last_played=last_played,
        )
        truth.games.append(spec)
    return truth


class FakeOllama:
    """A scripted stand-in for the Ollama client.

    `reply` is a string, a list of strings (one per call, the last repeated)
    or a function of the messages sent. `error` makes every call raise.
    `simulated_seconds` is recorded and never slept, so a "slow model" test
    stays fast; `delay` is how a test with a real clock would sleep instead.
    """

    def __init__(
        self,
        reply: Union[str, list[str], Callable[[list], str]] = "Fine.",
        *,
        error: Optional[BaseException] = None,
        done_reason: str = "stop",
        simulated_seconds: float = 0.0,
    ):
        self.reply = reply
        self.error = error
        self.done_reason = done_reason
        self.simulated_seconds = simulated_seconds
        self.calls: list[dict] = []

    def chat(self, *, model, messages, options=None, **kwargs):
        self.calls.append({"model": model, "messages": messages, "options": options or {}})
        if self.error is not None:
            raise self.error
        if callable(self.reply):
            content = self.reply(messages)
        elif isinstance(self.reply, list):
            content = self.reply[min(len(self.calls), len(self.reply)) - 1]
        else:
            content = self.reply
        return {"message": {"content": content}, "done_reason": self.done_reason}

    # What the app sent, for assertions.
    @property
    def last_messages(self) -> list[dict]:
        return self.calls[-1]["messages"]

    @property
    def last_user_content(self) -> str:
        return self.last_messages[-1]["content"]


@contextmanager
def model_stub(fake):
    """Route the app's Ollama calls to `fake`."""
    with patch("llm.ollama_client._get_client", return_value=fake), \
         patch("llm.ollama_client._resolve_model", return_value="test-model"):
        yield fake


async def ask(client, message: str, fake: FakeOllama, *, history=None, context_game_ids=None, thread_id=None):
    """POST one chat message with the model stubbed; returns the HTTP response."""
    body: dict = {"message": message}
    if history is not None:
        body["history"] = history
    if context_game_ids is not None:
        body["context_game_ids"] = context_game_ids
    if thread_id is not None:
        body["thread_id"] = thread_id
    with model_stub(fake):
        return await client.post("/api/llm/chat", json=body)


#: A thread where the player already said where they play and what they want,
#: so a gift question needs no clarifying question (services/chat_questions).
#: Tests about the picks themselves start from it.
ALREADY_SAID = [
    {"role": "user", "content": "I play on PC and I want more of the same kind of games"},
    {"role": "assistant", "content": "Got it."},
]


#: A thread where the "what are you in the mood for" question was already
#: asked and answered, so a plain "what should I play" goes straight to the
#: model. Tests about the recommendation itself start from it.
PLAY_ASKED = [
    {"role": "user", "content": "What should I play next?"},
    {"role": "assistant", "content": "Before I pick, one quick question so the pick fits you:\n1. What are you in the mood for?"},
    {"role": "user", "content": "just pick"},
    {"role": "assistant", "content": "Here is one idea."},
]


def estimate_tokens(messages: list[dict]) -> int:
    """A pessimistic token count for a whole chat request."""
    chars = sum(len(m["content"]) for m in messages)
    return int(chars / CHARS_PER_TOKEN) + 4 * len(messages)
