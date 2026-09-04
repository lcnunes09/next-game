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
#:
#: "remastered"/"remaster" are deliberately NOT here, unlike the edition
#: words below — those really are just a cosmetic SKU label IGDB folds into
#: one entry either way, so stripping them (plus the whole-word-prefix bonus
#: in similarity() below) is enough to match "Foo Ultimate Edition" to
#: IGDB's plain "Foo". A remaster is different often enough to matter: IGDB
#: sometimes catalogs it as its own distinct entry (confirmed live —
#: "Mystic Pillars: Remastered", igdb id 291150, is a separate entry from
#: base "Mystic Pillars", id 127589, linked only via parent_game). Stripping
#: "remastered" made both the query and that exact-named candidate collapse
#: to the identical normalised string "mystic pillars" — the same as the
#: base game's own name — so similarity() short-circuited to an EXACT tie
#: between the two, and best_match() silently picked whichever IGDB
#: happened to list first. A title that legitimately has no dedicated
#: remaster entry on IGDB still matches fine via the prefix-bonus rule
#: without needing this stripped — confirmed against three real owned
#: "... Remastered" titles that were already correctly matched.
_NOISE = (
    "ultimate edition", "premium edition", "deluxe edition", "definitive edition",
    "complete edition", "standard edition", "game of the year edition", "goty edition",
    "anniversary edition", "enhanced edition",
    "for windows", "windows edition", "win10", "pc edition", "console edition",
    "digital edition", "gold edition", "legendary edition",
    # PSN lists a game's trophy list as its own catalog entry under a
    # decorated name — "Risk of Rain 2 Trophy Set" for "Risk of Rain 2",
    # confirmed on a real account. It's a PSN store-listing artifact, not
    # part of the game's name, the same category as "Premium Edition".
    "trophy set", "trophy pack",
    # Xbox's catalog decorates listings the same way PSN does — confirmed
    # against 145 real Xbox/PC titles stuck with no IGDB match, almost all
    # of them one of these markers rather than an actually-obscure game.
    "cross-gen bundle", "cross-gen edition", "digital version",
    "game preview", "windows version", "windows",
    # Same failure mode, confirmed live: "Assassin's Creed Freedom Cry -
    # Standalone" (the DLC sold on its own, as opposed to bundled with the
    # base game) returned zero IGDB search candidates with the word present,
    # one without it — "standalone" is a store-listing distinction, not
    # part of the game's actual name.
    "standalone",
)

#: A single platform name, matched as its own word so "pc" never eats part of
#: a longer word.
_PLATFORM_TOKEN = (
    r"(?:ps[345]|playstation ?[345]?"
    r"|xbox(?: ?(?:one|360|series ?[xs]|series ?x\|s))?"
    r"|nintendo ?switch|pc)"
)

#: A cross-buy suffix PSN attaches to some titles — "It Takes Two  PS4™ & PS5™"
#: — confirmed on a real account to make IGDB's search return *zero*
#: candidates rather than fuzzy-ignoring it, the same failure mode trademark
#: symbols caused. Anchored to the *end* of the string on purpose: "PC
#: Building Simulator" must not lose its leading "PC" to this.
_PLATFORM_SUFFIX = re.compile(
    rf"\s*\(?\b{_PLATFORM_TOKEN}\b(?:\s*[&/,+]\s*\b{_PLATFORM_TOKEN}\b)*\)?\s*$",
    re.IGNORECASE,
)


