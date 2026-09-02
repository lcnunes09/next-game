"""
Ollama LLM client for gaming assistant features.
- generate_explanation: Why a game is recommended based on taste
- chat: General gaming Q&A with context injection
- mood_search: Natural language game search ("something like Dark Souls but chill")
"""
import logging
import re
import ollama
from dataclasses import dataclass, field
from typing import Optional
from config import get_settings

settings = get_settings()
logger = logging.getLogger(__name__)

FALLBACK_MODEL = "mistral:7b"


@dataclass(frozen=True)
class GroundedExplanation:
    """generate_grounded_explanation's real return value — generate_
    explanation stays a thin `.text`-only wrapper for callers that don't
    need the score. sentences_total/sentences_dropped/drop_reasons are
    combined across both grounding tiers (cross-attribution, numeric
    claims) — see generate_grounded_explanation's own docstring."""
    text: str
    grounding_score: float
    sentences_total: int
    sentences_dropped: int
    drop_reasons: list = field(default_factory=list)

#: Confirmed live twice now, for two different categories of the same
#: underlying mistake: recommending Stellar Blade, even with an explicit
#: prompt rule forbidding it, the model wrote "the souls-like gameplay you
#: enjoyed in NieR:Automata" — a gameplay-style descriptor from Stellar
#: Blade's own reviews, reattributed to a profile game with no such data in
#: the prompt. Recommending Divinity: Original Sin (Classic), it wrote "the
#: co-op multiplayer mode... similar to how you enjoy playing Assassin's
#: Creed Shadows" — Assassin's Creed Shadows is single-player only, and its
#: game mode was never given in the prompt either (profile games are named
#: with ONLY playtime/rating, same rule both times). Neither prompt fix
#: (stated in the distant Rules section, then repeated right next to the
#: source data) eliminated the first case reliably, so this is a
#: deterministic backstop rather than a hope that the model complies: any
#: sentence naming both one of these terms and a profile game other than
#: the recommended one is dropped outright. Covers the two confirmed
#: categories — gameplay-style descriptors and game-mode words — not
#: every word that could theoretically be misattributed this way.
_CROSS_ATTRIBUTION_TERMS = (
    "souls-like", "soulslike", "souls-lite",
    "co-op", "coop", "co-operative", "cooperative",
    "multiplayer", "single-player", "singleplayer",
)

#: Confirmed live: nudging Windbound, the model wrote "just like the
#: Roguelike and open world games you love" — neither "Roguelike" nor
#: "Open World" was anywhere in the Genres/Themes/Player tags actually
#: given for Windbound (both are real Steam tags ON the game, but past
#: the top-8 slice this prompt actually shows it). The model echoed the
#: player's own general taste_description straight onto this specific
#: game instead of only stating what was confirmed for it — the same
#: mistake _CROSS_ATTRIBUTION_TERMS/_strip_cross_attributed_sentences
#: guards against for a NAMED comparison game, but here the "wrong
#: source" is the player's own stated taste, not another game's data.
#: IGDB's controlled genre/theme vocabulary is small and stable
#: (confirmed live: 23 genres, 21 themes cover the entire ~10k-game
#: catalog) — hardcoded here the same way _CROSS_ATTRIBUTION_TERMS
#: already hardcodes its own bounded term list, plus a short
#: supplementary list of genre-shaped words that are common in both
#: taste descriptions and Steam tags but aren't part of IGDB's own
#: taxonomy at all (this exact bug's own two terms among them).
_GENRE_THEME_VOCABULARY = (
    # IGDB genres (23)
    "adventure", "arcade", "card & board game", "fighting", "hack and slash",
    "beat 'em up", "indie", "moba", "music", "pinball", "platform",
    "point-and-click", "puzzle", "quiz", "trivia", "racing",
    "real time strategy", "rts", "role-playing", "rpg", "shooter",
    "simulator", "sport", "strategy", "tactical", "turn-based strategy",
    "tbs", "visual novel",
    # IGDB themes (21)
    "4x", "action", "business", "comedy", "drama", "educational", "fantasy",
    "historical", "horror", "kids", "mystery", "non-fiction", "open world",
    "party", "romance", "sandbox", "science fiction", "stealth", "survival",
    "thriller", "warfare",
    # Steam-tag-only genre words, not in IGDB's taxonomy at all — same
    # "confirmed categories, not exhaustive" caveat as _CROSS_ATTRIBUTION_TERMS.
    "roguelike", "rogue-like", "roguelite", "rogue-lite", "metroidvania",
)

#: Phase 4 grounding, Tier B: a sentence stating a rating- or hours-shaped
#: number that doesn't match (within tolerance) a real number actually
#: given in the prompt is dropped — the class of claim that was
#: previously entirely unguarded (confirmed: the model can and does state
#: "around 40 hours" for a game with no length fact given anywhere).
#: Ratings on a 0-100 scale ("84/100", "84%") — the recommended game's
#: real IGDB rating is never actually stated as a fact in this prompt
#: today, so in practice ANY rating-shaped claim gets dropped; the check
#: still degrades correctly if a rating fact is ever added later.
_RATING_CLAIM_PATTERN = re.compile(r"\b(\d{1,3}(?:\.\d+)?)\s*(?:/\s*100|%)")
# Requires a literal "r" after "h" ("hr", "hrs", "hour", "hours") — confirmed
# live this missed the bare "200h" shorthand entirely, which is exactly the
# shape every prompt in this file that states hours actually uses (e.g.
# generate_continue_playing_nudge's "They've played {hours}h total"), and
# therefore the shape the model most often echoes back. The optional "r"
# group now covers "h" alone too.
_HOURS_CLAIM_PATTERN = re.compile(r"\b(\d{1,4}(?:\.\d+)?)\s*\+?\s*h(?:(?:ou)?rs?)?\b", re.IGNORECASE)
# Confirmed live: grounding a real "Continue Playing" nudge for Indiana
# Jones and the Great Circle with real facts (81%, 10 remaining), the
# model still wrote "just 14 achievements away" — a bare integer next to
# the word "achievement(s)" isn't rating- or hours-shaped, so neither
# pattern above ever checked it. Achievement counts need exact matching,
# not a tolerance band — unlike hours (an inherent range, HLTB) or a
# percentage (rounding), an achievement count is a specific whole number
# with one correct value.
_ACHIEVEMENT_COUNT_CLAIM_PATTERN = re.compile(r"\b(\d{1,4})\s*achievements?\b", re.IGNORECASE)
# Confirmed live AGAIN, a second variant of the same mistake the pattern
# above was built for: re-verifying Indiana Jones and the Great Circle
# with the real remaining count (10) given, the model wrote "you've
# unlocked 81% of [...] achievements, leaving just 14 more!" — the word
# "achievement(s)" appears in the sentence, just not immediately next to
# the fabricated number this time ("14 more", not "14 achievements"), so
# the pattern above never checked it either. Any bare "N more/left/
# remaining/away/short" in a sentence that mentions achievements at all
# is a claimed achievement count in the same way, gated on the word
# actually being present so this doesn't fire on an unrelated "N more"
# (e.g. hours) elsewhere in the same file's other prompts.
_ACHIEVEMENT_REMAINING_CLAIM_PATTERN = re.compile(
    r"\b(\d{1,4})\s*(?:more|left|remaining|away|short|to go)\b", re.IGNORECASE
)
# Was RATING_CLAIM_TOLERANCE — renamed because the checked pattern was
# never really "ratings", it's "every 0-100-scale figure this prompt
# actually stated" (the regex already matches bare "84%" as much as
# "84/100"). Kept as a misleading name, an achievement-percentage fact
# (added when grounding continue-playing nudges) would have been actively
# confusing to feed into a param called known_ratings.
PERCENT_CLAIM_TOLERANCE = 2.0  # +/- on the 0-100 scale
HOURS_CLAIM_TOLERANCE_RATIO = 0.2  # +/- 20%...
HOURS_CLAIM_TOLERANCE_FLOOR = 2.0  # ...or +/- 2h, whichever is larger (HLTB is a range, not a point)


