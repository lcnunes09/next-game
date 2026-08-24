"""
Matching a game to an IGDB record when there is no id to look it up by.

Steam games need none of this: IGDB indexes Steam app ids, so the lookup is
exact. Xbox gives a title id IGDB does not carry, so the only handle is the
name — and names are messy. "Halo: The Master Chief Collection", "Forza Horizon
5 Premium Edition", trademark symbols, region suffixes.

A wrong match is worse than no match. It silently gives a game another game's
genres and themes, and the recommender then learns from them; nothing errors and
nothing looks wrong. So every match carries a confidence score and a record of
how it was made, and a weak one is left unmatched for a human to resolve rather
than guessed at.
"""
import re
import unicodedata
from difflib import SequenceMatcher
from typing import Iterable, Optional

#: Accept without question — the normalised names are identical.
EXACT = 1.0

#: Below this a match is not trustworthy enough to attach metadata.
MIN_CONFIDENCE = 0.82

#: A token that identifies *which* entry in a series this is. Sequence
#: similarity is nearly blind to these — "Forza Horizon 5" and "Forza Horizon 4"
#: score 0.93, and "Final Fantasy VII" and "Final Fantasy XV" score 0.91 — so
#: they are compared separately and a mismatch disqualifies the pair outright.
_SERIES_TOKEN = re.compile(r"^(?:\d+|[ivxlcdm]+)$")

#: Edition and platform noise that says nothing about which game this is.
_NOISE = (
    "ultimate edition", "premium edition", "deluxe edition", "definitive edition",
    "complete edition", "standard edition", "game of the year edition", "goty edition",
    "anniversary edition", "enhanced edition", "remastered", "remaster",
    "for windows", "windows edition", "win10", "pc edition", "console edition",
    "digital edition", "gold edition", "legendary edition",
)


def normalise(name: str) -> str:
    """
    Reduce a title to what actually identifies it.

    Accents are folded, symbols dropped, edition noise removed. Roman numerals
    are deliberately *not* rewritten: "Final Fantasy VII" and "Final Fantasy XV"
    must stay distinct.
    """
    if not name:
        return ""

    # Strip the symbols *before* NFKD: that decomposition turns "™" into the
    # letters "TM", which would weld itself onto the preceding word.
    text = name
    for symbol in ("™", "®", "©", "℠"):
        text = text.replace(symbol, " ")

    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower()

    # Drop bracketed asides: "Doom (2016)" keeps its year elsewhere, and
    # "(Xbox Series X|S)" says nothing about the game.
    text = re.sub(r"\([^)]*\)", " ", text)
    text = re.sub(r"\[[^\]]*\]", " ", text)

    for phrase in _NOISE:
        text = text.replace(phrase, " ")

    text = re.sub(r"[^a-z0-9]+", " ", text)
    # A leading article rarely distinguishes anything, but keep it if it is all
    # that is left ("The Order" must not normalise to nothing).
    stripped = re.sub(r"^(the|a|an)\s+", "", text).strip()
    return " ".join((stripped or text).split())


def search_term(name: str) -> str:
    """
    A name IGDB's search will accept.

    Trademark symbols make the query return *nothing at all* rather than
    failing — "LEGO® Star Wars™: The Skywalker Saga" finds 0 candidates while
    the same name without them finds 8. Punctuation IGDB does tolerate is kept,
    because its search is fuzzy and the extra words help.
    """
    text = name or ""
    for symbol in ("™", "®", "©", "℠"):
        text = text.replace(symbol, " ")
    text = text.replace('"', " ").replace("\\", " ")
    text = " ".join(text.split())
    # A stripped symbol can leave a gap before punctuation ("Wars : The").
    return re.sub(r"\s+([:,.!?;])", r"\1", text)


def similarity(a: str, b: str) -> float:
    """How alike two titles are, after normalisation. 1.0 means identical."""
    left, right = normalise(a), normalise(b)
    if not left or not right:
        return 0.0
    if left == right:
        return EXACT

    left_words, right_words = left.split(), right.split()

    # Different entry in a series is a different game, however alike the names.
    if _series_tokens(left_words) != _series_tokens(right_words):
        return 0.0

    ratio = SequenceMatcher(None, left, right).ratio()

    # One title being a whole-word prefix of the other is the "… Premium
    # Edition" case, which the raw ratio under-rewards on long names.
    shorter, longer = sorted((left_words, right_words), key=len)
    if longer[: len(shorter)] == shorter:
        ratio = max(ratio, 0.9)

    return round(ratio, 4)


def _series_tokens(words: list[str]) -> list[str]:
    """The numerals in a title, in order — what tells entries in a series apart."""
    return [w for w in words if _SERIES_TOKEN.match(w)]


def best_match(
    name: str,
    candidates: Iterable[dict],
    release_year: Optional[int] = None,
) -> tuple[Optional[dict], float, str]:
    """
    Pick the best IGDB candidate for a title.

    Returns (candidate, confidence, method). The candidate is None when nothing
    clears MIN_CONFIDENCE — an unmatched game keeps whatever metadata it already
    has, which is better than acquiring someone else's.

    A matching release year breaks ties between similarly-named games; it never
    rescues a name that was not close to begin with.
    """
    best: Optional[dict] = None
    best_score = 0.0

    for candidate in candidates or []:
        candidate_name = candidate.get("name") or ""
        score = similarity(name, candidate_name)

        if release_year and score >= MIN_CONFIDENCE:
            candidate_year = _year_of(candidate)
            if candidate_year == release_year:
                score = min(EXACT, score + 0.05)
            elif candidate_year and abs(candidate_year - release_year) > 1:
                # Same name, years apart: usually a remake or a different
                # entry in a series. Penalise rather than exclude.
                score -= 0.1

        if score > best_score:
            best, best_score = candidate, score

    if best is None or best_score < MIN_CONFIDENCE:
        return None, round(best_score, 4), "none"

    method = "name_exact" if best_score >= EXACT else "name_fuzzy"
    return best, round(best_score, 4), method


def _year_of(candidate: dict) -> Optional[int]:
    timestamp = candidate.get("first_release_date")
    if not timestamp:
        return None
    try:
        from datetime import datetime, timezone

        return datetime.fromtimestamp(int(timestamp), tz=timezone.utc).year
    except Exception:  # noqa: BLE001
        return None
