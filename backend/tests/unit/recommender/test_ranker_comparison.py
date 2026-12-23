"""
Tests for the offline ranker comparison (see specs/enhanced-recommendations.md Phase 6).

The rule from the spec: only consider a heavier ranker when the logistic
baseline underperforms (nDCG@10 below 0.60), and only recommend it when it
improves nDCG@10 by more than 5% on a holdout.
"""
import random

from recommender.ranker_comparison import (
    MATERIAL_IMPROVEMENT,
    NDCG_GATE,
    compare_rankers,
)


def _examples(n, label_fn, seed=1):
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        a, b = rng.random(), rng.random()
        out.append({"features": {"a": a, "b": b}, "label": int(label_fn(a, b))})
    return out


def test_constants_match_the_spec():
    assert NDCG_GATE == 0.60
    assert MATERIAL_IMPROVEMENT == 0.05


def test_too_little_data_gives_no_recommendation():
    result = compare_rankers(_examples(10, lambda a, b: a > 0.5))
    assert result.status == "insufficient_data"
    assert result.recommend_upgrade is False


def test_good_baseline_means_no_upgrade_is_considered():
    result = compare_rankers(_examples(300, lambda a, b: a > 0.5))
    assert result.status == "compared"
    assert result.baseline_ndcg >= NDCG_GATE
    assert result.recommend_upgrade is False
    assert "baseline" in result.reason.lower()


def test_nonlinear_pattern_that_the_baseline_misses_recommends_the_upgrade():
    # Relevant only when exactly one of the two features is high (XOR):
    # a linear model cannot separate it, a tree ensemble can. k=30 because
    # half of a 180-example holdout is relevant, so nDCG@10 would be near 1.0
    # for any ranker that gets a few top picks right; a deeper cut separates them.
    result = compare_rankers(_examples(600, lambda a, b: (a > 0.5) != (b > 0.5)), k=30)
    assert result.baseline_ndcg < NDCG_GATE
    assert result.candidate_ndcg > result.baseline_ndcg * (1 + MATERIAL_IMPROVEMENT)
    assert result.recommend_upgrade is True


def test_result_is_repeatable():
    data = _examples(400, lambda a, b: (a > 0.5) != (b > 0.5))
    assert compare_rankers(data, k=30) == compare_rankers(data, k=30)


def test_single_class_data_is_reported_not_raised():
    result = compare_rankers([{"features": {"a": i / 100, "b": 0.1}, "label": 1} for i in range(100)])
    assert result.status == "insufficient_data"