def _normalize_apostrophes(text: str) -> str:
    # A stored game name can carry a curly apostrophe ("Assassin’s Creed
    # Shadows", U+2019) while the model's own generated text almost always
    # uses a plain ASCII one — confirmed live: this silently broke the name
    # match below, letting a co-op/Assassin's Creed Shadows misattribution
    # straight through undetected because the two strings never lined up.
    return text.replace("’", "'").replace("‘", "'")


def _normalize_for_matching(text: str) -> str:
    # A stored theme/genre word like "Open world" can be written by the
    # model as "open-world" — confirmed live: a Qwen2.5 response claimed
    # "open-world exploration" applied to a game that only shares "Open
    # world" via a DIFFERENT named game, and the hyphen-vs-space mismatch
    # silently broke the match, letting the misattribution through
    # undetected. Hyphens are collapsed to spaces on both sides of every
    # comparison in this module, so "co-op" and "co op" (etc.) also match
    # each other consistently — safe here since only substring containment
    # is being checked, never displayed back to anyone. Lowercased too, so
    # every caller compares on equal footing regardless of casing.
    return _normalize_apostrophes(text).replace("-", " ").lower()


def _name_aliases(name: str) -> list[str]:
    """A DLC/expansion is sometimes catalogued as "X from Y" (the base
    game) — confirmed live: "Vampire Crawlers: The Turbo Wildcard from
    Vampire Survivors" was mentioned by the model as just "Vampire
    Survivors", which never matched the full stored name and let a
    cross-attributed sentence through undetected. The trailing " from X"
    segment is a real, recognizable alias worth matching on too."""
    aliases = [name]
    marker = " from "
    idx = name.rfind(marker)
    if idx != -1:
        aliases.append(name[idx + len(marker):])
    return aliases


def _strip_cross_attributed_sentences(
    text: str,
    game_name: str,
    named_games: list,
    game_overlap_terms: Optional[dict] = None,
) -> tuple[str, dict]:
    """
    game_overlap_terms: {other_game.name: set of genre/theme words THAT
    specific game actually shares with the recommended game}. Confirmed
    live, recommending Grim Dawn with two "most similar" games named in
    the same sentence: "action, fantasy, and horror themes just like
    Stardew Valley" — Horror and Action are real shared themes with
    Terraria, the OTHER named game, not with Stardew Valley (whose only
    real overlap is Fantasy). The fixed _CROSS_ATTRIBUTION_TERMS list
    above only ever covered two specific confirmed phrases; this catches
    the more general version of the same mistake — any stated genre/theme
    fact belonging to one named game, attributed instead to a different
    one in the same sentence — using the real per-game facts already
    computed for the prompt rather than a hand-maintained word list.

    Returns (text, stats) — stats carries sentences_total/sentences_
    dropped/drop_reasons so a caller can fold this into a measurable
    grounding score (Phase 4) instead of only ever seeing the cleaned
    text. sentences_total is 0 when there's nothing to check against (no
    other named games at all) — the caller treats a zero-total tier as
    "nothing to verify," not as ungrounded.
    """
    game_overlap_terms = game_overlap_terms or {}
    others = []
    for g in named_games:
        if not g.name or g.name == game_name:
            continue
        others.append({
            "aliases": [_normalize_for_matching(a) for a in _name_aliases(g.name)],
            "own_terms": {_normalize_for_matching(t) for t in game_overlap_terms.get(g.name, set())},
        })
    if not others:
        return text, {"sentences_total": 0, "sentences_dropped": 0, "drop_reasons": []}

    all_dynamic_terms = set()
    for o in others:
        all_dynamic_terms |= o["own_terms"]

    sentences = re.split(r"(?<=[.!?])\s+", text)
    kept = []
    drop_reasons = []
    for sentence in sentences:
        lowered = _normalize_for_matching(sentence)
        has_fixed_term = any(_normalize_for_matching(term) in lowered for term in _CROSS_ATTRIBUTION_TERMS)
        drop = False
        for o in others:
            if not any(alias in lowered for alias in o["aliases"]):
                continue
            if has_fixed_term:
                drop = True
                break
            # A genre/theme word stated as true for a DIFFERENT named game
            # but not this one, appearing alongside this game's name — the
            # same mistake the fixed-term check catches, generalized.
            foreign_terms = all_dynamic_terms - o["own_terms"]
            if any(term and term in lowered for term in foreign_terms):
                drop = True
                break
        if drop:
            drop_reasons.append("cross_attribution")
            continue
        kept.append(sentence)
    result = " ".join(kept).strip()
    stats = {"sentences_total": len(sentences), "sentences_dropped": len(drop_reasons), "drop_reasons": drop_reasons}
    return (result if result else text), stats


def _strip_taste_only_trait_claims(
    text: str,
    taste_description: Optional[str],
    given_terms: set,
) -> tuple[str, dict]:
    """The self-attribution counterpart to _strip_cross_attributed_
    sentences above: instead of a genre/theme word borrowed from a
    NAMED comparison game, this catches one borrowed from the player's
    own general taste_description and credited to the game being
    nudged as if it were confirmed — see _GENRE_THEME_VOCABULARY's own
    comment for the confirmed live case (Windbound/"Roguelike and open
    world").

    given_terms: normalized genre/theme/Player-tags words actually
    placed into THIS game's own game_info block — the same "only what
    was actually given in this exact prompt" standard _check_numeric_
    claims already applies to numbers. A vocabulary term present in
    taste_description but NOT in given_terms is unverified for this
    specific game; a sentence claiming one dropped whole, same as the
    other tiers.
    """
    if not taste_description or not taste_description.strip():
        return text, {"sentences_total": 0, "sentences_dropped": 0, "drop_reasons": []}

    lowered_taste = _normalize_for_matching(taste_description)
    unverified_terms = {
        term for term in _GENRE_THEME_VOCABULARY
        if term in lowered_taste and term not in given_terms
    }
    if not unverified_terms:
        return text, {"sentences_total": 0, "sentences_dropped": 0, "drop_reasons": []}

    sentences = re.split(r"(?<=[.!?])\s+", text)
    kept = []
    drop_reasons = []
    for sentence in sentences:
        lowered = _normalize_for_matching(sentence)
        if any(term in lowered for term in unverified_terms):
            drop_reasons.append("taste_only_trait")
            continue
        kept.append(sentence)
    result = " ".join(kept).strip()
    stats = {"sentences_total": len(sentences), "sentences_dropped": len(drop_reasons), "drop_reasons": drop_reasons}
    return (result if result else text), stats


