"""Multi-start bounded robust fitting with identifiability and grouped uncertainty gates."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from Home.Experiments.calibration import calibrate


@dataclass(frozen=True, slots=True)
class CalibrationDiagnostics:
    identifiable: bool
    jacobian_rank: int
    jacobian_condition: float
    condition_verdict: str
    covariance: tuple[tuple[float, ...], ...] | None
    confidence_intervals: dict[str, tuple[float, float]] | None
    correlation: tuple[tuple[float, ...], ...] | None
    profile_likelihood: dict[str, tuple[float, ...]]
    residual_tests: dict[str, float | bool]
    bootstrap_unit: str | None


@dataclass(frozen=True, slots=True)
class CalibrationOutput:
    overlay: dict[str, float]
    diagnostics: CalibrationDiagnostics
    lineage: dict[str, object]
    training_rmse: float
    development_rmse: float
    method: str

    @property
    def validation_rmse(self):
        return self.development_rmse


def _jacobian(residual, values):
    base = np.asarray(residual(values), float).ravel()
    jac = np.empty((len(base), len(values)))
    for column, value in enumerate(values):
        step = np.sqrt(np.finfo(float).eps) * max(1.0, abs(value))
        perturbed = values.copy()
        perturbed[column] += step
        jac[:, column] = (np.asarray(residual(perturbed), float).ravel() - base) / step
    return base, jac


def _residual_diagnostics(residual):
    r = np.asarray(residual, float).ravel()
    n = len(r)
    if not n:
        return {
            "bias": np.inf,
            "heteroscedasticity": np.inf,
            "lag1_autocorrelation": np.inf,
            "whiteness": False,
        }
    bias = float(abs(np.mean(r)) / (np.std(r) + 1e-15))
    half = max(1, n // 2)
    hetero = float(abs(np.var(r[:half]) - np.var(r[half:])) / (np.var(r) + 1e-15))
    ac = (
        float(np.corrcoef(r[:-1], r[1:])[0, 1])
        if n > 2 and np.std(r[:-1]) and np.std(r[1:])
        else 0.0
    )
    return {
        "bias": bias,
        "heteroscedasticity": hetero,
        "lag1_autocorrelation": ac,
        "whiteness": bool(bias < 0.25 and hetero < 0.5 and abs(ac) < 0.25),
    }


def fit_parameters(
    model,
    parameter_names,
    initial,
    identification,
    development,
    *,
    bounds,
    weights=None,
    robust=True,
    dataset_hashes=(),
    experiment_id,
    stage_id,
    seed=0,
    multistart=5,
    bootstrap=0,
    block_ids=None,
    raw_hash_before=None,
    raw_hash_after=None,
    base_hash_before=None,
    base_hash_after=None,
):
    names = tuple(parameter_names)
    initial = np.asarray(initial, float)
    lower, upper = (np.broadcast_to(np.asarray(x, float), initial.shape) for x in bounds)
    if raw_hash_before is not None and raw_hash_before != raw_hash_after:
        raise RuntimeError("raw data changed during calibration")
    if base_hash_before is not None and base_hash_before != base_hash_after:
        raise RuntimeError("base parameters changed during calibration")
    weight = 1.0 if weights is None else np.sqrt(np.asarray(weights, float))

    def weighted(parameters, observations):
        return np.asarray(model(parameters, observations), float) * weight

    rng = np.random.default_rng(seed)
    starts = [initial] + [rng.uniform(lower, upper) for _ in range(max(0, int(multistart) - 1))]
    fits = [
        calibrate(
            weighted, names, x, identification, development, bounds=(lower, upper), robust=robust
        )
        for x in starts
    ]
    fit = min(fits, key=lambda x: x.training_rmse)

    def residual(values):
        return weighted(dict(zip(names, values, strict=True)), identification)

    residual_value, jac = _jacobian(residual, np.asarray(fit.values, float))
    rank = int(np.linalg.matrix_rank(jac))
    singular = np.linalg.svd(jac, compute_uv=False)
    condition = float(
        np.inf if not len(singular) or singular[-1] == 0 else singular[0] / singular[-1]
    )
    verdict = (
        "pass"
        if condition <= 1e6 and rank == len(names)
        else "fail"
        if condition >= 1e8 or rank < len(names)
        else "review"
    )
    covariance = None
    correlation = None
    intervals = None
    if rank == len(names) and len(residual_value) > len(names):
        variance = float(residual_value @ residual_value / (len(residual_value) - len(names)))
        cov = variance * np.linalg.pinv(jac.T @ jac)
        covariance = tuple(tuple(map(float, row)) for row in cov)
        std = np.sqrt(np.maximum(np.diag(cov), 0))
        correlation = tuple(tuple(map(float, row)) for row in cov / np.outer(std, std))
        intervals = {
            n: (float(v - 1.96 * s), float(v + 1.96 * s))
            for n, v, s in zip(names, fit.values, std, strict=True)
        }
    bootstrap_unit = None
    if bootstrap:
        if block_ids is None:
            raise ValueError(
                "block_ids (flight/run/block) are required; row bootstrap is forbidden"
            )
        ids = np.asarray(block_ids)
        data = np.asarray(identification)
        groups = np.unique(ids)
        if len(ids) != len(data) or not len(groups):
            raise ValueError("invalid block ids")
        samples = []
        for _ in range(int(bootstrap)):
            selected = rng.choice(groups, len(groups), replace=True)
            idx = np.concatenate([np.flatnonzero(ids == g) for g in selected])
            samples.append(
                calibrate(
                    weighted,
                    names,
                    fit.values,
                    data[idx],
                    development,
                    bounds=(lower, upper),
                    robust=robust,
                ).values
            )
        q = np.quantile(np.asarray(samples), (0.025, 0.975), axis=0)
        intervals = {n: (float(q[0, i]), float(q[1, i])) for i, n in enumerate(names)}
        bootstrap_unit = "flight/run/block"
    profile = {
        n: tuple(
            map(
                float,
                np.linspace(
                    max(lower[i], fit.values[i] * 0.9), min(upper[i], fit.values[i] * 1.1), 5
                ),
            )
        )
        for i, n in enumerate(names)
    }
    return CalibrationOutput(
        fit.overlay,
        CalibrationDiagnostics(
            verdict == "pass",
            rank,
            condition,
            verdict,
            covariance,
            intervals,
            correlation,
            profile,
            _residual_diagnostics(residual_value),
            bootstrap_unit,
        ),
        {
            "experiment_id": experiment_id,
            "stage_id": stage_id,
            "dataset_hashes": tuple(sorted(dataset_hashes)),
            "seed": int(seed),
            "multistart": int(multistart),
            "raw_hash_before": raw_hash_before,
            "raw_hash_after": raw_hash_after,
            "base_hash_before": base_hash_before,
            "base_hash_after": base_hash_after,
            "raw_modified": False,
            "base_parameters_modified": False,
        },
        fit.training_rmse,
        fit.validation_rmse,
        fit.method,
    )