def normalise(name: str) -> str:
    """
    Reduce a title to what actually identifies it.

    Accents are folded, symbols dropped, edition noise removed. Roman numerals
    are deliberately *not* rewritten here: "Final Fantasy VII" and "Final
    Fantasy XV" must stay distinct titles, not collapse into the same string.
    (Their *series numbers* are still compared for equality separately, in
    `_series_tokens` below — that's what lets "Assassin's Creed 2" match
    "Assassin's Creed II" while still keeping VII and XV apart.)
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
    text = _PLATFORM_SUFFIX.sub(" ", text)

    for phrase in _NOISE:
        text = text.replace(phrase, " ")

    text = re.sub(r"[^a-z0-9]+", " ", text)
    # A leading article rarely distinguishes anything, but keep it if it is all
    # that is left ("The Order" must not normalise to nothing).
    stripped = re.sub(r"^(the|a|an)\s+", "", text).strip()
    return " ".join((stripped or text).split())


#: Curly quotes and en/em dashes a storefront uses that break a fuzzy title
#: search the same all-or-nothing way the symbols below do — confirmed live
#: for HowLongToBeat (the other consumer of this function): "... Elusive Age
#: – Definitive Edition" (en dash) finds 0 results, while the same string
#: with a plain hyphen finds a confident match. Mapped to their ASCII
#: equivalents rather than stripped, since the punctuation is still
#: meaningful to a human reader — the search engine just can't parse the
#: Unicode form.
_UNICODE_PUNCTUATION = (
    ("–", "-"), ("—", "-"),  # en dash, em dash
    ("‘", "'"), ("’", "'"),  # curly single quotes
    ("“", '"'), ("”", '"'),  # curly double quotes
    ("…", "..."),  # ellipsis
)


def search_term(name: str) -> str:
    """
    A name a fuzzy title search — IGDB, and HowLongToBeat via
    api/hltb.py — will accept.

    Trademark symbols make the query return *nothing at all* rather than
    failing — "LEGO® Star Wars™: The Skywalker Saga" finds 0 candidates while
    the same name without them finds 8. The same is true of edition/bundle
    noise and bracketed asides: "Avowed Standard Edition" finds 0 candidates
    while "Avowed" finds 2, and "Descenders Next (Game Preview)" finds 0
    while "Descenders Next" finds 1 — confirmed live against 145 real
    Xbox/PC library titles stuck with no IGDB match, almost all of them one
    of these store-listing decorations. `normalise()` already knew to strip
    this noise for scoring; it just never reached the query text itself, so
    IGDB's search never got the chance to find the real game at all.
    Punctuation IGDB does tolerate is kept, because its search is fuzzy and
    the extra words help.

    A noise phrase or platform suffix stripped from here can leave a
    dangling separator behind ("Call of Duty: Black Ops 6 - Cross-Gen
    Bundle" -> "... 6 -") — left in on purpose: IGDB's search tolerates it
    fine (see the tests below), and HLTB's caller trims it separately
    because HLTB's does not (see api/hltb.py's own trim, and its docstring
    for why: a trailing dash biased HLTB's fuzzy ranking toward an unrelated
    DLC listing over the actual base game).
    """
    text = name or ""
    for unicode_char, ascii_char in _UNICODE_PUNCTUATION:
        text = text.replace(unicode_char, ascii_char)
    for symbol in ("™", "®", "©", "℠"):
        text = text.replace(symbol, " ")
    text = text.replace('"', " ").replace("\\", " ")
    text = re.sub(r"\([^)]*\)", " ", text)
    text = re.sub(r"\[[^\]]*\]", " ", text)
    text = _PLATFORM_SUFFIX.sub(" ", text)
    for phrase in _NOISE:
        text = re.sub(re.escape(phrase), " ", text, flags=re.IGNORECASE)
    text = " ".join(text.split())
    if not text:
        # Stripped down to nothing — safer to search the original name than
        # send IGDB an empty query.
        return " ".join((name or "").split())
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


_ROMAN_VALUES = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}


def _roman_to_int(token: str) -> Optional[int]:
    """Best-effort roman-numeral value, or None if `token` isn't one.

    Not strict about malformed forms (IIII, VX, ...) — a catalog title is
    either a real roman numeral or, per the module docstring, this whole
    token class already accepts some accidental all-ivxlcdm words, so the
    conversion just needs to not crash on those, not police them.
    """
    total = 0
    prev = 0
    for ch in reversed(token):
        value = _ROMAN_VALUES.get(ch)
        if value is None:
            return None
        total += value if value >= prev else -value
        prev = max(prev, value)
    return total or None


def _series_tokens(words: list[str]) -> list[str]:
    """The numerals in a title, in order, canonicalised to a plain number so
    a title written as "2" and one written as "II" identify the same entry —
    what tells entries in a series apart, not how that entry's number happens
    to be spelled on this particular storefront."""
    tokens = []
    for w in words:
        if not _SERIES_TOKEN.match(w):
            continue
        if w.isdigit():
            tokens.append(str(int(w)))
        else:
            roman_value = _roman_to_int(w)
            tokens.append(str(roman_value) if roman_value is not None else w)
    return tokens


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


#: Same template the catalog ingestion path already builds cover URLs from,
#: for the id-only shape of `cover` (see cover_image_url below).
IGDB_COVER_URL_TEMPLATE = "https://images.igdb.com/igdb/image/upload/t_cover_big/{image_id}.jpg"


def cover_image_url(cover, cover_map: Optional[dict] = None) -> Optional[str]:
    """
    A game's cover image, from whatever shape IGDB handed back for `cover`.

    Shared between catalog ingestion and library enrichment — the enrichment
    path (Xbox and PlayStation titles matched by name, not by Steam app id)
    never queried or extracted this before, which is exactly why a matched
    non-Steam game could sit with no cover at all even after a confident
    IGDB match: the id was there, nothing ever asked IGDB for the image.
    """
    if not cover:
        return None
    if isinstance(cover, dict) and cover.get("url"):
        url = cover["url"] if cover["url"].startswith("http") else f"https:{cover['url']}"
        # Replace t_thumb with t_cover_big for better quality (264x352 vs 90x128)
        return url.replace("/t_thumb/", "/t_cover_big/")
    if isinstance(cover, int) and cover_map and cover in cover_map:
        image_id = cover_map.get(cover)
        if image_id:
            return IGDB_COVER_URL_TEMPLATE.format(image_id=image_id)
    return None


#: Below this, an artwork candidate is dropped entirely rather than just
#: deprioritized — confirmed live as a real bug: "first landscape entry
#: wins" (the old rule) could pick a genuinely low-resolution asset, which
#: then gets stretched by the browser past its native pixels to fill a
#: card, rendering visibly blurry ("looks like the right image, but when
#: it's smaller it's completely blurried" — a real user report). 1280
#: gives comfortable headroom above every render site found in this
#: codebase (a 160px CSS-wide card thumbnail under 3x device-pixel-ratio
#: still only needs ~480 real pixels; the game detail modal's ~672px-wide
#: hero needs the most, at ~1 device-pixel-ratio in the common case).
IGDB_ARTWORK_MIN_WIDTH = 1280

#: How many landscape, floor-clearing candidates to keep beyond the top
#: pick — a real fallback pool for services/image_validation.py's hourly
#: validator to promote from when the current pick turns out corrupted or
#: badly composed, instead of nulling out to a worse fallback.
ARTWORK_CANDIDATE_POOL_SIZE = 3


def select_artwork_candidates(artworks) -> list[dict]:
    """
    A game's widescreen artwork candidates (~16:9), from IGDB's `artworks`
    field, ranked best-first.

    Unlike `cover` (portrait box art) or a platform's own header_image
    (a real banner for Steam, but a tile/icon for Xbox/PlayStation), this is
    meant to be the one genuinely universal wide image across all three
    platforms once a game is IGDB-matched — used for the game detail
    modal's hero image and (as of the discover/new-releases cards) list
    thumbnails.

    IGDB orders `artworks` with its own featured piece first, but that
    ordering is a curation choice, not a shape or quality guarantee —
    confirmed live, "Assassin's Creed Odyssey"'s own first artwork entry is
    an 835x1080 *portrait* key-art poster, which a fixed-landscape
    thumbnail slot would crop into an unrecognizable close-up, and real
    artwork resolution varies widely game to game (confirmed live: 1635x1080,
    1920x1080, and 1920x620 all seen on real catalog rows). So this:
    1. Filters to landscape entries only (width > height) — a portrait
       poster is never a usable candidate for a landscape slot.
    2. Filters out anything below IGDB_ARTWORK_MIN_WIDTH — a candidate
       that would render blurry is worse than no candidate at all; the
       caller stores None rather than a known-bad pick.
    3. Sorts the remainder by resolution (width*height) descending — a
       real quality proxy, replacing "first entry wins." Also the best
       available (non-guaranteed) signal against IGDB's `artworks` bucket
       sometimes holding a plain screenshot rather than curated key art:
       curated key art tends to be submitted at meaningfully higher
       resolution than an incidental screenshot, though this is a
       mitigation, not a guarantee — no reliable metadata distinguishes
       the two.

    Returns up to ARTWORK_CANDIDATE_POOL_SIZE entries, each
    {"url", "width", "height"} with url already transformed to t_1080p.
    Empty list when nothing clears the bar — a valid, expected result,
    not an error.
    """
    if not artworks:
        return []
    entries = artworks if isinstance(artworks, list) else [artworks]
    candidates = []
    for e in entries:
        if not isinstance(e, dict) or not e.get("url"):
            continue
        width, height = e.get("width") or 0, e.get("height") or 0
        if width <= height or width < IGDB_ARTWORK_MIN_WIDTH:
            continue
        url = e["url"] if e["url"].startswith("http") else f"https:{e['url']}"
        # Replace t_thumb with t_1080p for a real widescreen banner (1920x1080 vs 90x128).
        candidates.append({"url": url.replace("/t_thumb/", "/t_1080p/"), "width": width, "height": height})
    candidates.sort(key=lambda c: c["width"] * c["height"], reverse=True)
    return candidates[:ARTWORK_CANDIDATE_POOL_SIZE]


def artwork_fields(artworks) -> dict:
    """
    select_artwork_candidates(...), unpacked into the shape both ingest
    paths (api/igdb.py's parse_igdb_data, igdb_catalog.py's
    _parse_catalog_game) write onto a Game row — shared so the two paths
    can't drift on how the candidate list maps onto the four columns.
    """
    candidates = select_artwork_candidates(artworks)
    if not candidates:
        return {"igdb_artwork_url": None, "igdb_artwork_width": None, "igdb_artwork_height": None, "igdb_artwork_candidates": None}
    top, rest = candidates[0], candidates[1:]
    return {
        "igdb_artwork_url": top["url"],
        "igdb_artwork_width": top["width"],
        "igdb_artwork_height": top["height"],
        "igdb_artwork_candidates": rest or None,
    }
