"""Reproducible correlated LHS/Monte Carlo uncertainty validation."""

from __future__ import annotations

from dataclasses import dataclass
from statistics import NormalDist

import numpy as np

from Home.Experiments.uncertainty import run_experiment, sample_lhs


@dataclass(frozen=True, slots=True)
class UncertaintySummary:
    seeds: tuple[int, ...]
    failure_probability: float
    failure_probability_ci: tuple[float, float]
    prediction_intervals: dict[str, tuple[float, float]]
    local_sensitivity: dict[str, float]
    method: str


def correlated_samples(bounds, correlations, count, *, seed, method="lhs"):
    names = tuple(bounds)
    if method == "lhs":
        _, base = sample_lhs({name: (0.0, 1.0) for name in names}, count, seed)
    elif method == "monte_carlo":
        base = np.random.default_rng(seed).random((count, len(names)))
    else:
        raise ValueError("method must be lhs or monte_carlo")
    correlation = np.asarray(correlations, float)
    if correlation.shape != (len(names), len(names)) or not np.allclose(correlation, correlation.T):
        raise ValueError("correlation matrix shape or symmetry is invalid")
    if np.min(np.linalg.eigvalsh(correlation)) < -1e-12 or not np.allclose(np.diag(correlation), 1):
        raise ValueError("correlation matrix must be positive semidefinite with unit diagonal")
    normal = np.vectorize(NormalDist().inv_cdf)(np.clip(base, 1e-12, 1 - 1e-12))
    correlated = normal @ np.linalg.cholesky(correlation + np.eye(len(names)) * 1e-14).T
    unit = np.vectorize(NormalDist().cdf)(correlated)
    lower = np.asarray([bounds[name][0] for name in names], float)
    upper = np.asarray([bounds[name][1] for name in names], float)
    return names, lower + unit * (upper - lower)


def validate_uncertainty(
    model,
    bounds,
    correlations,
    *,
    count,
    seeds,
    failure_predicate,
    method="lhs",
    interval=(0.025, 0.975),
):
    outputs, samples, failures = [], [], 0
    names = tuple(bounds)
    seeds = tuple(map(int, seeds))
    if not seeds:
        raise ValueError("at least one seed is required")
    for seed in seeds:
        _, draw = correlated_samples(bounds, correlations, count, seed=seed, method=method)
        result = run_experiment(model, names, draw)
        samples.extend(result.samples)
        outputs.extend(result.outputs)
        failures += len(result.failures)
        failures += sum(bool(failure_predicate(value)) for value in result.outputs)
    if not outputs:
        raise ValueError("all uncertainty samples failed")
    output = np.asarray(outputs, float)
    total = count * len(seeds)
    probability = failures / total
    z = 1.959963984540054
    denominator = 1 + z * z / total
    center = (probability + z * z / (2 * total)) / denominator
    radius = (
        z * np.sqrt((probability * (1 - probability) + z * z / (4 * total)) / total) / denominator
    )
    design = np.column_stack((np.ones(len(samples)), np.asarray(samples, float)))
    scalar = output.reshape(len(output), -1)[:, 0]
    slopes = np.linalg.lstsq(design, scalar, rcond=None)[0][1:]
    quantiles = np.quantile(output, interval, axis=0).reshape(2, -1)
    return UncertaintySummary(
        tuple(map(int, seeds)),
        float(probability),
        (float(max(0, center - radius)), float(min(1, center + radius))),
        {
            f"output_{i}": (float(quantiles[0, i]), float(quantiles[1, i]))
            for i in range(quantiles.shape[1])
        },
        dict(zip(names, map(float, slopes), strict=True)),
        f"correlated-{method}/local-linear-sensitivity",
    )
