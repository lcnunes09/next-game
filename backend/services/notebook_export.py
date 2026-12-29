"""
NotebookLM knowledge base export builder (see specs/notebook-export.md).

Assembles a single secret-free Markdown document (automatically split into
~500 KB parts when large) covering project overview & recommendation logic,
the user's multi-platform gaming library and verbatim notes/reviews, taste
profile and observed library patterns, recommendation history & feedback, and
chronological chat conversations.

Used by both the standalone CLI (`scripts/export_for_notebook.py`) and the
real-time FastAPI export endpoints (`backend/api/export.py`).
"""
from __future__ import annotations

import json
import logging
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from sqlalchemy.orm import Session, joinedload

import platforms
from config import get_settings
from models import (
    ChatFeedback,
    ChatGlossaryEntry,
    ChatSession,
    ChatTurn,
    Game,
    ModelPerformance,
    PlatformAccount,
    RankerEvalRun,
    RankingConfig,
    Recommendation,
    RecommendationDelivered,
    RecommendationFeedback,
    RecommendationInteracted,
    RecommendationOutcome,
    SwitchPlayDay,
    User,
    UserGame,
    UserProfile,
    UserReview,
    UserWishlist,
)
from recommender.hybrid import (
    HIGH_RATING_THRESHOLD,
    MAX_SEED_GAMES,
    MIN_PLAYTIME_SEED,
    SCORING_POOL_SIZE,
    WISHLIST_IMPLICIT_SCORE,
    RankingWeights,
)
from services import patterns as patterns_service
from services.questionnaire import QUESTIONNAIRE
from services.taste_profile import (
    build_ratings_summary,
    build_taste_profile_summary,
    compute_feedback_stats,
)

logger = logging.getLogger(__name__)

BASE_FILENAME = "next-game-notebook-export"
DEFAULT_MAX_PART_BYTES = 500 * 1024
MIN_EXACT_SECRET_LEN = 12

ProgressCallback = Callable[[int, str], None]

_STATUS_ORDER: tuple[tuple[str, str], ...] = (
    ("playing", "Playing"),
    ("played", "Played / Completed"),
    ("paused", "Paused"),
    ("abandoned", "Abandoned"),
    ("backlog", "Backlog"),
)

_WEBSITE_ROUTES: tuple[tuple[str, str], ...] = (
    ("/library", "Unified multi-platform library grid with virtual scrolling, search, status tabs, favorites, ratings, notes, hidden toggle, and manual copy/format tracking (digital/physical)."),
    ("/recommendations", "Backlog-first recommendations with match scores, HowLongToBeat times, diversity badges, comparison strength, RAG-grounded AI explanations, and Mood Search."),
    ("/catalog", "Discover catalog of unowned IGDB games matched against the user's taste profile, with option to add games by IGDB or Steam link."),
    ("/wishlist", "Pinned Discover games the user wants to play later, with intended platform tracking."),
    ("/chat", "Local AI gaming assistant with persistent threads, grounded library facts, hallucination guardrails, custom glossary support, and thumbs/correction feedback."),
    ("/stats", "Library totals, playtime distribution, most played games, favorite genres, and achievement/trophy progress."),
    ("/insights", "Explainability view showing What I've Learned (inferred taste profile), Feedback History (likes/dislikes, ratings & reviews), and data-driven Library Patterns."),
    ("/wrap-up", "Truthful annual Year Wrap-Up grounded in dated play changes, Switch play days, and unlock dates (using the user's configured time zone)."),
    ("/settings", "Account, platform linking (Steam/Xbox/PSN/Nintendo Switch), subscription catalogs, hidden games, categories, performance panel, master database, AI dataset/RAG, chat learning, time zone, and NotebookLM export."),
)

# Defense-in-depth scrubbing patterns for secrets, tokens, URLs, and emails.
_CONN_STR_RE = re.compile(r"\b(?:postgres(?:ql)?|redis|rediss|mysql|mongodb(?:\+srv)?|amqp)://[^\s<>\"')]+", re.IGNORECASE)
_BEARER_RE = re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{20,}", re.IGNORECASE)
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")
_OP_REF_RE = re.compile(r"\bop://[^\s<>\"')]+", re.IGNORECASE)
_STEAM_PROFILE_RE = re.compile(r"https?://(?:www\.)?steamcommunity\.com/(?:profiles|id)/[A-Za-z0-9_.-]+/?", re.IGNORECASE)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


@dataclass(frozen=True)
class ExportFile:
    filename: str
    content: str
    size_bytes: int


@dataclass(frozen=True)
class ExportStats:
    game_count: int
    wishlist_count: int
    review_count: int
    note_count: int
    recommendation_count: int
    feedback_count: int
    chat_session_count: int
    chat_message_count: int


@dataclass(frozen=True)
class NotebookExportResult:
    generated_at: str
    total_bytes: int
    files: list[ExportFile]
    stats: ExportStats


def _emit(progress_cb: ProgressCallback | None, pct: int, step: str) -> None:
    if progress_cb is not None:
        progress_cb(max(0, min(100, int(pct))), step)


def _fmt_date(dt: Optional[datetime]) -> str:
    if dt is None:
        return "—"
    return dt.strftime("%Y-%m-%d")


def _fmt_hours(minutes: Optional[int]) -> str:
    if minutes is None:
        return "—"
    if minutes == 0:
        return "0h"
    return f"{minutes / 60.0:.1f}h"


def _fmt_hltb(game: Optional[Game]) -> str:
    if game is None:
        return "—"
    parts: list[str] = []
    if game.hltb_main:
        parts.append(f"Main {game.hltb_main:.1f}h")
    if game.hltb_extra:
        parts.append(f"Extra {game.hltb_extra:.1f}h")
    if game.hltb_completionist:
        parts.append(f"100% {game.hltb_completionist:.1f}h")
    elif game.hltb_coop:
        parts.append(f"Co-op {game.hltb_coop:.1f}h")
    return " / ".join(parts) if parts else "—"


def _md_cell(value: Any) -> str:
    """Escape pipes and collapse newlines so Markdown table rows stay intact."""
    if value is None:
        return "—"
    text = str(value).strip()
    if not text:
        return "—"
    text = text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    text = text.replace("|", "\\|")
    return text


def _collect_secret_values(db: Session, user_id: int) -> tuple[set[str], set[str]]:
    """
    Gather exact secret values from Settings and platform_user_ids for the user
    so they can be scrubbed even if pasted into notes or chat messages.
    Never returns OAuth tokens or queries profile/avatar URLs.
    """
    secrets: set[str] = set()
    try:
        s = get_settings()
        candidates = (
            s.steam_api_key,
            s.igdb_client_id,
            s.igdb_client_secret,
            s.xbox_client_id,
            s.xbox_client_secret,
            s.auth_secret,
            s.api_secret_key,
            s.token_encryption_key,
            s.database_url,
        )
        for val in candidates:
            if not val:
                continue
            for piece in str(val).replace(",", "\n").splitlines():
                cleaned = piece.strip()
                if len(cleaned) >= MIN_EXACT_SECRET_LEN:
                    secrets.add(cleaned)
    except Exception:
        logger.debug("Settings unavailable during export sanitization")

    account_ids: set[str] = set()
    rows = (
        db.query(PlatformAccount.platform_user_id)
        .filter(PlatformAccount.user_id == user_id)
        .all()
    )
    for (uid,) in rows:
        if uid and len(uid.strip()) >= 5:
            account_ids.add(uid.strip())

    return secrets, account_ids