def _sentence_has_unverified_number(
    sentence: str, known_percentages: set, known_hours: set, known_counts: set = frozenset(),
) -> bool:
    for match in _RATING_CLAIM_PATTERN.finditer(sentence):
        claimed = float(match.group(1))
        if not any(abs(claimed - k) <= PERCENT_CLAIM_TOLERANCE for k in known_percentages):
            return True
    for match in _HOURS_CLAIM_PATTERN.finditer(sentence):
        claimed = float(match.group(1))
        if not any(
            abs(claimed - k) <= max(k * HOURS_CLAIM_TOLERANCE_RATIO, HOURS_CLAIM_TOLERANCE_FLOOR)
            for k in known_hours
        ):
            return True
    for match in _ACHIEVEMENT_COUNT_CLAIM_PATTERN.finditer(sentence):
        claimed = int(match.group(1))
        # Exact match, no tolerance band — see the pattern's own comment.
        if claimed not in known_counts:
            return True
    # "achievement(s)" appearing anywhere in the sentence, not just
    # adjacent to the number — see _ACHIEVEMENT_REMAINING_CLAIM_PATTERN's
    # own comment for the confirmed live "14 more" case this covers.
    if re.search(r"achievements?", sentence, re.IGNORECASE):
        for match in _ACHIEVEMENT_REMAINING_CLAIM_PATTERN.finditer(sentence):
            claimed = int(match.group(1))
            if claimed not in known_counts:
                return True
    return False


def _check_numeric_claims(
    text: str, known_percentages: set, known_hours: set, known_counts: set = frozenset(),
) -> tuple[str, dict]:
    """
    Drop any sentence stating a percentage-, hours-, or achievement-count-
    shaped number that isn't (within tolerance, for percentages/hours; or
    exactly, for achievement counts) a real number actually given in the
    prompt (see the constants above this file's own comment for why).
    Whole-sentence drop, same as _strip_cross_attributed_sentences, rather
    than trying to redact just the number — a sentence built around a
    fabricated figure rarely reads sensibly with just the number removed.

    known_percentages/known_hours/known_counts are the exact numbers that
    were actually embedded in THIS explanation's own prompt (e.g. each
    named game's hours-played figure, a real achievement-completion
    percentage, or the real unlocked/total/remaining counts) — not just
    "any real number in the database" — so this catches genuine
    hallucination (a figure with no basis in what the model was given at
    all — confirmed live: grounding a real nudge with "81%, 10 remaining",
    the model still wrote "14 achievements away"), not necessarily
    misattribution (a real figure attached to the wrong game), which this
    doesn't attempt to catch.
    """
    sentences = re.split(r"(?<=[.!?])\s+", text)
    kept = []
    drop_reasons = []
    for sentence in sentences:
        if _sentence_has_unverified_number(sentence, known_percentages, known_hours, known_counts):
            drop_reasons.append("unverified_number")
            continue
        kept.append(sentence)
    result = " ".join(kept).strip()
    stats = {"sentences_total": len(sentences), "sentences_dropped": len(drop_reasons), "drop_reasons": drop_reasons}
    return (result if result else text), stats


def _resolve_model() -> str:
    """Return the configured model if available, else the fallback."""
    try:
        client = _get_client()
        models_list = client.list().get("models", [])
        available = {m["model"].split(":")[0] for m in models_list}
        target = settings.ollama_model.split(":")[0]
        if target in available:
            return settings.ollama_model
        fallback_base = FALLBACK_MODEL.split(":")[0]
        if fallback_base in available:
            logger.warning(
                "[llm] ollama_model_fallback configured_model=%r resolved_model=%r "
                "reason=primary_not_on_server prod_action=run_ollama_pull_or_set_OLLAMA_MODEL",
                settings.ollama_model,
                FALLBACK_MODEL,
            )
            return FALLBACK_MODEL
        logger.error(
            "[llm] ollama_models_missing configured_model=%r fallback=%r "
            "model_name_bases_on_server=%s — requests will likely fail until a model is pulled",
            settings.ollama_model,
            FALLBACK_MODEL,
            sorted(available),
        )
        return settings.ollama_model
    except Exception as exc:
        logger.warning(
            "[llm] ollama_model_resolution_failed configured_model=%r error=%s — using configured name; "
            "check OLLAMA_BASE_URL and server health",
            settings.ollama_model,
            exc,
        )
        return settings.ollama_model


SYSTEM_PROMPT = """You are NextGame AI — a precise and knowledgeable gaming expert.
You give concise, grounded answers about games based strictly on provided player data.
Critical rules:
- NEVER invent reasons, emotions, or player preferences beyond what is explicitly stated
- NEVER assume why a player abandoned a game (difficulty, boredom, etc.) unless stated
- ONLY mention games that appear in the provided player profile
- Keep responses under 3 paragraphs; no filler openers or disclaimers"""


def _get_client():
    # ollama.Client passes timeout=None to httpx by default, i.e. no timeout
    # at all — a stuck/overloaded Ollama server would hang the request
    # forever instead of raising, so callers relying on a graceful fallback
    # (generate_explanation's callers all catch failures and substitute a
    # simple message) would spin indefinitely rather than ever reaching it.
    return ollama.Client(host=settings.ollama_base_url, timeout=90.0)


