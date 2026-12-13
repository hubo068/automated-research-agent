"""Shared data and scoring protocol for the airPLS example adapters."""

from math import comb
from pathlib import Path

import numpy as np
from scipy.io import loadmat
from scipy.sparse import diags
from scipy.sparse.linalg import spsolve


SPLIT = "p1-validation-p2-formal"


def roughness_matrix(size, order):
    coefficients = [(-1) ** (order - k) * comb(order, k) for k in range(order + 1)]
    differences = diags(coefficients, range(order + 1), shape=(size - order, size), format="csc")
    return differences.T @ differences


def als(signal):
    """Comparator settings from the footnote to the published simulation result."""
    penalty = 10 * roughness_matrix(signal.size, 2)
    weights = np.ones(signal.size)
    for _ in range(15):
        fitted = spsolve(diags(weights, format="csc") + penalty, weights * signal)
        weights = np.where(signal > fitted, 0.001, 0.999)
    return fitted


def score_method(estimator, config, seed, split, phase):
    if split != SPLIT:
        raise ValueError(f"This example uses the fixed split {SPLIT!r}")
    signal_key = {"validation": "p1", "formal": "p2"}[phase]
    signal = loadmat(Path("assets") / "p1p2.mat", variable_names=[signal_key])[signal_key].ravel()
    x = np.linspace(0, 1, signal.size)
    rng = np.random.default_rng(seed)
    slope, amplitude, offset = rng.uniform([2, 6, 0], [8, 18, 2])
    drift = offset + slope * x + amplitude * np.sin(np.pi * x)

    def drift_error(estimate):
        recovered = estimate(signal + drift) - estimate(signal)
        return float(np.sqrt(np.mean((recovered - drift) ** 2)))

    return {
        "method": drift_error(lambda observations: estimator(observations, config)),
        "baseline": drift_error(als),
    }