def sanitize_export_text(
    text: str,
    exact_secrets: set[str] | None = None,
    account_ids: set[str] | None = None,
) -> str:
    """Scrub secrets, connection strings, tokens, emails, and account IDs."""
    result = text
    # URL/pattern redaction runs before exact ID substitution so Steam profile
    # URLs are redacted whole instead of leaving the prefix around a marker.
    result = _CONN_STR_RE.sub("[REDACTED_URL]", result)
    result = _OP_REF_RE.sub("[REDACTED_SECRET_REF]", result)
    result = _BEARER_RE.sub("Bearer [REDACTED_TOKEN]", result)
    result = _JWT_RE.sub("[REDACTED_JWT]", result)
    result = _STEAM_PROFILE_RE.sub("[REDACTED_PROFILE_URL]", result)
    result = _EMAIL_RE.sub("[REDACTED_EMAIL]", result)

    # Longest first prevents partial matches from leaving trailing secret fragments.
    for secret in sorted(exact_secrets or (), key=len, reverse=True):
        if secret in result:
            result = result.replace(secret, "[REDACTED_SECRET]")
    for acc_id in sorted(account_ids or (), key=len, reverse=True):
        if acc_id in result:
            result = result.replace(acc_id, "[REDACTED_ACCOUNT_ID]")

    return result


def _discover_repo_root() -> Optional[Path]:
    here = Path(__file__).resolve()
    for candidate in (here.parents[2], Path.cwd()):
        if (candidate / "specs").is_dir():
            return candidate
    return None


def _read_specs_summary(repo_root: Optional[Path]) -> list[str]:
    """Read spec titles and statuses from specs/*.md when available on disk."""
    if repo_root is None:
        return []
    specs_dir = repo_root / "specs"
    if not specs_dir.is_dir():
        return []

    lines: list[str] = []
    for path in sorted(specs_dir.glob("*.md")):
        if path.name in {"TEMPLATE.md", "README.md"}:
            continue
        try:
            head = path.read_text(encoding="utf-8", errors="ignore")[:800]
        except OSError:
            continue
        title = path.stem
        status = "unknown"
        for raw_line in head.splitlines():
            stripped = raw_line.strip()
            if stripped.startswith("# "):
                title = stripped[2:].removeprefix("Spec:").strip()
            elif stripped.lower().startswith("> **status**:"):
                status = stripped.split(":", 1)[1].strip().strip("`")
        if status in {"in-progress", "evolving", "review", "draft", "approved"}:
            lines.append(f"- **{title}** (`specs/{path.name}`) — status: `{status}`")
    return lines


def _build_section_overview(
    user: User,
    db: Session,
    profile: Optional[UserProfile],
    generated_at: str,
    repo_root: Optional[Path],
) -> str:
    out: list[str] = [
        "# NextGame — Personal Gaming Profile & Knowledge Base",
        "",
        f"> Exported on: {generated_at} UTC  ",
        "> Scope: Single-user personal gaming companion (sanitized; no secrets, tokens, emails, or account IDs).",
        "",
        "## 1. Project Overview & Site Content",
        "",
        "### App Purpose & Architecture",
        "- **Name:** NextGame",
        "- **Purpose:** Local-first, single-user personal gaming companion that unifies game libraries across PC and consoles, enriches games with IGDB metadata and HowLongToBeat times, runs a backlog-first ML recommendation pipeline, and provides a locally hosted AI gaming assistant.",
        "- **Frontend:** Next.js 15 (App Router), React 19, TypeScript, Tailwind CSS, Radix UI, Framer Motion, `@tanstack/react-virtual`. All API calls pass through a server-side proxy so backend secrets never reach the browser.",
        "- **Backend:** FastAPI (Python 3.12), SQLAlchemy 2, Alembic, Pydantic v2.",
        "- **Data & Jobs:** PostgreSQL 16 (primary database), Redis 7 (cache, rate limits, Celery broker split by logical DB), Celery 5 + Celery Beat (dedicated `celery-sync` worker for user-triggered syncs).",
        "- **Local AI & Embeddings:** Ollama (local LLM) and an on-demand `embedder` microservice running `sentence-transformers` (`all-MiniLM-L6-v2`, 384-dim vectors) that unloads when idle.",
        "",
        "### Connected Platforms & Subscriptions",
    ]

    # Query only non-identifying columns from PlatformAccount.
    accounts = (
        db.query(PlatformAccount.platform, PlatformAccount.last_sync_at, PlatformAccount.linked_at)
        .filter(PlatformAccount.user_id == user.id)
        .order_by(PlatformAccount.platform)
        .all()
    )
    if accounts:
        out.append("| Platform | Linked | Last Synced |")
        out.append("|---|---|---|")
        for platform_key, last_sync, linked_at in accounts:
            out.append(
                f"| {_md_cell(platforms.label(platform_key))} | {_fmt_date(linked_at)} | {_fmt_date(last_sync)} |"
            )
    else:
        out.append("No platform accounts recorded.")

    out.append("")
    if profile is not None:
        gp = f"Yes ({profile.gamepass_tier or 'tier unspecified'})" if profile.has_gamepass else "No"
        psp = "Yes" if profile.has_ps_plus else "No"
        out.append(f"- **Xbox Game Pass:** {gp}")
        out.append(f"- **PlayStation Plus:** {psp}")
        out.append(f"- **Time zone (for Year Wrap-Up):** `{user.time_zone or 'UTC'}`")
    out.append("")

    out.append("### Main Website Pages & Features")
    out.append("| Route | Purpose |")
    out.append("|---|---|")
    for route, desc in _WEBSITE_ROUTES:
        out.append(f"| `{route}` | {desc} |")
    out.append("")

    out.append("### How the Recommendation System Works")
    active_cfg = (
        db.query(RankingConfig)
        .filter(RankingConfig.is_active.is_(True))
        .first()
    )
    if active_cfg is not None:
        w_content = active_cfg.content_weight
        w_quality = active_cfg.quality_weight
        w_novelty = active_cfg.novelty_weight
        w_learned = active_cfg.learned_weight
        cfg_label = f"`{active_cfg.version}`"
    else:
        defaults = RankingWeights()
        w_content = defaults.content
        w_quality = defaults.quality
        w_novelty = defaults.novelty
        w_learned = defaults.learned
        cfg_label = "`default (v2.0.0)`"

    out.extend([
        f"- **Active Ranking Weights ({cfg_label}):** Content similarity `{w_content:.2f}`, Quality prior `{w_quality:.2f}`, Novelty `{w_novelty:.2f}`, Learned ranker `{w_learned:.2f}`.",
        f"- **Seed Selection:** Games with ≥ `{MIN_PLAYTIME_SEED}` min playtime or personal rating ≥ `{HIGH_RATING_THRESHOLD}/10` (capped at `{MAX_SEED_GAMES}` seeds). Unplayed wishlist games contribute a modest pseudo-signal (`{WISHLIST_IMPLICIT_SCORE}`) to genre/theme preferences without affecting diversity novelty counts.",
        f"- **Candidate Scoring Pool:** Top `{SCORING_POOL_SIZE}` candidates retrieved via TF-IDF cosine similarity (genres, themes, game modes, tags) or IGDB rating fallback, blended with `all-MiniLM-L6-v2` semantic metadata embeddings.",
        "- **Implicit Game Score (`recommender/features.py`):** Logarithmic playtime `ln(1 + minutes / 30)` (with a trophy/achievement proxy when console playtime is missing), favorite boost (`+5`), rating adjustment (`>=7`: `+(r-6)*1.5`, `<=4`: `-(5-r)*1.5`), status (`played +2`, `playing +1.5`, `paused -1`, `abandoned -3`), achievement completion (`>=80% +2`, `>=50% +1`), and written review `would_recommend` (`+2` / `-2`).",
        "- **Quality Prior & Strength Indicator (`recommender/rec_strength.py`):** Combines vote-count-shrunk IGDB rating, Steam review sentiment, and HLTB length fit relative to typical playtime. The 0–100 Strength badge also incorporates questionnaire match.",
        "- **Diversity & Rotation:** Maximal Marginal Relevance (MMR) reranking controlled by the user's `exploration_preference` slider, plus repeat-delivery penalties over recent batches so unpicked recommendations rotate.",
        "- **AI Explanations & RAG:** Taste-profile queries retrieve semantically similar positive and critical Steam community reviews from `game_reviews` (`all-MiniLM-L6-v2`), pass them to local Ollama, and verify generated sentences against grounding checks (cross-attribution and numeric claims).",
        "- **Grounded Chat:** Fact selectors pull exact counts, titles, ratings, and playtimes from the library before asking Ollama to phrase the answer; a grounding guard drops unsupported claims or falls back to plain facts.",
    ])

    if profile is not None:
        out.append(
            f"- **Current User Tuning:** `exploration_preference` = `{profile.exploration_preference:.2f}` (0 = max diversity, 1 = max relevance), `taste_recency_emphasis` = `{profile.taste_recency_emphasis:.2f}` (0 = lifetime hours/ratings, 1 = emphasize recent play)."
        )

    latest_eval = (
        db.query(RankerEvalRun)
        .filter(RankerEvalRun.user_id == user.id)
        .order_by(RankerEvalRun.created_at.desc())
        .first()
    )
    if latest_eval is not None:
        ndcg = f"{latest_eval.candidate_ndcg_10:.3f}" if latest_eval.candidate_ndcg_10 is not None else "—"
        out.append(
            f"- **Latest Ranker Evaluation ({_fmt_date(latest_eval.created_at)}):** outcome `{latest_eval.outcome}`, trigger `{latest_eval.trigger}`, samples `{latest_eval.n_samples or 0}`, NDCG@10 `{ndcg}`."
        )

    latest_perf = (
        db.query(ModelPerformance)
        .filter(ModelPerformance.user_id == user.id)
        .order_by(ModelPerformance.created_at.desc())
        .first()
    )
    if latest_perf is not None:
        ece = f"{latest_perf.ece:.3f}" if latest_perf.ece is not None else "—"
        out.append(
            f"- **Latest Calibration Metric ({_fmt_date(latest_perf.created_at)}):** `{latest_perf.metric_name}`, samples `{latest_perf.sample_count}`, ECE `{ece}`."
        )

    active_specs = _read_specs_summary(repo_root)
    if active_specs:
        out.extend(["", "### Planned / In-Progress Improvements (from `specs/`)"])
        out.extend(active_specs)

    out.append("")
    return "\n".join(out)