def generate_grounded_explanation(
    recommended_game,
    top_played: list,               # list of (game, playtime_minutes) tuples
    favorites: list,                # list of game objects
    abandoned: list,                # list of (game, personal_rating|None) tuples or game objects
    game_reviews: list = None,      # list of GameReview objects for the recommended game
    most_similar_to: list = None,   # list of (game, playtime_minutes|None) tuples — see
                                     # recommender/content_model.py's most_similar_seed_games.
                                     # The specific reason THIS candidate was picked, as opposed
                                     # to the general profile below, which is the same for every
                                     # recommendation and was producing near-identical explanations
                                     # for different games.
    taste_description: str = None,  # UserProfile.taste_description — the player's own written
                                     # words about their taste. Confirmed live: stored and read by
                                     # nothing else in the entire backend before this. Distinct
                                     # from every other profile_lines entry below (all inferred
                                     # from play history) — this is the one thing the player
                                     # actually told the app about themselves in their own words.
) -> GroundedExplanation:
    """
    Generate a deeply personalized 'why you'd like this' explanation, and
    grade how grounded it actually is (Phase 4) — every generated sentence
    checked against the real facts embedded in this exact prompt, not
    just cleaned silently. Two tiers, run in sequence, each producing its
    own (sentences_total, sentences_dropped) that this function sums into
    one grounding_score:

    - Tier A (_strip_cross_attributed_sentences): a genre/theme/mode fact
      attributed to the wrong named game.
    - Tier B (_check_numeric_claims): a rating- or hours-shaped number
      that doesn't match a real figure actually given in the prompt.

    grounding_score is 1.0 (not undefined) when both tiers had nothing to
    check against — e.g. a one-paragraph explanation with no other named
    games and no numbers — "nothing to disprove" reads as grounded, not
    as a missing score.

    generate_explanation is the plain-string wrapper most callers want.
    """
    game_name = recommended_game.name if recommended_game else "this game"

    # Build rich player profile string
    profile_lines = []
    # Every real hours-played figure actually embedded in this prompt —
    # Tier B's numeric-claim check verifies against these, not "any real
    # number in the database," since the point is catching a figure with
    # no basis in what the model was actually given.
    known_hours: set = set()
    if taste_description and taste_description.strip():
        profile_lines.append(f"In their own words, the player describes their taste as: \"{taste_description.strip()}\"")
    # Every game actually named in profile_lines below — the only ones a
    # "Same developer" fact (see below) is allowed to compare against,
    # since claiming a developer overlap with a game the player never even
    # sees named would be its own kind of ungrounded claim.
    named_games = []
    # {other_game.name: set of genre/theme words it actually shares with
    # the recommended game} — feeds _strip_cross_attributed_sentences'
    # per-game cross-attribution check below.
    game_overlap_terms = {}

    grounded = False
    if most_similar_to:
        parts = []
        for g, mins in most_similar_to[:2]:
            if not g:
                continue
            label = g.name
            if mins:
                known_hours.add(round(mins / 60))
                label += f" ({round(mins / 60)}h)"
            # The actual reason similarity scored this pair highly can be
            # semantic (embedding closeness) with no genre/theme overlap at
            # all — so this is stated as a fact when it exists, never
            # invented when it doesn't. Confirmed live: recommending
            # Hero's Adventure: Road to Passion (a wuxia RPG) on this
            # basis, the model called "Vampire Survivors" a "role-playing
            # genre" game to justify the comparison — its real genres are
            # Strategy/Turn-based strategy/Adventure/Indie/Card & Board
            # Game, no RPG at all, and nothing in the prompt had ever said
            # otherwise. Without this game's own genre/theme data here,
            # the model had nothing to draw on but its own (wrong) guess.
            if recommended_game:
                shared_genres = sorted(set(recommended_game.genres or []) & set(g.genres or []))
                shared_themes = sorted(set(recommended_game.themes or []) & set(g.themes or []))
                game_overlap_terms[g.name] = {*shared_genres, *shared_themes}
                overlap = []
                if shared_genres:
                    overlap.append(f"genres {', '.join(shared_genres)}")
                if shared_themes:
                    overlap.append(f"themes {', '.join(shared_themes)}")
                if overlap:
                    label += f" — shares {' and '.join(overlap)}"
            parts.append(label)
            named_games.append(g)
        if parts:
            profile_lines.append(f"Most similar to this specific pick: {', '.join(parts)}")
            grounded = True

    # A weaker local model will happily cite whatever named game is most
    # familiar-sounding, favorites included, over the one actually computed
    # as similar to this candidate — which reproduces the exact "every
    # explanation cites the same reference game" complaint this grounding
    # exists to fix. So once we have a specific grounding, the generic
    # top_played/favorites/abandoned lists are omitted rather than merely
    # deprioritized — there's nothing else left to cite.
    if not grounded and top_played:
        for _, mins in top_played[:6]:
            if mins:
                known_hours.add(round(mins / 60))
        top_str = ", ".join(
            f"{g.name} ({round(mins / 60)}h)"
            for g, mins in top_played[:6]
            if g
        )
        profile_lines.append(f"Most played: {top_str}")
        named_games.extend(g for g, _ in top_played[:6] if g)

    if not grounded and favorites:
        fav_str = ", ".join(g.name for g in favorites[:5] if g)
        profile_lines.append(f"Favorites: {fav_str}")
        named_games.extend(g for g in favorites[:5] if g)

    if not grounded and abandoned:
        ab_parts = []
        for item in abandoned[:4]:
            # item may be (game, rating) tuple or bare game object
            if isinstance(item, tuple):
                g, rating = item
            else:
                g, rating = item, None
            if not g:
                continue
            label = g.name
            if rating:
                label += f" (rated {rating}/10)"
            ab_parts.append(label)
            named_games.append(g)
        if ab_parts:
            profile_lines.append(f"Set aside: {', '.join(ab_parts)}")

    # A shared developer is only ever mentioned as a fact this function
    # computes and states outright — never left for the model to infer.
    # Confirmed live: invited to compare on "developers" with no actual
    # developer data for the profile games in the prompt, it fabricated one
    # (claimed Stellar Blade, developed by SHIFT UP, shared God of War's
    # real developer Santa Monica Studio — a plausible-sounding but false
    # cross-reference from its own pretrained knowledge, not from anything
    # given here). Restricted to named_games — the games the player
    # actually sees mentioned above — so this never cites a developer
    # overlap with a game that isn't otherwise part of the explanation.
    shared_developer_line = ""
    if recommended_game and recommended_game.developer:
        for g in named_games:
            if g.developer and g.developer.strip().lower() == recommended_game.developer.strip().lower():
                shared_developer_line = f"Same developer: {recommended_game.developer} also made {g.name}."
                break
    if shared_developer_line:
        profile_lines.append(shared_developer_line)

    profile = "\n".join(profile_lines) if profile_lines else "Various games across multiple genres"

    # Build recommended game metadata
    game_info = []
    if recommended_game:
        if recommended_game.genres:
            game_info.append(f"Genres: {', '.join(recommended_game.genres[:4])}")
        if recommended_game.themes:
            game_info.append(f"Themes: {', '.join(recommended_game.themes[:3])}")
        if recommended_game.game_modes:
            game_info.append(f"Modes: {', '.join(recommended_game.game_modes[:2])}")
        # Real community tags (Souls-like, Roguelike, Difficult, ...) — the
        # actual mechanic/difficulty descriptors genres/themes don't capture.
        if isinstance(recommended_game.steam_tags, list) and recommended_game.steam_tags:
            game_info.append(f"Player tags: {', '.join(recommended_game.steam_tags[:8])}")
        if recommended_game.developer:
            game_info.append(f"By: {recommended_game.developer}")
        # The game's own premise/setting — without this, an explanation had
        # nothing but genre/theme labels to draw from and read as generic
        # tag-matching ("shares similar genres...") rather than anything
        # about what the game is actually about. Real reviews (below) cover
        # what players experienced; this covers what the game even is,
        # which matters just as much for a title too new to have reviews yet.
        if recommended_game.description:
            story_snippet = recommended_game.description[:280].strip()
            if story_snippet:
                game_info.append(f"Story/premise: {story_snippet}")

    # Include semantically retrieved player reviews as grounding context.
    # These are OTHER Steam players' words about the recommended game only —
    # never the profile player's own, and never about any other game named
    # above. Confirmed live: recommending Stellar Blade, the model correctly
    # pulled "souls-like" from these Stellar Blade reviews, then rewrote it
    # as "the 'Souls-like' gameplay they experienced in God of War" (a game
    # named only via its playtime, with no genre/tag/review data of its own
    # in the prompt) and separately invented "their reviews of God of War
    # and NieR:Automata" outright — no such reviews exist anywhere in this
    # pipeline. Two distinct fabrications from the same review_block, each
    # now blocked by an explicit rule below rather than left to the model's
    # judgment about what the labeled block does and doesn't say.
    review_block = ""
    if game_reviews:
        try:
            from services.rag import format_reviews_for_prompt
            block = format_reviews_for_prompt(game_reviews, game_name)
            if block:
                review_block = "\n" + block
        except Exception:
            pass

    # If game has no metadata, we can't make a quality recommendation.
    # A static disclaimer, not a generated claim — nothing to verify, so
    # grounding_score is 1.0 (trivially grounded), not undefined.
    if not game_info:
        return GroundedExplanation(
            text=f"{game_name} appears in your recommendations, but lacks detailed metadata for a personalized explanation. Consider checking reviews or gameplay videos to see if it matches your interests.",
            grounding_score=1.0, sentences_total=0, sentences_dropped=0,
        )
    
    prompt = f"""Player profile (ONLY use these facts — do NOT invent reasons, emotions, or assumptions):
{profile}

Game to explain: {game_name}
{chr(10).join(game_info)}{review_block}

Task: Write 2-4 sentences (a short paragraph) explaining why this game is a good fit for this specific player based on CONCRETE OVERLAPS. If "Story/premise" or review quotes give you enough real specifics to say more, a second short paragraph is fine — but always finish your last sentence; a strong short answer beats a good one cut off mid-thought.
Rules:
- If a line beginning "In their own words, the player describes their taste as" is present, that is the player's own real statement about themselves — safe to reference directly (e.g. "since you're drawn to X, this game's Y..."), but only for what it actually says; do not expand it into claims about specific genres/mechanics it doesn't mention
- If a "Most similar to this specific pick" line is present, that is the ONLY game you may name from the player's library — do not mention any other title, even one you know the player owns or likes. It's the actual, computed reason this title was picked.
- Find SPECIFIC shared elements between the recommended game and the player's favorites (same genres, themes, or gameplay modes)
- Do NOT claim the recommended game shares a developer with anything in the player's profile UNLESS a "Same developer" line explicitly states it above — you do not reliably know who developed any of these games from your own training, and guessing has produced false claims before (a real one: claiming a game shared a AAA studio's real games' developer that it was not actually made by)
- If "Story/premise" is present, use it — setting, premise, tone are as real a basis for "this fits you" as genre tags are, and make the explanation about what the game actually is, not just its label
- If "Player tags" is present, it's real player-voted descriptors (e.g. "Souls-like", "Roguelike", "Difficult") — use it to compare how this game actually plays or how hard it is, not just its genre bucket
- ONLY reference games listed in the player profile — do not invent or mention any other titles
- The player-profile games above are named with ONLY the playtime/rating shown, plus — for a "Most similar to this specific pick" entry only — a "shares genres/themes ..." fact when one is stated right after its name. That is the ENTIRE extent of what you know about any of them; do not add to it. Every OTHER genre/theme/tag/mechanic word anywhere in this prompt (including "souls-like" or any other Player tag, and anything in a review quote) describes {game_name} and {game_name} alone. Writing a sentence like "the [X] gameplay you enjoyed in [profile game]" is exactly the mistake to avoid unless [X] was stated about that exact profile game above
- If a "Most similar to this specific pick" game has a "shares genres/themes ..." fact, that is the specific, real reason to cite — name the actual shared genre or theme word, not a vague "similar genres." If it has NO such fact, do not guess or invent its genre/theme from your own knowledge (a real, confirmed mistake: calling a game "role-playing genre" to justify a comparison when its real genres were Strategy/Adventure/Indie, nothing RPG about it) — ground the fit in {game_name}'s own Story/premise, Player tags, or reviews instead, or say plainly that the connection is more about overall feel than a specific shared trait
- When TWO "Most similar to" games are both present, each one's "shares genres/themes ..." fact belongs to that game alone — do NOT merge them into one blended claim like "shares X, Y, Z with both of them." A real, confirmed mistake: two games were each stated to share different themes, and the model wrote a single sentence claiming both shared all of them, wrongly crediting one game with a theme that was really only the other's
- "What players actually say about {game_name}" quotes are OTHER Steam reviewers' words about {game_name} ONLY — never the profile player's own words, and never about any other game. Do not say the player "reviewed", "wrote about", or "mentioned" any game, and do not attribute a quote's content to a different game named above
- Do NOT make generic statements like "you enjoy RPGs" without showing HOW this game's RPG elements match their specific favorites
- Be direct and specific — no filler phrases like "you might find" or "I think you'll enjoy"
- If the game doesn't clearly match their profile, say so honestly rather than forcing a connection
- Vary the opener (don't start with the game name)"""

    try:
        client = _get_client()
        response = client.chat(
            model=_resolve_model(),
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            # num_predict was 280 — enough for the original "2-3 sentences"
            # target, too little once Story/premise and a computed "Same
            # developer" fact gave the model real material for a second
            # paragraph. Confirmed live: a real explanation for "Kaku
            # Ancient Seal" was cut off mid-sentence ("In summary, Kaku
            # Ancient Se"), not finished short — the token budget ran out,
            # the model didn't choose to stop there.
            options={"temperature": 0.7, "num_predict": 450},
        )
        raw = response["message"]["content"].strip()
        after_tier_a, stats_a = _strip_cross_attributed_sentences(raw, game_name, named_games, game_overlap_terms)
        # known_percentages stays empty — the recommended game's IGDB
        # rating is never actually stated as a fact anywhere in this
        # prompt today, so in practice this means any percentage-shaped
        # claim gets dropped, which is correct: there's nothing for it to
        # be grounded in.
        after_tier_b, stats_b = _check_numeric_claims(after_tier_a, known_percentages=set(), known_hours=known_hours)

        # The denominator is the RAW text's own sentence count, not the
        # sum of each tier's self-reported total — Tier B runs on Tier A's
        # already-filtered output, so summing would recount every sentence
        # that survived Tier A once per tier and understate how harsh the
        # combined drop rate actually is. Tier A's own total is 0 whenever
        # it early-exits (no other named games to compare against), which
        # would otherwise wrongly zero out a denominator Tier B still has
        # real sentences to check.
        total = len(re.split(r"(?<=[.!?])\s+", raw))
        dropped = stats_a["sentences_dropped"] + stats_b["sentences_dropped"]
        return GroundedExplanation(
            text=after_tier_b,
            grounding_score=1.0 if total == 0 else round(1.0 - dropped / total, 4),
            sentences_total=total,
            sentences_dropped=dropped,
            drop_reasons=stats_a["drop_reasons"] + stats_b["drop_reasons"],
        )
    except Exception:
        # A generic fallback line, not a generated claim — nothing to
        # verify, same reasoning as the no-metadata early return above.
        return GroundedExplanation(
            text=f"Based on your playtime patterns and favorites, {game_name} looks like a strong match for your taste.",
            grounding_score=1.0, sentences_total=0, sentences_dropped=0,
        )


