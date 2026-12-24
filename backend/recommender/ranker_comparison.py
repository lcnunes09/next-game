"""
Offline comparison of the logistic baseline against a heavier ranker.

Phase 6 of specs/enhanced-recommendations.md: a heavier ranker is only worth
considering when the logistic baseline underperforms (nDCG@10 below 0.60), and
is only recommended when it beats the baseline by more than 5% on a holdout.

The candidate is scikit-learn's histogram gradient boosting, which ships with
the scikit-learn the project already depends on, so this adds no dependency.
It is a stand-in for the spec's XGBoost: same family (boosted trees), so the
result answers the same question. Pure computation, no database access.

Known limits: the holdout is a seeded random split because training examples
carry no timestamp, so results on real data can look more optimistic than a
time-ordered split would; treat a close result as "no clear gain". The baseline
is built here with the same settings as logistic_ranker.train_logistic_ranker
rather than by calling it, because that function returns only a model without
exposing held-out scoring. The training examples themselves come from
hybrid.build_training_examples, the same labeling retraining uses.
"""

from dataclasses import dataclass
from typing import Optional

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

from recommender.logistic_ranker import prepare_training_data
from recommender.validation import calculate_ndcg

NDCG_GATE = 0.60
MATERIAL_IMPROVEMENT = 0.05
MIN_EXAMPLES = 50
HOLDOUT_FRACTION = 0.3
SEED = 42


@dataclass(frozen=True)
class ComparisonResult:
    status: str  # "compared" | "insufficient_data"
    recommend_upgrade: bool
    reason: str
    baseline_ndcg: Optional[float] = None
    candidate_ndcg: Optional[float] = None
    holdout_size: int = 0


def _insufficient(reason: str) -> ComparisonResult:
    return ComparisonResult(status="insufficient_data", recommend_upgrade=False, reason=reason)


def compare_rankers(training_examples: list[dict], k: int = 10) -> ComparisonResult:
    """Train both rankers on the same split and compare nDCG@k on the holdout."""
    if len(training_examples) < MIN_EXAMPLES:
        return _insufficient(f"Need at least {MIN_EXAMPLES} examples, have {len(training_examples)}.")

    X, y, _ = prepare_training_data(training_examples)
    order = np.random.RandomState(SEED).permutation(len(y))
    cut = int(len(y) * (1 - HOLDOUT_FRACTION))
    train_idx, test_idx = order[:cut], order[cut:]
    if len(set(y[train_idx])) < 2 or len(set(y[test_idx])) < 2:
        return _insufficient("Both classes are needed in the training and holdout parts.")

    scaler = StandardScaler().fit(X[train_idx])
    baseline = LogisticRegression(C=1.0, max_iter=1000, random_state=SEED).fit(scaler.transform(X[train_idx]), y[train_idx])
    candidate = HistGradientBoostingClassifier(random_state=SEED).fit(X[train_idx], y[train_idx])

    truth = y[test_idx].tolist()
    baseline_ndcg = calculate_ndcg(truth, baseline.predict_proba(scaler.transform(X[test_idx]))[:, 1].tolist(), k=k)
    candidate_ndcg = calculate_ndcg(truth, candidate.predict_proba(X[test_idx])[:, 1].tolist(), k=k)

    if baseline_ndcg >= NDCG_GATE:
        reason = f"Baseline nDCG@{k} is {baseline_ndcg}, at or above the {NDCG_GATE} gate; no upgrade needed."
        recommend = False
    elif candidate_ndcg > baseline_ndcg * (1 + MATERIAL_IMPROVEMENT):
        reason = f"Candidate nDCG@{k} {candidate_ndcg} beats baseline {baseline_ndcg} by more than {MATERIAL_IMPROVEMENT:.0%}."
        recommend = True
    else:
        reason = f"Candidate nDCG@{k} {candidate_ndcg} does not beat baseline {baseline_ndcg} by more than {MATERIAL_IMPROVEMENT:.0%}."
        recommend = False

    return ComparisonResult(
        status="compared",
        recommend_upgrade=recommend,
        reason=reason,
        baseline_ndcg=baseline_ndcg,
        candidate_ndcg=candidate_ndcg,
        holdout_size=len(test_idx),
    )