def _format_achievements(ug: UserGame) -> str:
    parts: list[str] = []
    if ug.achievement_count and ug.achievement_count > 0:
        unlocked = ug.achievement_unlocked or 0
        pct = round(100.0 * unlocked / ug.achievement_count)
        text = f"{unlocked}/{ug.achievement_count} ({pct}%)"
        if ug.completed_at:
            text += f" [100% on {_fmt_date(ug.completed_at)}]"
        parts.append(text)
    elif ug.achievement_score and ug.achievement_score > 0:
        parts.append(f"{ug.achievement_score:.0f}%")

    for src in sorted(ug.sources or [], key=lambda s: s.platform):
        if src.points_earned is not None or src.points_total is not None:
            earned = src.points_earned if src.points_earned is not None else 0
            total = src.points_total if src.points_total is not None else 0
            if total > 0 or earned > 0:
                unit = "G" if src.platform == platforms.XBOX else "pts"
                parts.append(f"{platforms.label(src.platform)} {earned}/{total}{unit}")
    return "; ".join(parts) if parts else "—"


def _format_platforms(ug: UserGame) -> str:
    if not ug.sources:
        return "—"
    labels: list[str] = []
    for src in sorted(ug.sources, key=lambda s: (s.platform, s.format or "")):
        base = platforms.label(src.platform)
        if src.format == "physical":
            base += " (phys)"
        if base not in labels:
            labels.append(base)
    return ", ".join(labels)


def _format_game_flags(
    ug: UserGame,
    review: Optional[UserReview],
    feedback_types: set[str],
) -> str:
    flags: list[str] = []
    if ug.is_favorite:
        flags.append("Favorite")
    if ug.hidden:
        flags.append("Hidden")
    if ug.status_locked:
        flags.append("Locked")
    if review is not None:
        if review.would_recommend is True:
            flags.append("Would rec")
        elif review.would_recommend is False:
            flags.append("Would not rec")
    if "like" in feedback_types:
        flags.append("Rec liked")
    if "dislike" in feedback_types:
        flags.append("Rec disliked")
    if "dismiss" in feedback_types:
        flags.append("Rec dismissed")
    return ", ".join(flags) if flags else "—"