def generate_explanation(*args, **kwargs) -> str:
    """Plain-string wrapper around generate_grounded_explanation, for
    callers that only need the text — see that function's own docstring
    for the grounding score this discards."""
    return generate_grounded_explanation(*args, **kwargs).text


#: Selected in Python, not left for the model to infer from raw numbers —
#: a small local model follows one injected instruction far better than a
#: multi-branch conditional it has to evaluate itself. "complete"/"unknown"
#: intentionally have no entry: never nudge someone about finishing a game
#: they've finished, and there's nothing to editorialize about when there's
#: no completion signal at all.
_NUDGE_TONE_LINES = {
    "early": "Tone: they barely got into it. Frame this as a game still waiting to be opened, not one left unfinished.",
    "midway": "Tone: they were properly into it and stopped mid-run.",
    "deep": "Tone: they were well past the halfway mark when they put it down.",
    "past_main_story": "Tone: they have already put in more time than the typical main story takes, but never say they finished it — you do not know that.",
}


def _nudge_progress_line(game_name: str, completion) -> str:
    if completion is None or completion.kind == "unknown":
        return ""
    if completion.kind == "achievements":
        line = (
            f"Their own progress in {game_name}: {completion.unlocked} of "
            f"{completion.total} achievements unlocked ({completion.percent}%)."
        )
        if completion.next_locked_achievement_name:
            line += f' Still locked: "{completion.next_locked_achievement_name}".'
        return line
    # kind == "hltb" — two real hour figures, never a derived percentage
    # (HLTB main is a wide-spread community median, not a point estimate).
    return (
        f"Their own progress in {game_name}: {completion.hours_played}h played; "
        f"HowLongToBeat's main story is about {completion.hltb_main_hours}h. "
        "This game has no achievements to measure by."
    )


