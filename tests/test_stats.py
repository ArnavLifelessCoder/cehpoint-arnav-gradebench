import json
import math
from pathlib import Path

import numpy as np
import pytest
from sklearn.metrics import cohen_kappa_score

from gradebench import stats

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "agreement_reference.json").read_text())
LABELS = [1, 2, 3, 4, 5]


@pytest.mark.parametrize("weights", [None, "linear", "quadratic"])
def test_cohen_matches_sklearn_on_fixture(weights):
    a, b = FIXTURE["rater_a"], FIXTURE["rater_b"]
    expected = cohen_kappa_score(a, b, labels=LABELS, weights=weights)
    assert stats.cohen_kappa(a, b, LABELS, weights) == pytest.approx(expected, abs=1e-12)


def test_cohen_matches_stored_reference_values():
    # Values computed once with scikit-learn 1.9 and stored, so the check
    # still means something if sklearn is not installed.
    a, b = FIXTURE["rater_a"], FIXTURE["rater_b"]
    for key, weights in [("cohen_unweighted", None), ("cohen_quadratic", "quadratic")]:
        assert stats.cohen_kappa(a, b, LABELS, weights) == pytest.approx(FIXTURE["expected"][key], abs=1e-9)


def test_cohen_perfect_and_undefined():
    assert stats.cohen_kappa([1, 2, 3], [1, 2, 3], LABELS) == pytest.approx(1.0)
    assert math.isnan(stats.cohen_kappa([3, 3, 3], [3, 3, 3], LABELS))
    assert math.isnan(stats.cohen_kappa([], [], LABELS))


def test_fleiss_wikipedia_example():
    # Worked example from https://en.wikipedia.org/wiki/Fleiss%27_kappa (14 raters, 10 items, 5 categories).
    table = np.array([
        [0, 0, 0, 0, 14], [0, 2, 6, 4, 2], [0, 0, 3, 5, 6], [0, 3, 9, 2, 0], [2, 2, 8, 1, 1],
        [7, 7, 0, 0, 0], [3, 2, 6, 3, 0], [2, 5, 3, 2, 2], [6, 5, 2, 1, 0], [0, 2, 2, 3, 7],
    ])
    assert stats.fleiss_kappa(table) == pytest.approx(0.210, abs=5e-4)


def test_fleiss_two_raters_close_to_cohen():
    # With 2 raters Fleiss equals Scott's pi, which is close to (not equal to) Cohen.
    a, b = FIXTURE["rater_a"], FIXTURE["rater_b"]
    table = stats.fleiss_table(list(zip(a, b)), LABELS)
    assert stats.fleiss_kappa(table) == pytest.approx(FIXTURE["expected"]["fleiss_two_raters"], abs=1e-9)


def test_fleiss_rejects_uneven_raters():
    with pytest.raises(ValueError):
        stats.fleiss_kappa(np.array([[1, 1, 0], [2, 1, 0]]))


def test_spearman_matches_fixture_and_handles_constants():
    rho, _ = stats.spearman(FIXTURE["rater_a"], FIXTURE["rater_b"])
    assert rho == pytest.approx(FIXTURE["expected"]["spearman"], abs=1e-9)
    assert math.isnan(stats.spearman([1, 1, 1, 1], [1, 2, 3, 4])[0])


def test_bootstrap_ci_contains_point_estimate():
    a, b = np.array(FIXTURE["rater_a"]), np.array(FIXTURE["rater_b"])
    point = stats.cohen_kappa(a, b, LABELS, "quadratic")
    lo, hi = stats.bootstrap_ci(lambda idx: stats.cohen_kappa(a[idx], b[idx], LABELS, "quadratic"), len(a))
    assert lo <= point <= hi


def test_holm():
    assert stats.holm([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])
    adj = stats.holm([0.02, math.nan])
    assert adj[0] == pytest.approx(0.02) and math.isnan(adj[1])
