"""Agreement statistics. Pure functions over plain sequences, no database.

Undefined values (for example kappa when both raters always give the same
score) come back as nan; the UI shows them as "n/a" with the reason.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Sequence

import numpy as np
from scipy import stats as sps


def confusion_matrix(a: Sequence[int], b: Sequence[int], labels: Sequence[int]) -> np.ndarray:
    if len(a) != len(b):
        raise ValueError("Both raters must score the same items.")
    index = {lab: i for i, lab in enumerate(labels)}
    m = np.zeros((len(labels), len(labels)), dtype=int)
    for x, y in zip(a, b):
        m[index[x], index[y]] += 1
    return m


def cohen_kappa(a: Sequence[int], b: Sequence[int], labels: Sequence[int], weights: str | None = None) -> float:
    """Cohen's kappa. weights: None, "linear" or "quadratic" (for ordinal scores)."""
    if len(a) == 0:
        return math.nan
    obs = confusion_matrix(a, b, labels).astype(float)
    n = obs.sum()
    k = len(labels)
    expected = np.outer(obs.sum(axis=1), obs.sum(axis=0)) / n
    i, j = np.indices((k, k))
    if weights is None:
        w = (i != j).astype(float)
    elif weights == "linear":
        w = np.abs(i - j) / (k - 1)
    elif weights == "quadratic":
        w = ((i - j) / (k - 1)) ** 2
    else:
        raise ValueError(f"Unknown weights: {weights}")
    denom = (w * expected).sum()
    if denom == 0:
        return math.nan
    return float(1 - (w * obs).sum() / denom)


def fleiss_kappa(counts: np.ndarray) -> float:
    """Fleiss' kappa from an (items x categories) table of rater counts.

    Every item must have the same number of raters.
    """
    counts = np.asarray(counts, dtype=float)
    if counts.ndim != 2 or counts.shape[0] == 0:
        return math.nan
    raters = counts.sum(axis=1)
    if not np.all(raters == raters[0]) or raters[0] < 2:
        raise ValueError("Fleiss' kappa needs the same number (at least 2) of raters on every item.")
    n_items, r = counts.shape[0], raters[0]
    p_j = counts.sum(axis=0) / (n_items * r)
    p_i = ((counts**2).sum(axis=1) - r) / (r * (r - 1))
    p_bar, p_e = p_i.mean(), (p_j**2).sum()
    if p_e == 1:
        return math.nan
    return float((p_bar - p_e) / (1 - p_e))


def fleiss_table(ratings: Sequence[Sequence[int]], labels: Sequence[int]) -> np.ndarray:
    """Turn per-item lists of scores into the counts table fleiss_kappa expects."""
    index = {lab: i for i, lab in enumerate(labels)}
    table = np.zeros((len(ratings), len(labels)), dtype=int)
    for row, scores in enumerate(ratings):
        for s in scores:
            table[row, index[s]] += 1
    return table


def spearman(a: Sequence[float], b: Sequence[float]) -> tuple[float, float]:
    """Returns (rho, p). nan when either side has no variation or fewer than 3 items."""
    if len(a) < 3 or len(set(a)) < 2 or len(set(b)) < 2:
        return math.nan, math.nan
    res = sps.spearmanr(a, b)
    return float(res.statistic), float(res.pvalue)


def exact_agreement(a: Sequence[int], b: Sequence[int]) -> float:
    if not a:
        return math.nan
    return sum(x == y for x, y in zip(a, b)) / len(a)


N_BOOT = 2000  # bootstrap resamples for every confidence interval


def bootstrap_ci(
    stat: Callable[[np.ndarray], float],
    n_items: int,
    n_boot: int = N_BOOT,
    alpha: float = 0.05,
    seed: int = 0,
) -> tuple[float, float]:
    """Percentile CI from resampling item indices. stat receives an index array."""
    if n_items < 2:
        return math.nan, math.nan
    rng = np.random.default_rng(seed)
    values = []
    for _ in range(n_boot):
        v = stat(rng.integers(0, n_items, n_items))
        if not math.isnan(v):
            values.append(v)
    if len(values) < n_boot * 0.5:  # too many degenerate resamples to trust
        return math.nan, math.nan
    lo, hi = np.quantile(values, [alpha / 2, 1 - alpha / 2])
    return float(lo), float(hi)


def holm(pvalues: Sequence[float]) -> list[float]:
    """Holm-Bonferroni adjusted p-values (nan stays nan)."""
    idx = [i for i, p in enumerate(pvalues) if not math.isnan(p)]
    order = sorted(idx, key=lambda i: pvalues[i])
    m, adjusted, running = len(order), [math.nan] * len(pvalues), 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * pvalues[i]))
        adjusted[i] = running
    return adjusted