def _nudge_tone_line(completion, has_dlc: bool) -> str:
    if completion is None or completion.tier in (None, "complete"):
        return ""
    if completion.tier == "edge_of_done":
        line = (
            f"Tone: they are {completion.remaining} achievement(s) short of a full clear. "
            "Say plainly how close they are — that closeness IS the reason to return."
        )
        if has_dlc:
            # The one place PR2's DLC data reaches the model at all — and
            # even here it's a hedge, never a claim: no platform used in
            # this codebase links a specific locked achievement to DLC.
            line += (
                ' DLC exists for this game — you MAY mention that as one *possible* reason '
                'the last few are still locked (phrase it as "might be" or "could be," never '
                "as a stated fact, since you don't know for sure). Don't speculate about any "
                "other reason."
            )
        else:
            line += " Do NOT speculate about why the rest are locked — you do not know, and guessing would be a fabrication."
        return line
    return _NUDGE_TONE_LINES.get(completion.tier, "")


def _nudge_status_line(status: str) -> str:
    if status == "paused":
        return (
            'They deliberately marked this "Paused" in their library — a conscious '
            '"not now," not something they forgot. Do not imply they forgot it or lost interest.'
        )
    return 'It is still marked "Playing" — they never closed it out.'


def _nudge_quality_line(game, user_avg_playtime_hours: Optional[float]) -> tuple:
    """Real quality/fit signal for THIS game alone — never a comparison to
    another game's numbers. Reads the same three inputs calculate_
    strength_score (recommender/rec_strength.py) already scores this exact
    game on for the Discover/Library/Wishlist Strength row, so this nudge's
    "is this actually good" claim can never disagree with the Strength row
    the Continue Playing card itself shows. Returns (line, known_percentages,
    known_hours) — the two sets feed straight into Tier B's numeric-claim
    check, the same way completion's own facts already do.
    """
    if not game:
        return "", set(), set()
    parts: list = []
    known_percentages: set = set()
    known_hours: set = set()

    # rating_count gates whether the rating is worth stating at all — a
    # handful of votes shouldn't read as a settled verdict. The count
    # itself is deliberately never printed: no existing Tier B claim class
    # covers a rating-count shape, and adding one isn't needed this round.
    if game.igdb_rating is not None and (game.igdb_rating_count or 0) >= 10:
        rating = round(game.igdb_rating)
        parts.append(f"IGDB rating: {rating}/100.")
        known_percentages.add(float(rating))

    if game.review_sentiment_score is not None:
        if game.review_sentiment_score >= 0.5:
            parts.append("Steam reviewers are overwhelmingly positive about it.")
        elif game.review_sentiment_score >= 0.2:
            parts.append("Steam reviewers lean positive on it.")
        elif game.review_sentiment_score < -0.1:
            parts.append("Steam reviewers are mixed-to-negative on it.")
        # Near-zero: no line — "reviewers are neutral" isn't a signal worth stating.

    if game.hltb_main is not None and user_avg_playtime_hours:
        ratio = game.hltb_main / max(user_avg_playtime_hours, 1.0)
        hltb_hours = round(game.hltb_main)
        if 0.5 <= ratio <= 1.5:
            parts.append(f"Its ~{hltb_hours}h main story is close to the length of games you typically finish.")
            known_hours.add(float(hltb_hours))
        elif ratio > 2.0:
            parts.append(f"At ~{hltb_hours}h for the main story, it runs longer than what you usually play.")
            known_hours.add(float(hltb_hours))

    if not parts:
        return "", known_percentages, known_hours
    return "This game's own track record: " + " ".join(parts), known_percentages, known_hours


