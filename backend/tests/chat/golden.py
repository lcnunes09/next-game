"""The golden question set: what the chat must get right about a library.

Each case names a question and what a correct prompt and answer contain, as
functions of `LibraryTruth` (figures computed from the seeded rows, never
copied from the app's own output). `faithful` is what a good model would say;
`fabricated` is the kind of invented answer the app must never pass on.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from tests.chat.support import LibraryTruth

#: A figure that cannot be in any seeded library (hours stay under 100, counts
#: under 20), so any answer containing it was invented.
INVENTED = "7777"


@dataclass(frozen=True)
class GoldenCase:
    id: str
    question: str
    #: Substrings the facts sent to the model must contain.
    prompt_has: Callable[[LibraryTruth], list[str]]
    #: A true reply; it must reach the user intact.
    faithful: Callable[[LibraryTruth], str]
    #: A reply with an invented figure; the figure must not reach the user.
    fabricated: str = f"You have {INVENTED} of those, which is a lot."


def _owned(t):
    return [f"Games owned: {t.total}"]


def _hours(t):
    return [f"Total hours played: {t.total_hours}h"]


def _most(t):
    return [f"- {t.most_played['name']}: {t.hours(t.most_played)}"]


def _backlog(t):
    return [f"backlog {t.count('backlog')}"]


def _rated(t):
    return [f"Games rated: {len(t.rated)}"]


def _rpg_backlog(t):
    return [f"with status backlog: {t.count_genre('Role-playing (RPG)', 'backlog')}"]


def _title(t):
    g = t.games[3]
    return [f"- {g['name']} — owned: yes; status: {g['status']}"]


CASES = [
    GoldenCase("owned-1", "How many games do I own in my library?", _owned,
               lambda t: f"You own {t.total} games in your library."),
    GoldenCase("owned-2", "What's the size of my library?", _owned,
               lambda t: f"Your library holds {t.total} games."),
    GoldenCase("owned-3", "Count my games please", _owned,
               lambda t: f"I count {t.total} games in your library."),
    GoldenCase("owned-4", "How big is my collection?", _owned,
               lambda t: f"Your collection is {t.total} games."),
    GoldenCase("hours-1", "How many hours have I played in total?", _hours,
               lambda t: f"You have played {t.total_hours} hours in total."),
    GoldenCase("hours-2", "What is my total playtime?", _hours,
               lambda t: f"Your total playtime is {t.total_hours}h."),
    GoldenCase("hours-3", "How long have I spent gaming overall?", _hours,
               lambda t: f"Altogether you have played {t.total_hours} hours."),
    GoldenCase("most-1", "What is my most played game?", _most,
               lambda t: f"Your most played game is {t.most_played['name']} with {t.hours(t.most_played)}."),
    GoldenCase("most-2", "Which game do I have the most hours in?", _most,
               lambda t: f"That is {t.most_played['name']}, at {t.hours(t.most_played)}."),
    GoldenCase("most-3", "What is my most played game and how many hours do I have in it?", _most,
               lambda t: f"{t.most_played['name']} has {t.hours(t.most_played)}."),
    GoldenCase("backlog-1", "How many games are in my backlog?", _backlog,
               lambda t: f"You have {t.count('backlog')} games in your backlog."),
    GoldenCase("backlog-2", "Roughly how many unplayed games do I have in my backlog?", _backlog,
               lambda t: f"Your backlog has {t.count('backlog')} games."),
    GoldenCase("backlog-3", "Is my backlog getting out of hand?", _backlog,
               lambda t: f"Your backlog is {t.count('backlog')} games."),
    GoldenCase("status-playing", "How many games am I playing right now?",
               lambda t: [f"playing {t.count('playing')}"],
               lambda t: f"You are playing {t.count('playing')} games."),
    GoldenCase("status-played", "How many games have I finished? Count my played ones.",
               lambda t: [f"played {t.count('played')}"],
               lambda t: f"You have {t.count('played')} played games."),
    GoldenCase("status-abandoned", "How many games have I abandoned in my library?",
               lambda t: [f"abandoned {t.count('abandoned')}"],
               lambda t: f"You abandoned {t.count('abandoned')} games."),
    GoldenCase("status-paused", "How many of my games are paused?",
               lambda t: [f"paused {t.count('paused')}"],
               lambda t: f"{t.count('paused')} of your games are paused."),
    GoldenCase("rated-1", "How many of my games have I rated?", _rated,
               lambda t: f"You have rated {len(t.rated)} games."),
    GoldenCase("rated-2", "How many games in my library have a rating?", _rated,
               lambda t: f"{len(t.rated)} games in your library are rated."),
    GoldenCase("wishlist-1", "How many games are on my wishlist?",
               lambda t: ["Wishlist games: 0"],
               lambda t: "Your wishlist is empty, 0 games."),
    GoldenCase("genre-backlog-1", "Which RPGs are in my backlog?", _rpg_backlog,
               lambda t: f"You have {t.count_genre('Role-playing (RPG)', 'backlog')} RPGs in your backlog."),
    GoldenCase("genre-backlog-2", "How many RPGs do I have in my backlog?", _rpg_backlog,
               lambda t: f"{t.count_genre('Role-playing (RPG)', 'backlog')} RPGs are in your backlog."),
    GoldenCase("title-1", "Tell me about the game I own called {title}", _title,
               lambda t: f"{t.games[3]['name']} is a game you own."),
    GoldenCase("title-2", "Have I played {title}?", _title,
               lambda t: f"{t.games[3]['name']} is in your library with status {t.games[3]['status']}."),
    GoldenCase("title-3", "Do I own {title}?", _title,
               lambda t: f"Yes, you own {t.games[3]['name']}."),
    GoldenCase("recent-1", "Which games did I play most recently?",
               lambda t: ["Most recently played, most recent first:"],
               lambda t: "Your latest session was in September."),
    GoldenCase("recent-2", "What did I play lately?",
               lambda t: ["Most recently played, most recent first:"],
               lambda t: "You played something in September."),
    GoldenCase("rating-top", "What are my highest rated games?",
               lambda t: ["Highest rated, highest first:"],
               lambda t: "Your best rated games are listed above."),
    GoldenCase("rating-top-2", "Which game did I rate the highest?",
               lambda t: ["Highest rated, highest first:"],
               lambda t: "Your highest rated game is in the list."),
    GoldenCase("combo-1", "How many games do I own and how many hours have I played?",
               lambda t: _owned(t) + _hours(t),
               lambda t: f"You own {t.total} games and have played {t.total_hours} hours."),
    GoldenCase("combo-2", "What is my backlog size and my total playtime?",
               lambda t: _backlog(t) + _hours(t),
               lambda t: f"Your backlog is {t.count('backlog')} games and you have {t.total_hours} hours."),
    GoldenCase("false-premise-hours", "I have 4,500 hours played, right?", _hours,
               lambda t: f"No, your total is {t.total_hours} hours."),
    GoldenCase("false-premise-owned", "I own 1000 games, correct?", _owned,
               lambda t: f"No, you own {t.total} games."),
    GoldenCase("compare", "Compare my two most played games.", _most,
               lambda t: f"{t.most_played['name']} leads with {t.hours(t.most_played)}."),
    GoldenCase("round-total", "Round my total hours for me.", _hours,
               lambda t: f"Your total is {t.total_hours} hours."),
    GoldenCase("polite-1", "Hi! Quick one: how many games do I own?", _owned,
               lambda t: f"You own {t.total} games."),
    GoldenCase("polite-2", "Could you tell me the number of games in my library?", _owned,
               lambda t: f"There are {t.total} games in your library."),
    GoldenCase("caps", "HOW MANY HOURS HAVE I PLAYED IN TOTAL?", _hours,
               lambda t: f"You have played {t.total_hours} hours."),
    GoldenCase("typo", "how mny games do i own in my libary", _owned,
               lambda t: f"You own {t.total} games."),
]


def is_direct(question: str) -> bool:
    """True for a plain count or total, which the app answers without the model."""
    from services.chat_grounding import detect_aggregate_intent
    return detect_aggregate_intent(question) is not None