def _build_section_library(
    user: User,
    db: Session,
    progress_cb: ProgressCallback | None,
) -> tuple[str, list[UserGame], dict[int, UserReview], dict[int, set[str]], list[UserWishlist], int]:
    user_games = (
        db.query(UserGame)
        .options(joinedload(UserGame.game), joinedload(UserGame.sources))
        .filter(UserGame.user_id == user.id)
        .all()
    )
    user_games = [ug for ug in user_games if ug.game is not None]
    user_games.sort(key=lambda ug: (-(ug.playtime_minutes or 0), ug.game.name.lower()))

    reviews_list = (
        db.query(UserReview)
        .filter(UserReview.user_id == user.id)
        .all()
    )
    reviews_by_game: dict[int, UserReview] = {r.game_id: r for r in reviews_list}

    active_fb = (
        db.query(RecommendationFeedback.game_id, RecommendationFeedback.feedback_type)
        .filter(
            RecommendationFeedback.user_id == user.id,
            RecommendationFeedback.removed_at.is_(None),
        )
        .all()
    )
    fb_by_game: dict[int, set[str]] = defaultdict(set)
    for game_id, fb_type in active_fb:
        fb_by_game[game_id].add(fb_type)

    wishlist_items = (
        db.query(UserWishlist)
        .options(joinedload(UserWishlist.game))
        .filter(UserWishlist.user_id == user.id)
        .order_by(UserWishlist.created_at.desc())
        .all()
    )
    wishlist_items = [w for w in wishlist_items if w.game is not None]

    switch_days_rows = (
        db.query(SwitchPlayDay.game_id)
        .filter(SwitchPlayDay.user_id == user.id)
        .all()
    )
    switch_day_counts = Counter(gid for (gid,) in switch_days_rows)

    active_games = [ug for ug in user_games if not ug.hidden]
    hidden_games = [ug for ug in user_games if ug.hidden]
    total_minutes = sum(ug.playtime_minutes or 0 for ug in active_games)

    platform_games: dict[str, set[int]] = defaultdict(set)
    platform_minutes: dict[str, int] = defaultdict(int)
    platform_physical: dict[str, int] = defaultdict(int)
    for ug in active_games:
        for src in ug.sources or []:
            label = platforms.label(src.platform)
            platform_games[label].add(ug.game_id)
            if src.playtime_minutes:
                platform_minutes[label] += src.playtime_minutes
            if src.format == "physical":
                platform_physical[label] += 1

    status_counts = Counter(ug.status or "backlog" for ug in active_games)
    genre_hours: dict[str, float] = defaultdict(float)
    genre_counts: Counter[str] = Counter()
    for ug in active_games:
        hours = (ug.playtime_minutes or 0) / 60.0
        for g in ug.game.genres or []:
            genre_counts[g] += 1
            genre_hours[g] += hours

    out: list[str] = [
        "## 2. My Gaming Library & Play History (All Platforms)",
        "",
        "### Library Summary",
        f"- **Total active games:** {len(active_games)} (plus {len(hidden_games)} hidden, {len(wishlist_items)} wishlisted)",
        f"- **Total recorded playtime:** {total_minutes / 60.0:,.1f}h",
        f"- **Games with personal ratings:** {sum(1 for ug in user_games if ug.personal_rating is not None)}",
        f"- **Favorites:** {sum(1 for ug in user_games if ug.is_favorite)}",
        f"- **Written reviews:** {len(reviews_list)}",
        f"- **Personal notes:** {sum(1 for ug in user_games if ug.notes and ug.notes.strip())}",
        "",
    ]

    if platform_games:
        out.append("#### Breakdown by Platform")
        out.append("| Platform | Owned Copies/Games | Recorded Hours | Physical Copies |")
        out.append("|---|---|---|---|")
        for label in sorted(platform_games, key=lambda k: (-len(platform_games[k]), k)):
            out.append(
                f"| {_md_cell(label)} | {len(platform_games[label])} | {platform_minutes[label] / 60.0:,.1f}h | {platform_physical[label]} |"
            )
        out.append("")

    out.append("#### Breakdown by Status")
    out.append("| Status | Count |")
    out.append("|---|---|")
    for status_key, status_label in _STATUS_ORDER:
        out.append(f"| {status_label} | {status_counts.get(status_key, 0)} |")
    if hidden_games:
        out.append(f"| Hidden | {len(hidden_games)} |")
    out.append("")

    if genre_counts:
        out.append("#### Top Genres (by recorded hours)")
        out.append("| Genre | Games | Recorded Hours |")
        out.append("|---|---|---|")
        for genre, hours in sorted(genre_hours.items(), key=lambda kv: (-kv[1], -genre_counts[kv[0]]))[:12]:
            out.append(f"| {_md_cell(genre)} | {genre_counts[genre]} | {hours:,.1f}h |")
        out.append("")

    most_played = [ug for ug in active_games if (ug.playtime_minutes or 0) > 0][:15]
    if most_played:
        out.append("#### Most Played Games")
        for i, ug in enumerate(most_played, start=1):
            rating = f" — {ug.personal_rating}/10" if ug.personal_rating is not None else ""
            out.append(f"{i}. **{ug.game.name}** ({_fmt_hours(ug.playtime_minutes)}, {_format_platforms(ug)}{rating})")
        out.append("")

    highest_rated = sorted(
        [ug for ug in user_games if ug.personal_rating is not None or ug.is_favorite],
        key=lambda ug: (-(ug.personal_rating or 0), not ug.is_favorite, -(ug.playtime_minutes or 0)),
    )[:15]
    if highest_rated:
        out.append("#### Highest Rated & Favorites")
        for ug in highest_rated:
            rating = f"{ug.personal_rating}/10" if ug.personal_rating is not None else "unrated"
            fav = " ★" if ug.is_favorite else ""
            out.append(f"- **{ug.game.name}**{fav} — {rating} ({ug.status}, {_fmt_hours(ug.playtime_minutes)})")
        out.append("")

    recently_played = sorted(
        [ug for ug in active_games if ug.last_played is not None],
        key=lambda ug: ug.last_played,  # type: ignore[arg-type,return-value]
        reverse=True,
    )[:15]
    if recently_played:
        out.append("#### Recently Played")
        for ug in recently_played:
            out.append(
                f"- **{ug.game.name}** — last played {_fmt_date(ug.last_played)} ({_fmt_hours(ug.playtime_minutes)}, {ug.status})"
            )
        out.append("")

    out.append("### All Recorded Games (Grouped by Status)")
    out.append("")

    grouped: dict[str, list[UserGame]] = defaultdict(list)
    for ug in active_games:
        grouped[ug.status or "backlog"].append(ug)

    sections: list[tuple[str, list[UserGame]]] = [
        (label, grouped.get(key, [])) for key, label in _STATUS_ORDER
    ]
    extra_keys = sorted(k for k in grouped if k not in {s[0] for s in _STATUS_ORDER})
    for k in extra_keys:
        sections.append((k.title(), grouped[k]))
    if hidden_games:
        sections.append(("Hidden", hidden_games))

    total_rows = max(len(user_games), 1)
    processed = 0
    for section_label, rows in sections:
        if not rows:
            continue
        out.append(f"#### {section_label} ({len(rows)})")
        out.append("| Title | Platform(s) | Hours | Achievements / Trophies | Last Played | My Rating | Flags | Genres / Themes / Tags / HLTB |")
        out.append("|---|---|---|---|---|---|---|---|")
        for ug in rows:
            game = ug.game
            review = reviews_by_game.get(ug.game_id)
            meta_parts: list[str] = []
            if game.genres:
                meta_parts.append("Genres: " + ", ".join(game.genres[:4]))
            if game.themes:
                meta_parts.append("Themes: " + ", ".join(game.themes[:3]))
            if game.steam_tags:
                meta_parts.append("Tags: " + ", ".join(game.steam_tags[:4]))
            hltb = _fmt_hltb(game)
            if hltb != "—":
                meta_parts.append(f"HLTB: {hltb}")
            if switch_day_counts.get(ug.game_id):
                meta_parts.append(f"Switch play days: {switch_day_counts[ug.game_id]}")
            rating_str = f"{ug.personal_rating}/10" if ug.personal_rating is not None else "—"
            out.append(
                "| "
                + " | ".join([
                    _md_cell(game.name),
                    _md_cell(_format_platforms(ug)),
                    _fmt_hours(ug.playtime_minutes),
                    _md_cell(_format_achievements(ug)),
                    _fmt_date(ug.last_played),
                    rating_str,
                    _md_cell(_format_game_flags(ug, review, fb_by_game.get(ug.game_id, set()))),
                    _md_cell("; ".join(meta_parts) if meta_parts else "—"),
                ])
                + " |"
            )
            processed += 1
            if processed % 100 == 0:
                sub_pct = 35 + int(20 * (processed / total_rows))
                _emit(progress_cb, sub_pct, f"Exporting library games ({processed}/{len(user_games)})")
        out.append("")

    # Dedicated verbatim blocks so multi-line personal prose is never flattened.
    note_or_review_ids = sorted(
        {ug.game_id for ug in user_games if ug.notes and ug.notes.strip()}
        | set(reviews_by_game.keys())
    )
    ug_by_game_id = {ug.game_id: ug for ug in user_games}
    note_count = sum(1 for ug in user_games if ug.notes and ug.notes.strip())

    if note_or_review_ids:
        out.append("### My Personal Notes & Written Reviews (Verbatim)")
        out.append("")
        missing_game_ids = [gid for gid in note_or_review_ids if gid not in ug_by_game_id]
        extra_games = (
            {g.id: g for g in db.query(Game).filter(Game.id.in_(missing_game_ids)).all()}
            if missing_game_ids
            else {}
        )
        entries = []
        for gid in note_or_review_ids:
            ug = ug_by_game_id.get(gid)
            g = ug.game if ug else extra_games.get(gid)
            if g is None:
                continue
            entries.append((g.name, ug, reviews_by_game.get(gid)))
        entries.sort(key=lambda item: item[0].lower())

        for name, ug, review in entries:
            out.append(f"#### {name}")
            meta: list[str] = []
            if ug is not None:
                meta.append(f"Status: {ug.status}")
                meta.append(f"Playtime: {_fmt_hours(ug.playtime_minutes)}")
                if ug.personal_rating is not None:
                    meta.append(f"Rating: {ug.personal_rating}/10")
            elif review is not None and review.rating is not None:
                meta.append(f"Rating: {review.rating}/10")
            if review is not None and review.would_recommend is not None:
                meta.append(f"Would recommend: {'Yes' if review.would_recommend else 'No'}")
            if review is not None and review.updated_at:
                meta.append(f"Reviewed: {_fmt_date(review.updated_at)}")
            if meta:
                out.append("*" + " · ".join(meta) + "*")
                out.append("")
            if ug is not None and ug.notes and ug.notes.strip():
                out.append("**Notes:**")
                out.append(ug.notes)
                out.append("")
            if review is not None and review.review_text and review.review_text.strip():
                out.append("**Review:**")
                out.append(review.review_text)
                out.append("")

    if wishlist_items:
        out.append(f"### Wishlist ({len(wishlist_items)})")
        out.append("| Title | Intended Platform | Added | IGDB Rating | HLTB | Genres / Themes |")
        out.append("|---|---|---|---|---|---|")
        for w in wishlist_items:
            g = w.game
            intended = platforms.label(w.intended_platform) if w.intended_platform else "Undecided"
            igdb_r = f"{g.igdb_rating:.0f}/100" if g.igdb_rating is not None else "—"
            gt_parts: list[str] = []
            if g.genres:
                gt_parts.append(", ".join(g.genres[:4]))
            if g.themes:
                gt_parts.append(", ".join(g.themes[:3]))
            out.append(
                "| "
                + " | ".join([
                    _md_cell(g.name),
                    _md_cell(intended),
                    _fmt_date(w.created_at),
                    igdb_r,
                    _md_cell(_fmt_hltb(g)),
                    _md_cell("; ".join(gt_parts) if gt_parts else "—"),
                ])
                + " |"
            )
        out.append("")

    return "\n".join(out), user_games, reviews_by_game, fb_by_game, wishlist_items, note_count