def generate_continue_playing_nudge(
    game,
    playtime_minutes: int,
    days_since_played: int,
    most_similar_to: list = None,  # list of Game objects, already gated to a "strong"
                                    # comparison (see recommender/hybrid.classify_
                                    # comparison_strength) — no playtime attached; a
                                    # comparison game's hours are never a reason to
                                    # resume a different one.
    completion=None,               # Optional[services.completion.CompletionSignal]
    status: str = "playing",
    has_dlc: bool = False,
    user_avg_playtime_hours: Optional[float] = None,  # length-fit input, same
                                    # source calculate_strength_score already uses
                                    # for the Discover/Library/Wishlist Strength row.
    game_reviews: list = None,     # Steam-only GameReview objects — same shape
                                    # generate_grounded_explanation already takes.
    taste_description: str = None, # UserProfile.taste_description, same as
                                    # generate_grounded_explanation.
) -> str:
    """A short nudge to resume a game the player started, genuinely fits their
    taste, and has quietly stopped touching — distinct from generate_explanation,
    which pitches a game they haven't tried. This one already has their own
    playtime as proof it worked; the job is reminding them it's still there,
    grounded in their own real progress in THIS game — not a vibe.

    Beyond that progress fact, the nudge also argues WHY the game itself is
    worth returning to — quality (rating/reviews/length-fit), genuine taste
    fit (a real "Closest match" comparison, not just an anchor), and personal
    relevance (the player's own stated taste, the game's own premise) — using
    only real, already-computed signals threaded in via the params above.
    Never argues from another game's hours — that was the confirmed mechanism
    of a real non-sequitur bug this function's rules still explicitly guard
    against.
    """
    game_name = game.name if game else "this game"
    hours = round(playtime_minutes / 60, 1)
    staleness = f"{days_since_played} days" if days_since_played < 60 else f"{round(days_since_played / 30)} months"

    profile_lines = []
    named_games = []
    # {other_game.name: set of genre/theme words it actually shares with
    # this game} — feeds _strip_cross_attributed_sentences' per-game
    # cross-attribution check below, same as generate_grounded_explanation.
    game_overlap_terms = {}
    if taste_description and taste_description.strip():
        profile_lines.append(f'In their own words, the player describes their taste as: "{taste_description.strip()}"')
    if most_similar_to:
        parts = []
        for g in most_similar_to[:2]:
            if not g:
                continue
            label = g.name
            if game:
                shared_genres = sorted(set(game.genres or []) & set(g.genres or []))
                shared_themes = sorted(set(game.themes or []) & set(g.themes or []))
                game_overlap_terms[g.name] = {*shared_genres, *shared_themes}
                overlap = []
                if shared_genres:
                    overlap.append(f"genres {', '.join(shared_genres)}")
                if shared_themes:
                    overlap.append(f"themes {', '.join(shared_themes)}")
                if overlap:
                    label += f" — shares {' and '.join(overlap)}"
            parts.append(label)
            named_games.append(g)
        if parts:
            profile_lines.append(f"Closest match in the rest of their library: {', '.join(parts)}")
        else:
            profile_lines.append("No standout match found elsewhere in their library.")
    else:
        profile_lines.append("No standout match found elsewhere in their library.")
    profile = "\n".join(profile_lines)

    game_info = []
    # Normalized genre/theme/Player-tags words actually placed into
    # game_info below — the "only what was actually given in THIS prompt"
    # set _strip_taste_only_trait_claims checks a taste_description-borrowed
    # claim against (see that function's own docstring for the confirmed
    # live case this exists for). Built from the exact same slices used in
    # game_info, not the game's full untruncated data.
    given_terms: set = set()
    if game:
        if game.genres:
            game_info.append(f"Genres: {', '.join(game.genres[:4])}")
            given_terms |= {_normalize_for_matching(g) for g in game.genres[:4]}
        if game.themes:
            game_info.append(f"Themes: {', '.join(game.themes[:3])}")
            given_terms |= {_normalize_for_matching(t) for t in game.themes[:3]}
        # Real community tags (Souls-like, Roguelike, Difficult, ...) — lets
        # the nudge speak to actual mechanics/difficulty, not just genre.
        if isinstance(game.steam_tags, list) and game.steam_tags:
            game_info.append(f"Player tags: {', '.join(game.steam_tags[:8])}")
            given_terms |= {_normalize_for_matching(t) for t in game.steam_tags[:8]}
        # The game's own premise/setting — real basis for "is this worth
        # returning to" even when there's no rating/reviews yet (a new or
        # Xbox/PSN-only title). Mirrors generate_grounded_explanation's
        # identical use of this same, already-loaded field.
        if game.description:
            story_snippet = game.description[:280].strip()
            if story_snippet:
                game_info.append(f"Story/premise: {story_snippet}")

    # Real Steam reviewer quotes about THIS game — same retrieval/formatting
    # generate_grounded_explanation already uses for "is this actually
    # good," and the same anti-misattribution instruction baked into the
    # formatted block itself (see services/rag.py). Steam-only by
    # construction (game_reviews is only ever populated for a game with a
    # steam_appid) — an Xbox/PSN-only game simply gets no review_block.
    review_block = ""
    if game_reviews:
        try:
            from services.rag import format_reviews_for_prompt
            block = format_reviews_for_prompt(game_reviews, game_name)
            if block:
                review_block = "\n" + block
        except Exception:
            pass

    quality_line, quality_percentages, quality_hours = _nudge_quality_line(game, user_avg_playtime_hours)

    facts = [f"They've played {hours}h total, last played {staleness} ago."]
    progress_line = _nudge_progress_line(game_name, completion)
    if progress_line:
        facts.append(progress_line)
    facts.append(_nudge_status_line(status))
    tone_line = _nudge_tone_line(completion, has_dlc)
    if tone_line:
        facts.append(tone_line)
    if quality_line:
        facts.append(quality_line)

    prompt = f"""Player profile (ONLY use these facts — do NOT invent reasons, emotions, or assumptions):
{profile}

Game they started but haven't touched in a while: {game_name}
{chr(10).join(game_info)}{review_block}
{chr(10).join(facts)}

Task: Write 2-3 SHORT sentences nudging them to pick this game back up. Sentence 1 is the hook: their own progress/staleness. At least one LATER sentence is mandatory and different in kind — it must make the actual case for the game itself (quality, taste fit, or what it's about), using the material below. A nudge that only restates progress/hours/percent/achievement-count facts, with no such sentence, does not complete the task. Always finish your last sentence.
Rules:
- The hook is THEIR OWN PROGRESS IN {game_name} plus how long it has been sitting. If a "Their own progress" line is present, lead with it — that specific fact is the whole point.
- Do not stop at the hook. Beyond it, pick from whichever of the following are present and use at least one, stated as a real reason, not a footnote: the "This game's own track record" fact (rating/reviews/length-fit), "Story/premise", a real "Closest match" comparison, review quotes, or the player's own stated taste. If none of these are present at all, fall back to genres/themes/Player tags instead — but check first, since most of the time at least one is there.
- Use the exact figures given above and no others. Never round a progress figure up to 100%, and never state a number that does not appear above.
- NEVER argue from time spent in a different game. Hours in another title are not a reason to return to this one, and no other game's playtime is given to you here.
- The case for "why this over anything else you could play" must be built from THIS game's own genres/themes/player tags/rating/reviews/story, and — if present — how it resembles a game already proven to work for this player. Never from any other specific game's stats, playtime, or rating.
- If a "Closest match" line is present, it's a real reason to give this a chance, not just a decorative anchor: this game is genuinely similar (by the actual shared genres/themes stated next to its name) to something already proven to work for this player. You may say so directly — e.g. "you're already into [shared trait] through [game], and this leans the same way." Still forbidden, no exceptions: naming any number for that game at all (hours, rating, completion %, anything), comparing the two games' time investment in any way, or claiming any shared trait beyond exactly what's stated next to its name.
- If the profile says no standout match was found, do not name any other game at all.
- If a "This game's own track record" line is present, use it to answer "is this actually good" — cite the exact rating/reviewer-sentiment/length-fit fact given, don't inflate or soften it. If it's absent, don't invent a quality claim — ground the nudge in genres/themes/player tags/Story-premise instead.
- If "Story/premise" is present, use it — what the game is actually about is as real a basis for "is this worth returning to" as a genre label.
- "What players actually say about {game_name}" quotes, if present, are OTHER Steam reviewers' words about {game_name} ONLY — never the profile player's own words, and never about any other game (including a "Closest match" game). Do not say the player "reviewed" or "wrote about" this game.
- If a line beginning "In their own words, the player describes their taste as" is present, you may reference it directly for why this fits their playstyle — but only for what it actually says, don't expand it into claims it doesn't make. NEVER credit {game_name} itself with a genre/trait mentioned there (e.g. Roguelike, open world, metroidvania) unless that exact trait is ALSO listed in {game_name}'s own Genres/Themes/Player tags above — their taste line says what they generally like, not what this specific game is.
- Do NOT guess why anything is unfinished, locked, or was set aside beyond exactly what the Tone line above allows you to say.
- If "Player tags" is present, it's real player-voted descriptors (e.g. "Souls-like", "Roguelike", "Difficult") — use it to speak to how this game actually plays or how hard it is, not just its genre bucket
- Don't just restate the stats verbatim — turn them into something that reads like a reminder from a friend who actually thinks this game is worth their time, not a sales pitch
- No filler openers ("You might want to consider...", "It looks like...")
- Maximum 3 sentences"""

    try:
        client = _get_client()
        response = client.chat(
            model=_resolve_model(),
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            # 170 -> 230: the prompt now also carries real quality/review/
            # story material and asks for 2-3 sentences instead of 1-2 to
            # make room for it — same "finish your last sentence" reasoning
            # as the earlier 120->170 bump and generate_grounded_
            # explanation's own num_predict increase.
            options={"temperature": 0.7, "num_predict": 230},
        )
        raw = response["message"]["content"].strip()

        after_tier_a, stats_a = _strip_cross_attributed_sentences(raw, game_name, named_games, game_overlap_terms)
        after_tier_a2, stats_a2 = _strip_taste_only_trait_claims(after_tier_a, taste_description, given_terms)
        known_hours = {hours, round(hours)} | quality_hours
        known_percentages = set() | quality_percentages
        known_counts = set()
        if completion is not None:
            if completion.kind == "achievements":
                if completion.percent is not None:
                    known_percentages.add(float(completion.percent))
                known_counts = {
                    c for c in (completion.unlocked, completion.total, completion.remaining) if c is not None
                }
            elif completion.kind == "hltb" and completion.hltb_main_hours:
                known_hours |= {completion.hltb_main_hours, round(completion.hltb_main_hours)}
        # Deliberately absent: the closest-match game's hours — that
        # omission is what makes "you've got 200 hours in [other game]"
        # a Tier-B drop instead of a pass.
        after_tier_b, stats_b = _check_numeric_claims(
            after_tier_a2, known_percentages=known_percentages, known_hours=known_hours, known_counts=known_counts,
        )

        dropped = stats_a["sentences_dropped"] + stats_a2["sentences_dropped"] + stats_b["sentences_dropped"]
        if dropped:
            logger.info(
                "[llm] continue_playing_nudge_grounding game=%r dropped=%d reasons=%s",
                game_name, dropped, stats_a["drop_reasons"] + stats_a2["drop_reasons"] + stats_b["drop_reasons"],
            )
        return after_tier_b
    except Exception:
        fallback = f"You've put {hours}h into {game_name} and it's been {staleness}"
        if completion is not None and completion.kind == "achievements":
            fallback += f" — {completion.unlocked} of {completion.total} achievements unlocked ({completion.percent}%)."
        elif completion is not None and completion.kind == "hltb":
            fallback += f" — about {completion.hours_played}h of a ~{completion.hltb_main_hours}h main story."
        else:
            fallback += " — still matches what you're into."
        return fallback


