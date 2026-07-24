"""Deterministic OAT, LHS and Monte Carlo experiment runners."""

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class ExperimentFailure:
    sample_index: int
    parameters: dict
    error_type: str
    message: str


@dataclass(frozen=True)
class UncertaintyResult:
    samples: np.ndarray
    outputs: np.ndarray
    failures: tuple[ExperimentFailure, ...]
    parameter_names: tuple[str, ...]

    def quantiles(self, probabilities=(0.05, 0.5, 0.95)):
        if not len(self.outputs):
            return {float(probability): np.nan for probability in probabilities}
        return dict(
            zip(
                map(float, probabilities),
                np.quantile(self.outputs, probabilities, axis=0),
                strict=True,
            )
        )

    def local_sensitivity(self):
        """Return standardized local slopes for scalar outputs."""
        if len(self.outputs) < 2:
            return {name: np.nan for name in self.parameter_names}
        y = np.asarray(self.outputs, dtype=float).reshape(len(self.outputs), -1)
        design = np.column_stack((np.ones(len(self.samples)), self.samples))
        slopes = np.linalg.lstsq(design, y, rcond=None)[0][1:]
        scale = np.std(self.samples, axis=0)[:, None]
        output_scale = np.std(y, axis=0)
        standardized = slopes * scale / np.where(output_scale == 0.0, 1.0, output_scale)
        values = standardized[:, 0] if y.shape[1] == 1 else standardized
        return dict(zip(self.parameter_names, values, strict=True))


def sample_oat(bounds, baseline=None):
    names = tuple(bounds)
    baseline = dict(baseline or {name: sum(bounds[name]) / 2.0 for name in names})
    samples = [[baseline[name] for name in names]]
    for index, name in enumerate(names):
        for value in bounds[name]:
            sample = samples[0].copy()
            sample[index] = float(value)
            samples.append(sample)
    return names, np.asarray(samples)


def sample_lhs(bounds, count, seed=0):
    if count <= 0:
        raise ValueError("sample count must be positive")
    names = tuple(bounds)
    rng = np.random.default_rng(seed)
    unit = np.empty((count, len(names)))
    for column in range(len(names)):
        unit[:, column] = (rng.permutation(count) + rng.random(count)) / count
    lower = np.asarray([bounds[name][0] for name in names])
    upper = np.asarray([bounds[name][1] for name in names])
    return names, lower + unit * (upper - lower)


def sample_monte_carlo(bounds, count, seed=0):
    if count <= 0:
        raise ValueError("sample count must be positive")
    names = tuple(bounds)
    lower = np.asarray([bounds[name][0] for name in names])
    upper = np.asarray([bounds[name][1] for name in names])
    return names, np.random.default_rng(seed).uniform(lower, upper, (count, len(names)))


def run_experiment(model, parameter_names, samples):
    names, samples = tuple(parameter_names), np.asarray(samples, dtype=float)
    successful_samples, outputs, failures = [], [], []
    for index, sample in enumerate(samples):
        parameters = dict(zip(names, map(float, sample), strict=True))
        try:
            output = np.asarray(model(parameters), dtype=float)
            if not np.all(np.isfinite(output)):
                raise ValueError("model returned non-finite output")
            successful_samples.append(sample)
            outputs.append(output)
        except Exception as exception:
            failures.append(
                ExperimentFailure(index, parameters, type(exception).__name__, str(exception))
            )
    return UncertaintyResult(
        np.asarray(successful_samples), np.asarray(outputs), tuple(failures), names
    )