def _build_section_taste(
    user: User,
    db: Session,
    profile: Optional[UserProfile],
    user_games: list[UserGame],
    reviews_by_game: dict[int, UserReview],
    fb_by_game: dict[int, set[str]],
) -> str:
    out: list[str] = ["## 3. Taste Profile & Preferences", ""]

    out.append("### Explicit Profile & Questionnaire")
    if profile is not None:
        if profile.taste_description and profile.taste_description.strip():
            out.append("**My Taste Description (Verbatim):**")
            out.append(profile.taste_description)
            out.append("")
        out.append(f"- **Exploration preference:** `{profile.exploration_preference:.2f}` (0 = more diverse, 1 = more relevant)")
        out.append(f"- **Recency emphasis:** `{profile.taste_recency_emphasis:.2f}` (0 = lifetime hours/ratings, 1 = recent play)")
        if profile.questionnaire_completed_at:
            out.append(f"- **Questionnaire completed:** {_fmt_date(profile.questionnaire_completed_at)}")
        out.append("")

        if profile.questionnaire_responses:
            try:
                decoded = json.loads(profile.questionnaire_responses)
            except (TypeError, ValueError):
                decoded = {}
            if isinstance(decoded, dict) and decoded:
                q_by_id = {q.id: q for q in QUESTIONNAIRE}
                out.append("#### Questionnaire Answers")
                for q in QUESTIONNAIRE:
                    val = decoded.get(q.id)
                    if val is None or val == [] or val == "":
                        continue
                    display = ", ".join(str(v) for v in val) if isinstance(val, list) else str(val)
                    if q.type == "scale":
                        display = f"{display}/{q.max_value}"
                    out.append(f"- **{q.text}** — {display}")
                for extra_key, extra_val in decoded.items():
                    if extra_key not in q_by_id and extra_val is not None:
                        out.append(f"- **{extra_key}** — {extra_val}")
                out.append("")
    else:
        out.append("No explicit taste profile has been configured yet.")
        out.append("")

    glossary = (
        db.query(ChatGlossaryEntry)
        .filter(ChatGlossaryEntry.user_id == user.id)
        .order_by(ChatGlossaryEntry.phrase)
        .all()
    )
    if glossary:
        out.append("### Personal Chat Glossary")
        out.append("| Phrase | Kind | Target |")
        out.append("|---|---|---|")
        for entry in glossary:
            target = entry.target or (f"game#{entry.game_id}" if entry.game_id else "—")
            out.append(f"| {_md_cell(entry.phrase)} | {entry.kind} | {_md_cell(target)} |")
        out.append("")

    out.append("### Inferred Taste Summary (From Play History & Signals)")
    try:
        taste = build_taste_profile_summary(user, db)
        ph = taste.play_history
        out.append(f"- {ph.note}")
        if ph.top_genres:
            out.append("- **Top genres:**")
            for g in ph.top_genres:
                out.append(f"  - **{g.name}** (examples: {', '.join(g.example_games)})")
        if ph.top_themes:
            out.append("- **Top themes:**")
            for t in ph.top_themes:
                out.append(f"  - **{t.name}** (examples: {', '.join(t.example_games)})")
    except Exception:
        logger.warning("Taste profile summary unavailable during notebook export", exc_info=True)
        out.append("Inferred taste summary could not be computed for this snapshot.")
    out.append("")

    try:
        fb_stats = compute_feedback_stats(user, db)
        ratings_summary = build_ratings_summary(user, db)
        out.append("### Explicit Feedback & Rating Drivers")
        out.append(f"- **Recommendation verdicts:** {fb_stats.total_likes} likes, {fb_stats.total_dislikes} dislikes")
        out.append(
            f"- **Ratings & reviews:** {ratings_summary.rated_count} ratings"
            + (f" (avg {ratings_summary.avg_rating:.1f}/10)" if ratings_summary.avg_rating is not None else "")
            + f", {ratings_summary.reviews_written} reviews ({ratings_summary.would_recommend_count} would recommend, {ratings_summary.would_not_recommend_count} would not)"
        )
        if fb_stats.liked_genres:
            out.append("- **Liked genres:** " + ", ".join(f"{x['genre']} ({x['count']})" for x in fb_stats.liked_genres))
        if fb_stats.disliked_genres:
            out.append("- **Disliked genres:** " + ", ".join(f"{x['genre']} ({x['count']})" for x in fb_stats.disliked_genres))
        if fb_stats.liked_themes:
            out.append("- **Liked themes:** " + ", ".join(f"{x['theme']} ({x['count']})" for x in fb_stats.liked_themes))
        if fb_stats.disliked_themes:
            out.append("- **Disliked themes:** " + ", ".join(f"{x['theme']} ({x['count']})" for x in fb_stats.disliked_themes))
        if fb_stats.liked_developers:
            out.append("- **Liked developers:** " + ", ".join(f"{x['developer']} ({x['count']})" for x in fb_stats.liked_developers))
        if fb_stats.disliked_developers:
            out.append("- **Disliked developers:** " + ", ".join(f"{x['developer']} ({x['count']})" for x in fb_stats.disliked_developers))
    except Exception:
        logger.warning("Feedback stats unavailable during notebook export", exc_info=True)
    out.append("")

    out.append("### Observed Library Patterns")
    try:
        pat = patterns_service.build_patterns(user, db)
        findings = [
            ("Length vs. Finishing", pat.length_vs_finishing),
            ("Shelved Playing List", pat.shelved_playing),
            ("Unopened Backlog", pat.never_played),
            ("Rating Scale", pat.rating_scale),
            ("You vs. Critics", pat.rating_scale.vs_critics),
            ("Hours vs. Rating", pat.hours_vs_love),
            ("Questionnaire Reality Check", pat.reality_check),
            ("Developer Loyalty & Release Eras", pat.loyalty_and_era),
        ]
        for title, finding in findings:
            out.append(f"#### {title} (`{finding.status}`)")
            out.append(f"- {finding.headline}")
            if getattr(finding, "note", None):
                out.append(f"- *{finding.note}*")
            if title == "Developer Loyalty & Release Eras" and pat.loyalty_and_era.developers:
                devs = ", ".join(
                    f"{d.developer} ({d.games} games, {d.hours:.1f}h)"
                    for d in pat.loyalty_and_era.developers[:8]
                )
                out.append(f"- **Frequent developers:** {devs}")
            if title == "Questionnaire Reality Check" and pat.reality_check.rows:
                for row in pat.reality_check.rows:
                    out.append(f"  - **{row.label}** ({row.verdict}): stated \"{row.stated}\" — {row.observed}")
            out.append("")
    except Exception:
        logger.warning("Library patterns unavailable during notebook export", exc_info=True)
        out.append("Observed library patterns could not be computed for this snapshot.")
        out.append("")

    # Factual loved vs disliked/abandoned comparison derived strictly from stored rows.
    loved = [
        ug for ug in user_games
        if (ug.personal_rating is not None and ug.personal_rating >= 8)
        or ug.is_favorite
        or (reviews_by_game.get(ug.game_id) is not None and reviews_by_game[ug.game_id].would_recommend is True)
        or "like" in fb_by_game.get(ug.game_id, set())
    ]
    disliked_or_dropped = [
        ug for ug in user_games
        if ug.status == "abandoned"
        or (ug.personal_rating is not None and ug.personal_rating <= 5)
        or (reviews_by_game.get(ug.game_id) is not None and reviews_by_game[ug.game_id].would_recommend is False)
        or "dislike" in fb_by_game.get(ug.game_id, set())
    ]

    out.append("### Loved / Liked vs. Disliked / Abandoned Games")
    if loved:
        loved_genres = Counter(g for ug in loved for g in (ug.game.genres or []))
        loved_themes = Counter(t for ug in loved for t in (ug.game.themes or []))
        out.append(f"#### Loved / Liked ({len(loved)})")
        if loved_genres:
            out.append("- **Common genres:** " + ", ".join(f"{k} ({v})" for k, v in loved_genres.most_common(8)))
        if loved_themes:
            out.append("- **Common themes:** " + ", ".join(f"{k} ({v})" for k, v in loved_themes.most_common(8)))
        names = [
            f"{ug.game.name} ({ug.personal_rating}/10)" if ug.personal_rating is not None else ug.game.name
            for ug in sorted(loved, key=lambda u: (-(u.personal_rating or 0), -(u.playtime_minutes or 0)))[:25]
        ]
        out.append("- **Games:** " + ", ".join(names))
        out.append("")

    if disliked_or_dropped:
        neg_genres = Counter(g for ug in disliked_or_dropped for g in (ug.game.genres or []))
        neg_themes = Counter(t for ug in disliked_or_dropped for t in (ug.game.themes or []))
        out.append(f"#### Disliked / Low-Rated / Abandoned ({len(disliked_or_dropped)})")
        if neg_genres:
            out.append("- **Common genres:** " + ", ".join(f"{k} ({v})" for k, v in neg_genres.most_common(8)))
        if neg_themes:
            out.append("- **Common themes:** " + ", ".join(f"{k} ({v})" for k, v in neg_themes.most_common(8)))
        details: list[str] = []
        for ug in sorted(disliked_or_dropped, key=lambda u: (u.personal_rating or 99, u.game.name.lower()))[:25]:
            reasons: list[str] = []
            if ug.status == "abandoned":
                reasons.append("abandoned")
            if ug.personal_rating is not None and ug.personal_rating <= 5:
                reasons.append(f"{ug.personal_rating}/10")
            rev = reviews_by_game.get(ug.game_id)
            if rev is not None and rev.would_recommend is False:
                reasons.append("would not rec")
            if "dislike" in fb_by_game.get(ug.game_id, set()):
                reasons.append("disliked rec")
            details.append(f"{ug.game.name} ({', '.join(reasons)})")
        out.append("- **Games:** " + ", ".join(details))
        out.append("")

    if not loved and not disliked_or_dropped:
        out.append("Not enough ratings, favorites, reviews, or abandoned games yet to compare.")
        out.append("")

    return "\n".join(out)