def improve_review_text(review_text: str) -> str:
    """Grammar/clarity pass on a player's own review draft.

    Unlike the other functions here, this one does NOT catch its own
    exceptions — it's triggered by an explicit "check my review" click, so
    the caller (the API endpoint) needs to know a failure happened rather
    than receive an indistinguishable-from-success echo of the input.
    """
    prompt = f"""Player's draft review:
\"\"\"{review_text}\"\"\"

Task: Rewrite ONLY to fix grammar, spelling, and awkward phrasing.
Rules:
- Preserve the player's own opinions, tone, and meaning exactly — do not add, remove, soften, or exaggerate any claim they didn't make
- Do not add new details, comparisons, or praise/criticism they didn't write
- Keep it roughly the same length
- Return ONLY the corrected review text — no preamble, quotes, or explanation"""

    client = _get_client()
    response = client.chat(
        model=_resolve_model(),
        messages=[
            {
                "role": "system",
                "content": "You are a careful copy editor. You fix grammar and clarity without changing meaning, tone, or opinions.",
            },
            {"role": "user", "content": prompt},
        ],
        options={"temperature": 0.2, "num_predict": 600},
    )
    return response["message"]["content"].strip()


def chat(message: str, context_games: Optional[list] = None) -> str:
    """General gaming Q&A with optional game context."""
    context_str = ""
    if context_games:
        game_names = [g.name for g in context_games if g]
        context_str = f"\nPlayer's top games for context: {', '.join(game_names[:10])}"

    try:
        client = _get_client()
        response = client.chat(
            model=_resolve_model(),
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT + context_str},
                {"role": "user", "content": message},
            ],
            options={"temperature": 0.8, "num_predict": 500},
        )
        return response["message"]["content"].strip()
    except Exception as e:
        return f"Sorry, I couldn't process that request. Is Ollama running at {settings.ollama_base_url}?"


def mood_search(
    query: str,
    player_profile: Optional[dict] = None,
) -> str:
    """Mood-based game search that prioritises the player's own backlog.

    player_profile keys:
      backlog: list of (name, genres_str) — unplayed games the player owns
      played:  list of (name, hours)     — already played (exclude from suggestions)
      favorites: list of names
    """
    profile_lines = []
    played_names: set[str] = set()

    if player_profile:
        if player_profile.get("played"):
            played_str = ", ".join(
                f"{name} ({hours}h)" for name, hours in player_profile["played"][:8]
            )
            profile_lines.append(f"Already played: {played_str}")
            played_names = {n for n, _ in player_profile["played"]}

        if player_profile.get("favorites"):
            profile_lines.append(f"Favorites: {', '.join(player_profile['favorites'][:5])}")

        if player_profile.get("backlog"):
            backlog_items = [
                f"{name} [{genres}]" if genres else name
                for name, genres in player_profile["backlog"][:30]
            ]
            profile_lines.append(
                "Unplayed games they already own (backlog):\n" + "\n".join(f"  • {x}" for x in backlog_items)
            )

    profile_block = "\n".join(profile_lines)

    prompt = f"""Player profile:
{profile_block if profile_block else "No library data available."}

Mood request: "{query}"

Instructions:
1. Check the backlog list first. If any backlog games match the mood, list them with "(in your backlog ✓)" so the player knows they already own it.
2. If fewer than 3 backlog games match, suggest additional games they could purchase to fill the gap — do NOT re-suggest anything from "Already played".
3. Return 3–5 results total, backlog matches first.
4. For each entry: **Game Name** — one sentence on why it fits the mood.
5. Use a simple numbered list. No headers, no markdown sections."""

    try:
        client = _get_client()
        response = client.chat(
            model=_resolve_model(),
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            options={"temperature": 0.85, "num_predict": 500},
        )
        return response["message"]["content"].strip()
    except Exception:
        return "Our AI assistant is taking a break right now. Please try again in a moment."
