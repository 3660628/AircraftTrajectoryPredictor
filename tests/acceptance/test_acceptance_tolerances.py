from __future__ import annotations

import math

import pytest
from support.acceptance_tolerances import (
    convergence_order,
    first_order_bound,
    normalized_norm,
    quantization_bound,
    robust_location_scale,
)


def test_quantization_bound_defaults_to_worst_case_and_names_rss_assumption():
    assert quantization_bound([0.2, 0.1]) == pytest.approx(0.15)
    # RSS is opt-in and valid only for statistically independent errors.
    assert quantization_bound([0.2, 0.1], mode="rss") == pytest.approx(
        math.hypot(0.1, 0.05)
    )


def test_first_order_jacobian_propagation_supports_correlated_and_bounds():
    jacobian = [[2.0, -1.0], [0.5, 3.0]]
    covariance = [[0.04, 0.01], [0.01, 0.09]]
    propagated = first_order_bound(jacobian, covariance=covariance)
    assert propagated == pytest.approx((0.21**0.5, 0.85**0.5))
    assert first_order_bound(jacobian, input_bounds=[0.2, 0.1]) == pytest.approx((0.5, 0.4))


def test_robust_median_mad_resists_an_outlier():
    stats = robust_location_scale([1.0, 1.1, 0.9, 50.0])
    assert stats.median == pytest.approx(1.05)
    assert stats.mad == pytest.approx(0.1)
    assert stats.scaled_mad == pytest.approx(0.14826)


def test_normalized_norm_uses_strict_positive_scales():
    assert normalized_norm([3.0, 4.0], [3.0, 2.0]) == pytest.approx((1.0 + 4.0) ** 0.5)
    assert normalized_norm([3.0, 4.0], [3.0, 2.0], order=math.inf) == 2.0
    with pytest.raises(ValueError, match="positive"):
        normalized_norm([1.0], [0.0])


def test_richardson_order_and_noise_floor_detection():
    estimate = convergence_order([0.2, 0.1, 0.05], [1.04, 1.01, 1.0025])
    assert estimate.observed_order == pytest.approx(2.0)
    assert not estimate.noise_limited

    noisy = convergence_order([0.2, 0.1, 0.05], [1.0, 1.0 + 1e-13, 1.0], noise_floor=1e-12)
    assert noisy.observed_order is None and noisy.noise_limited
    assert noisy.status == "noise_limited"

    oscillatory = convergence_order([0.2, 0.1, 0.05], [1.04, 0.99, 1.0025])
    assert oscillatory.observed_order is None
    assert oscillatory.status == "oscillatory/non_asymptotic"
    assert oscillatory.coarse_difference > 0.0
    assert oscillatory.fine_difference < 0.0


@pytest.mark.parametrize(
    "call",
    [
        lambda: quantization_bound([float("nan")]),
        lambda: first_order_bound([[1.0]], covariance=[[-1.0]]),
        lambda: robust_location_scale([]),
        lambda: normalized_norm([1.0], [1.0, 2.0]),
        lambda: convergence_order([0.2, 0.1, 0.04], [1.0, 0.5, 0.25]),
    ],
)
def test_all_tolerance_primitives_enforce_finite_domains(call):
    with pytest.raises(ValueError):
        call()


@pytest.mark.parametrize("jacobian", [[[1.0, 0.0]], [[0.0, 1.0]], [[1.0, -1.0]]])
def test_indefinite_covariance_is_rejected_before_any_jacobian_propagation(jacobian):
    with pytest.raises(ValueError, match="positive semidefinite"):
        first_order_bound(jacobian, covariance=[[1.0, 2.0], [2.0, 1.0]])


def test_covariance_allows_scale_appropriate_roundoff():
    covariance = [[1.0, 1.0 + math.ulp(1.0)], [1.0 + math.ulp(1.0), 1.0]]
    assert first_order_bound([[1.0, -1.0]], covariance=covariance) == pytest.approx((0.0,))


def test_covariance_psd_check_is_scale_invariant_and_allows_zero_matrix():
    with pytest.raises(ValueError, match="positive semidefinite"):
        first_order_bound([[1.0, 0.0]], covariance=[[1e-20, 2e-20], [2e-20, 1e-20]])

    assert first_order_bound([[1.0, -1.0]], covariance=[[0.0, 0.0], [0.0, 0.0]]) == (0.0,)


def test_richardson_same_sign_subnormal_product_is_not_oscillatory():
    estimate = convergence_order(
        [0.2, 0.1, 0.05],
        [3.75e-200, 7.5e-201, 0.0],
    )

    assert estimate.coarse_difference > 0.0
    assert estimate.fine_difference > 0.0
    assert estimate.status == "asymptotic"
    assert estimate.observed_order == pytest.approx(2.0)