def _build_section_recommendations(user: User, db: Session) -> tuple[str, int, int]:
    recs = (
        db.query(Recommendation)
        .options(joinedload(Recommendation.top_similar_game))
        .filter(Recommendation.user_id == user.id)
        .order_by(Recommendation.score.desc(), Recommendation.generated_at.desc())
        .all()
    )
    feedback_rows = (
        db.query(RecommendationFeedback)
        .options(joinedload(RecommendationFeedback.game))
        .filter(RecommendationFeedback.user_id == user.id)
        .order_by(RecommendationFeedback.created_at.desc())
        .all()
    )
    delivered_count = (
        db.query(RecommendationDelivered)
        .filter(RecommendationDelivered.user_id == user.id)
        .count()
    )
    interactions = (
        db.query(RecommendationInteracted.interaction_type, Game.name, RecommendationInteracted.interacted_at)
        .join(RecommendationDelivered, RecommendationInteracted.delivered_id == RecommendationDelivered.id)
        .join(Game, RecommendationDelivered.game_id == Game.id)
        .filter(RecommendationDelivered.user_id == user.id)
        .order_by(RecommendationInteracted.interacted_at.desc())
        .all()
    )
    outcomes = (
        db.query(RecommendationOutcome, Game.name)
        .join(Game, RecommendationOutcome.game_id == Game.id)
        .filter(RecommendationOutcome.user_id == user.id)
        .order_by(RecommendationOutcome.measured_at.desc())
        .all()
    )

    out: list[str] = ["## 4. Recommendation History & Feedback", ""]

    if recs:
        out.append(f"### Current Saved Recommendations ({len(recs)})")
        out.append("| Title | Score | Content | Quality | Novelty | Diversity | Similar To | Strength | Generated |")
        out.append("|---|---|---|---|---|---|---|---|---|")
        for r in recs:
            c_score = f"{r.content_score:.3f}" if r.content_score is not None else "—"
            q_score = f"{r.quality_prior_score:.3f}" if r.quality_prior_score is not None else "—"
            n_score = f"{r.novelty_score:.3f}" if r.novelty_score is not None else "—"
            sim_name = r.top_similar_game.name if r.top_similar_game else "—"
            out.append(
                "| "
                + " | ".join([
                    _md_cell(r.name),
                    f"{(r.score or 0.0):.3f}",
                    c_score,
                    q_score,
                    n_score,
                    _md_cell(r.diversity_badge),
                    _md_cell(sim_name),
                    _md_cell(r.comparison_strength),
                    _fmt_date(r.generated_at),
                ])
                + " |"
            )
        out.append("")

        explained = [r for r in recs if r.explanation_text and r.explanation_text.strip()]
        if explained:
            out.append("#### Saved Recommendation Explanations")
            for r in explained:
                grounding = (
                    f" (grounding: {r.explanation_grounding_score:.0%})"
                    if r.explanation_grounding_score is not None
                    else ""
                )
                out.append(f"- **{r.name}**{grounding}: {r.explanation_text.strip()}")
            out.append("")
    else:
        out.append("No saved recommendations currently stored.")
        out.append("")

    active_fb = [fb for fb in feedback_rows if fb.removed_at is None]
    removed_fb = [fb for fb in feedback_rows if fb.removed_at is not None]
    if active_fb:
        out.append(f"### Explicit Recommendation Feedback ({len(active_fb)} active)")
        out.append("| Title | Feedback | Rank Position | Model Version | Date |")
        out.append("|---|---|---|---|---|")
        for fb in active_fb:
            name = fb.game.name if fb.game else f"game#{fb.game_id}"
            rank = str(fb.rank_position) if fb.rank_position is not None else "—"
            out.append(
                f"| {_md_cell(name)} | {fb.feedback_type} | {rank} | {_md_cell(fb.model_version)} | {_fmt_date(fb.created_at)} |"
            )
        out.append("")
    if removed_fb:
        out.append(f"*({len(removed_fb)} previously undone feedback entries omitted.)*")
        out.append("")

    out.append("### Delivery, Interactions & Outcomes Summary")
    out.append(f"- **Total recommendations delivered:** {delivered_count}")
    if interactions:
        by_type = Counter(t for t, _n, _d in interactions)
        out.append("- **Interactions:** " + ", ".join(f"{k}: {v}" for k, v in sorted(by_type.items())))
        recent_interacted = [
            f"{name} ({itype}, {_fmt_date(dt)})" for itype, name, dt in interactions[:20]
        ]
        out.append("- **Recent interactions:** " + "; ".join(recent_interacted))
    if outcomes:
        played_7 = [name for o, name in outcomes if o.played_within_7d is True]
        finished_30 = [name for o, name in outcomes if o.finished_within_30d is True]
        out.append(f"- **Outcomes measured:** {len(outcomes)} ({len(played_7)} played within 7 days, {len(finished_30)} finished within 30 days)")
        if played_7:
            out.append("- **Played within 7 days of rec:** " + ", ".join(dict.fromkeys(played_7)))
        if finished_30:
            out.append("- **Finished within 30 days of rec:** " + ", ".join(dict.fromkeys(finished_30)))
    out.append("")

    return "\n".join(out), len(recs), len(active_fb)


