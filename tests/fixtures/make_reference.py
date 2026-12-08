"""Regenerates agreement_reference.json. Reference values come from scikit-learn,
scipy and a direct Scott's pi formula, never from gradebench.stats.

Run from the repo root: python tests/fixtures/make_reference.py
"""
import json
from collections import Counter
from pathlib import Path

import numpy as np
from scipy.stats import spearmanr
from sklearn.metrics import cohen_kappa_score

rng = np.random.default_rng(42)
a = rng.integers(1, 6, 40)
b = np.clip(a + rng.choice([-2, -1, 0, 0, 0, 1, 1], 40), 1, 5)
a, b = a.tolist(), b.tolist()

# Scott's pi (equals Fleiss' kappa with two raters): pooled marginals.
n = len(a)
p_o = sum(x == y for x, y in zip(a, b)) / n
pooled = Counter(a + b)
p_e = sum((c / (2 * n)) ** 2 for c in pooled.values())
scott_pi = (p_o - p_e) / (1 - p_e)

out = {
    "description": "40 items scored 1-5 by two raters. Expected values from scikit-learn, scipy and a direct Scott's pi formula.",
    "rater_a": a,
    "rater_b": b,
    "expected": {
        "cohen_unweighted": cohen_kappa_score(a, b, labels=[1, 2, 3, 4, 5]),
        "cohen_quadratic": cohen_kappa_score(a, b, labels=[1, 2, 3, 4, 5], weights="quadratic"),
        "fleiss_two_raters": scott_pi,
        "spearman": spearmanr(a, b).statistic,
    },
}
Path(__file__).with_name("agreement_reference.json").write_text(json.dumps(out, indent=2))
print(json.dumps(out["expected"], indent=2))
