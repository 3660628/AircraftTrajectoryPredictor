"""Small, simulator-agnostic calibration workflow with optional SciPy."""

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class CalibrationResult:
    parameter_names: tuple[str, ...]
    values: np.ndarray
    training_rmse: float
    validation_rmse: float
    success: bool
    method: str

    @property
    def overlay(self):
        return dict(zip(self.parameter_names, map(float, self.values), strict=True))


def split_training_validation(observations, validation_fraction=0.25, seed=0):
    values = np.asarray(observations, dtype=float)
    if values.ndim == 0 or len(values) < 2:
        raise ValueError("at least two observations are required")
    if not 0.0 < validation_fraction < 1.0:
        raise ValueError("validation_fraction must be between zero and one")
    indices = np.random.default_rng(seed).permutation(len(values))
    validation_count = max(1, int(round(len(values) * validation_fraction)))
    return values[indices[validation_count:]], values[indices[:validation_count]]


def calibrate(
    model, parameter_names, initial, training, validation, bounds=(0.5, 1.5), robust=True
):
    """Fit model(params, observations)->residuals and report held-out RMSE."""
    names = tuple(parameter_names)
    x0 = np.asarray(initial, dtype=float)
    if len(names) != len(x0):
        raise ValueError("parameter names and initial values differ in length")
    training = np.asarray(training, dtype=float)
    validation = np.asarray(validation, dtype=float)
    lower, upper = (np.broadcast_to(np.asarray(item, dtype=float), x0.shape) for item in bounds)

    def residuals(values, observations):
        result = np.asarray(model(dict(zip(names, values, strict=True)), observations), dtype=float)
        return result.ravel()

    method = "numpy-grid"
    success = True
    try:
        from scipy.optimize import least_squares

        fit = least_squares(
            lambda values: residuals(values, training),
            x0,
            bounds=(lower, upper),
            loss="soft_l1" if robust else "linear",
        )
        values, success, method = fit.x, bool(fit.success), "scipy-least-squares"
    except ImportError:
        axes = [np.linspace(lo, hi, 9) for lo, hi in zip(lower, upper, strict=True)]
        candidates = np.asarray(np.meshgrid(*axes)).reshape(len(x0), -1).T
        losses = [np.mean(residuals(candidate, training) ** 2) for candidate in candidates]
        values = candidates[int(np.argmin(losses))]
    train_residual = residuals(values, training)
    validation_residual = residuals(values, validation)
    return CalibrationResult(
        names,
        values,
        float(np.sqrt(np.mean(train_residual**2))),
        float(np.sqrt(np.mean(validation_residual**2))),
        success,
        method,
    )


def synthetic_recovery(
    simulator,
    predictor,
    parameter_names,
    truth,
    inputs,
    noise_std=0.0,
    seed=0,
    validation_fraction=0.25,
    **calibration_options,
):
    """Generate synthetic targets, split input/target rows, and recover parameter scales."""
    names = tuple(parameter_names)
    inputs = np.asarray(inputs, dtype=float)
    targets = np.asarray(simulator(dict(truth), inputs), dtype=float)
    targets = targets + np.random.default_rng(seed).normal(0.0, noise_std, targets.shape)
    indices = np.random.default_rng(seed).permutation(len(inputs))
    validation_count = max(1, int(round(len(inputs) * validation_fraction)))
    validation_indices, training_indices = indices[:validation_count], indices[validation_count:]
    training = (inputs[training_indices], targets[training_indices])
    validation = (inputs[validation_indices], targets[validation_indices])

    def residuals(parameters, dataset):
        x, expected = dataset
        return np.asarray(predictor(parameters, x), dtype=float) - expected

    return calibrate(
        residuals, names, np.ones(len(names)), training, validation, **calibration_options
    )