def _build_section_chats(user: User, db: Session) -> tuple[str, int, int]:
    sessions = (
        db.query(ChatSession)
        .filter(ChatSession.user_id == user.id)
        .order_by(ChatSession.created_at.asc())
        .all()
    )

    feedback_rows = (
        db.query(ChatTurn.thread_id, ChatFeedback.rating, ChatFeedback.correction, ChatFeedback.created_at)
        .join(ChatFeedback, ChatFeedback.turn_id == ChatTurn.id)
        .filter(ChatTurn.user_id == user.id, ChatTurn.thread_id.isnot(None))
        .order_by(ChatFeedback.created_at.asc())
        .all()
    )
    feedback_by_thread: dict[str, list[tuple[Optional[int], Optional[str], Optional[datetime]]]] = defaultdict(list)
    for thread_id, rating, correction, created_at in feedback_rows:
        if thread_id:
            feedback_by_thread[thread_id].append((rating, correction, created_at))

    out: list[str] = ["## 5. Chat History (My Gaming Conversations)", ""]
    if not sessions:
        out.append("No saved chat conversations yet.")
        out.append("")
        return "\n".join(out), 0, 0

    message_count = 0
    for session in sessions:
        title = session.title or "Untitled chat"
        out.append(f"### {title} ({_fmt_date(session.created_at)})")
        out.append("")
        try:
            messages = json.loads(session.messages or "[]")
        except (TypeError, ValueError):
            messages = []
        if not isinstance(messages, list):
            messages = []

        if not messages:
            out.append("*(No messages in this thread.)*")
            out.append("")
        else:
            for msg in messages:
                if not isinstance(msg, dict):
                    continue
                role = str(msg.get("role", "unknown")).strip().lower()
                content = str(msg.get("content", ""))
                role_label = "User" if role == "user" else "Assistant" if role == "assistant" else role.title()
                out.append(f"**{role_label}:**")
                out.append(content)
                out.append("")
                message_count += 1

        thread_fb = feedback_by_thread.get(session.id)
        if thread_fb:
            out.append("**Chat Feedback on This Thread:**")
            for rating, correction, created_at in thread_fb:
                thumb = "thumbs up" if rating == 1 else "thumbs down" if rating == -1 else "note"
                line = f"- {_fmt_date(created_at)}: {thumb}"
                if correction and correction.strip():
                    line += f" — {correction.strip()}"
                out.append(line)
            out.append("")

    return "\n".join(out), len(sessions), message_count


