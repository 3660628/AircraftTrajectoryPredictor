"""Numerically strict tolerance primitives for multi-evidence acceptance."""

from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import median
from typing import Iterable, Sequence


@dataclass(frozen=True)
class RobustStatistics:
    median: float
    mad: float
    scaled_mad: float


@dataclass(frozen=True)
class ConvergenceEstimate:
    observed_order: float | None
    status: str
    noise_limited: bool
    coarse_difference: float
    fine_difference: float


def _finite(values: Iterable[float], name: str) -> tuple[float, ...]:
    result = tuple(float(value) for value in values)
    if not result or not all(math.isfinite(value) for value in result):
        raise ValueError(f"{name} must be non-empty and finite")
    return result


def quantization_bound(
    resolutions: Iterable[float], *, mode: str = "worst_case"
) -> float:
    """Bound rounding error; RSS is statistical and assumes independent errors."""
    steps = _finite(resolutions, "resolutions")
    if any(step <= 0.0 for step in steps):
        raise ValueError("resolutions must be positive")
    half_steps = tuple(step / 2.0 for step in steps)
    if mode == "rss":
        return math.sqrt(math.fsum(value * value for value in half_steps))
    if mode == "worst_case":
        return math.fsum(half_steps)
    raise ValueError("mode must be 'rss' or 'worst_case'")


def first_order_bound(
    jacobian: Sequence[Sequence[float]],
    *,
    covariance: Sequence[Sequence[float]] | None = None,
    input_bounds: Sequence[float] | None = None,
) -> tuple[float, ...]:
    rows = tuple(_finite(row, "jacobian row") for row in jacobian)
    if not rows or len({len(row) for row in rows}) != 1:
        raise ValueError("jacobian must be a non-empty rectangular matrix")
    width = len(rows[0])
    if (covariance is None) == (input_bounds is None):
        raise ValueError("provide exactly one of covariance or input_bounds")
    if input_bounds is not None:
        bounds = _finite(input_bounds, "input_bounds")
        if len(bounds) != width or any(value < 0.0 for value in bounds):
            raise ValueError("input_bounds must match columns and be non-negative")
        return tuple(math.fsum(abs(term) * bound for term, bound in zip(row, bounds, strict=True)) for row in rows)

    matrix = tuple(_finite(row, "covariance row") for row in covariance or ())
    if len(matrix) != width or any(len(row) != width for row in matrix):
        raise ValueError("covariance must be square and match jacobian columns")
    max_abs_element = max(abs(value) for row in matrix for value in row)
    if max_abs_element == 0.0:
        return tuple(0.0 for _ in rows)
    normalized_matrix = tuple(
        tuple(value / max_abs_element for value in row) for row in matrix
    )
    tolerance = math.ulp(1.0) * width * 16.0
    if any(normalized_matrix[i][i] < -tolerance for i in range(width)):
        raise ValueError("covariance diagonal must be non-negative")
    if any(
        abs(normalized_matrix[i][j] - normalized_matrix[j][i]) > tolerance
        for i in range(width)
        for j in range(width)
    ):
        raise ValueError("covariance must be symmetric")

    # Symmetric pivoted LDL^T verifies the complete matrix, independent of J.
    work = [list(row) for row in normalized_matrix]
    for pivot in range(width):
        selected = max(range(pivot, width), key=lambda index: work[index][index])
        if selected != pivot:
            work[pivot], work[selected] = work[selected], work[pivot]
            for row in work:
                row[pivot], row[selected] = row[selected], row[pivot]
        diagonal = work[pivot][pivot]
        if diagonal < -tolerance:
            raise ValueError("covariance must be positive semidefinite")
        if diagonal <= tolerance:
            if any(abs(work[index][pivot]) > tolerance for index in range(pivot + 1, width)):
                raise ValueError("covariance must be positive semidefinite")
            continue
        for row in range(pivot + 1, width):
            multiplier = work[row][pivot] / diagonal
            for column in range(row, width):
                value = work[column][row] - multiplier * work[column][pivot]
                work[column][row] = value
                work[row][column] = value

    output = []
    for row in rows:
        variance = math.fsum(row[i] * matrix[i][j] * row[j] for i in range(width) for j in range(width))
        if variance < -tolerance:
            raise ValueError("covariance yields negative variance")
        output.append(math.sqrt(max(0.0, variance)))
    return tuple(output)


def robust_location_scale(values: Iterable[float], *, scale_factor: float = 1.4826) -> RobustStatistics:
    sample = _finite(values, "values")
    if not math.isfinite(scale_factor) or scale_factor <= 0.0:
        raise ValueError("scale_factor must be positive and finite")
    center = median(sample)
    mad = median(abs(value - center) for value in sample)
    return RobustStatistics(center, mad, scale_factor * mad)


def normalized_norm(residuals: Iterable[float], scales: Iterable[float], *, order: float = 2.0) -> float:
    values = _finite(residuals, "residuals")
    denominators = _finite(scales, "scales")
    if len(values) != len(denominators):
        raise ValueError("residuals and scales must have equal length")
    if any(scale <= 0.0 for scale in denominators):
        raise ValueError("scales must be positive")
    normalized = tuple(abs(value / scale) for value, scale in zip(values, denominators, strict=True))
    if order == math.inf:
        return max(normalized)
    if not math.isfinite(order) or order < 1.0:
        raise ValueError("order must be at least one or infinity")
    return math.fsum(value**order for value in normalized) ** (1.0 / order)


def convergence_order(
    step_sizes: Sequence[float],
    estimates: Sequence[float],
    *,
    noise_floor: float = 0.0,
) -> ConvergenceEstimate:
    steps = _finite(step_sizes, "step_sizes")
    values = _finite(estimates, "estimates")
    if len(steps) != 3 or len(values) != 3:
        raise ValueError("exactly three step sizes and estimates are required")
    if any(step <= 0.0 for step in steps) or not steps[0] > steps[1] > steps[2]:
        raise ValueError("step sizes must be strictly decreasing and positive")
    if not math.isfinite(noise_floor) or noise_floor < 0.0:
        raise ValueError("noise_floor must be non-negative and finite")
    first_ratio = steps[0] / steps[1]
    second_ratio = steps[1] / steps[2]
    if not math.isclose(first_ratio, second_ratio, rel_tol=1e-9, abs_tol=0.0):
        raise ValueError("Richardson order requires a constant refinement ratio")
    coarse = values[0] - values[1]
    fine = values[1] - values[2]
    if abs(coarse) <= noise_floor or abs(fine) <= noise_floor:
        return ConvergenceEstimate(None, "noise_limited", True, coarse, fine)
    if (coarse > 0.0) != (fine > 0.0):
        return ConvergenceEstimate(None, "oscillatory/non_asymptotic", False, coarse, fine)
    ratio = abs(coarse / fine)
    if ratio <= 1.0:
        return ConvergenceEstimate(None, "non_asymptotic", False, coarse, fine)
    order = math.log(ratio) / math.log(first_ratio)
    if not math.isfinite(order) or order <= 0.0:
        return ConvergenceEstimate(None, "non_asymptotic", False, coarse, fine)
    return ConvergenceEstimate(order, "asymptotic", False, coarse, fine)
