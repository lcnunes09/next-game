"""The ranker comparison on a real library, run by `next-game data recs-compare`
inside the backend container:

    python -m services.recs_compare_cli

It builds each account's training examples with the same labeling retraining
uses (hybrid.build_training_examples), compares the logistic baseline with the
heavier candidate (ranker_comparison.compare_rankers) and prints a plain-language
report, one line per output line, for the shell command to save outside the
repository (specs/enhanced-recommendations.md Phase 6).

Read-only by construction: it only queries, never commits, and the report holds
counts and scores only, never a game name or an id.
"""
from __future__ import annotations

import sys

from sqlalchemy.orm import Session

from models import User
from recommender.hybrid import build_training_examples
from recommender.ranker_comparison import (
    MATERIAL_IMPROVEMENT,
    MIN_EXAMPLES,
    NDCG_GATE,
    ComparisonResult,
    compare_rankers,
)

USAGE = "usage: python -m services.recs_compare_cli"

INTRO = [
    "Recommendation ranker comparison",
    "Nothing was changed: this only reads your library and writes this report.",
    "",
    "What this answers: does a heavier ranking method pick the games you play",
    "noticeably better than the simple one the app uses today? Both are trained on",
    "part of your own history and then asked to rank the part they have not seen.",
    "The score (called nDCG@10) runs from 0 to 1: higher means the games you played",
    f"sit nearer the top of the ranking. Below {NDCG_GATE} the simple ranker is",
    f"struggling; the heavier one is only worth it if it scores more than {MATERIAL_IMPROVEMENT:.0%} higher.",
    "",
]

LIMITS = [
    "How far to trust this: the part held back for testing is picked at random,",
    "not by date, so scores can look a little better than they would in real use.",
    "A close result means no clear gain. Labels follow the same rules as retraining,",
    "including stand-in negatives when an account has no dislikes or abandoned games.",
]


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def _account_lines(number: int, examples: list[dict], result: ComparisonResult) -> list[str]:
    positives = sum(1 for e in examples if e["label"] == 1)
    lines = [
        f"Account {number}",
        f"  Examples: {_plural(len(examples), 'example')} "
        f"({positives} liked or played, {len(examples) - positives} not).",
    ]
    if result.status != "compared":
        lines.append(f"  Not enough to compare: {result.reason}")
        lines.append(f"  The comparison needs at least {MIN_EXAMPLES} examples with both kinds present.")
        return lines
    lines += [
        f"  Tested on {_plural(result.holdout_size, 'example')} held back from training.",
        f"  Baseline (what the app uses today): {result.baseline_ndcg}",
        f"  Candidate (heavier method): {result.candidate_ndcg}",
        f"  Verdict: {'consider the upgrade' if result.recommend_upgrade else 'no upgrade needed'}. {result.reason}",
    ]
    return lines


def run(argv: list[str], db: Session) -> tuple[int, list[str]]:
    """Compare the rankers for every account on this machine. Returns the exit
    code and the lines to print."""
    if argv:
        return 2, [USAGE]
    users = db.query(User).order_by(User.id).all()
    lines = list(INTRO)
    if not users:
        return 0, lines + ["There is no account on this machine yet, so there is nothing to compare."]
    for number, user in enumerate(users, start=1):
        examples = build_training_examples(db, user)
        lines += _account_lines(number, examples, compare_rankers(examples))
        lines.append("")
    # Reads only, but make sure nothing half-done is ever left open.
    db.rollback()
    return 0, lines + LIMITS


def main(argv: list[str]) -> int:
    from database import SessionLocal

    db = SessionLocal()
    try:
        code, lines = run(argv, db)
    finally:
        db.close()
    for line in lines:
        print(line)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