def _split_oversized_block(block: str, limit: int) -> list[str]:
    """Split a single oversized Markdown block on paragraph then line boundaries."""
    if len(block.encode("utf-8")) <= limit:
        return [block]

    chunks: list[str] = []
    paragraphs = block.split("\n\n")
    current = ""
    for para in paragraphs:
        candidate = f"{current}\n\n{para}" if current else para
        if len(candidate.encode("utf-8")) <= limit:
            current = candidate
            continue
        if current:
            chunks.append(current)
            current = ""
        if len(para.encode("utf-8")) <= limit:
            current = para
            continue
        # Fall back to single lines if one paragraph alone exceeds the limit.
        for line in para.splitlines():
            cand_line = f"{current}\n{line}" if current else line
            if len(cand_line.encode("utf-8")) <= limit:
                current = cand_line
            else:
                if current:
                    chunks.append(current)
                if len(line.encode("utf-8")) <= limit:
                    current = line
                else:
                    # Hard UTF-8 byte-safe slice for a single giant line.
                    encoded = line.encode("utf-8")
                    start = 0
                    while start < len(encoded):
                        end = start + limit
                        piece = encoded[start:end].decode("utf-8", errors="ignore")
                        chunks.append(piece)
                        start = end
                    current = ""
    if current:
        chunks.append(current)
    return chunks


def split_markdown_parts(
    markdown: str,
    max_part_bytes: int = DEFAULT_MAX_PART_BYTES,
    base_filename: str = BASE_FILENAME,
) -> list[ExportFile]:
    """
    Return a single ExportFile when the Markdown fits within `max_part_bytes`,
    or cleanly split `part1.md`, `part2.md`, ... along section/subsection/line
    boundaries with continuation headers.
    """
    encoded_full = markdown.encode("utf-8")
    if len(encoded_full) <= max_part_bytes:
        return [ExportFile(filename=f"{base_filename}.md", content=markdown, size_bytes=len(encoded_full))]

    # Reserve room for the continuation header added to each part.
    header_reserve = 220
    body_limit = max(1024, max_part_bytes - header_reserve)

    # First split on top-level H2 boundaries, then H3 boundaries if needed.
    raw_sections = re.split(r"(?=\n## )", markdown)
    atoms: list[str] = []
    for sec in raw_sections:
        sec_clean = sec.lstrip("\n")
        if len(sec_clean.encode("utf-8")) <= body_limit:
            atoms.append(sec_clean)
            continue
        sub_sections = re.split(r"(?=\n### )", sec_clean)
        for sub in sub_sections:
            atoms.extend(_split_oversized_block(sub.lstrip("\n"), body_limit))

    parts: list[str] = []
    current = ""
    for atom in atoms:
        if not atom:
            continue
        candidate = f"{current}\n\n{atom}" if current else atom
        if len(candidate.encode("utf-8")) <= body_limit:
            current = candidate
        else:
            if current:
                parts.append(current)
            current = atom
    if current:
        parts.append(current)

    total = len(parts)
    files: list[ExportFile] = []
    for idx, body in enumerate(parts, start=1):
        header = (
            f"# NextGame — Personal Gaming Profile & Knowledge Base (Part {idx} of {total})\n\n"
            f"> Split automatically for NotebookLM upload (~{max_part_bytes // 1024} KB per file).\n\n"
        )
        content = header + body if idx > 1 else body.replace(
            "# NextGame — Personal Gaming Profile & Knowledge Base\n",
            f"# NextGame — Personal Gaming Profile & Knowledge Base (Part 1 of {total})\n",
            1,
        )
        size = len(content.encode("utf-8"))
        files.append(ExportFile(filename=f"{base_filename}-part{idx}.md", content=content, size_bytes=size))
    return files


def build_notebook_export(
    user: User,
    db: Session,
    progress_cb: ProgressCallback | None = None,
    max_part_bytes: int = DEFAULT_MAX_PART_BYTES,
    repo_root: Optional[Path] = None,
) -> NotebookExportResult:
    """Build, sanitize, and package the complete NotebookLM Markdown export."""
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    effective_root = repo_root if repo_root is not None else _discover_repo_root()

    _emit(progress_cb, 5, "Loading account and configuration")
    profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    exact_secrets, account_ids = _collect_secret_values(db, user.id)

    _emit(progress_cb, 15, "Building project overview and recommendation logic")
    sec_overview = _build_section_overview(user, db, profile, generated_at, effective_root)

    _emit(progress_cb, 35, "Loading gaming library across all platforms")
    sec_library, user_games, reviews_by_game, fb_by_game, wishlist_items, note_count = _build_section_library(
        user, db, progress_cb
    )

    _emit(progress_cb, 58, "Analyzing taste profile and library patterns")
    sec_taste = _build_section_taste(user, db, profile, user_games, reviews_by_game, fb_by_game)

    _emit(progress_cb, 72, "Collecting recommendation history and feedback")
    sec_recs, rec_count, fb_count = _build_section_recommendations(user, db)

    _emit(progress_cb, 88, "Exporting gaming chat conversations")
    sec_chats, chat_session_count, chat_message_count = _build_section_chats(user, db)

    _emit(progress_cb, 96, "Sanitizing output and packaging Markdown")
    combined = "\n".join([sec_overview, sec_library, sec_taste, sec_recs, sec_chats]).strip() + "\n"
    sanitized = sanitize_export_text(combined, exact_secrets=exact_secrets, account_ids=account_ids)
    files = split_markdown_parts(sanitized, max_part_bytes=max_part_bytes)
    total_bytes = sum(f.size_bytes for f in files)

    stats = ExportStats(
        game_count=len(user_games),
        wishlist_count=len(wishlist_items),
        review_count=len(reviews_by_game),
        note_count=note_count,
        recommendation_count=rec_count,
        feedback_count=fb_count,
        chat_session_count=chat_session_count,
        chat_message_count=chat_message_count,
    )

    _emit(progress_cb, 100, "Export ready")
    return NotebookExportResult(
        generated_at=datetime.now(timezone.utc).isoformat(),
        total_bytes=total_bytes,
        files=files,
        stats=stats,
    )
