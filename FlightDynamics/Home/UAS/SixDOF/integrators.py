"""Pure fixed-step RK4 integration with optional weighted stage diagnostics."""

from dataclasses import dataclass, replace

import numpy as np

from .frames import normalize_quaternion


@dataclass(frozen=True, slots=True)
class RK4StepDiagnostics:
    """Diagnostics sampled at the four RK4 stages and integrated consistently."""

    stages: tuple[object, object, object, object]
    weighted: dict[str, object]


def _weighted_diagnostics(stages):
    weights = (1.0, 2.0, 2.0, 1.0)
    names = set.intersection(
        *(
            set(vars(stage)) if hasattr(stage, "__dict__") else set(stage.__dataclass_fields__)
            for stage in stages
        )
    )
    values = {}
    for name in names:
        samples = [getattr(stage, name) for stage in stages]
        if all(isinstance(value, (int, float, np.number, bool)) for value in samples):
            values[name] = float(
                sum(w * float(value) for w, value in zip(weights, samples, strict=True)) / 6
            )
    return values


def rk4_step(state, dt_s, layout, derivative, *, collect_diagnostics=False):
    """Advance one step; legacy callers still receive only the state.

    When ``collect_diagnostics`` is true, ``derivative`` may return either a
    derivative or ``(derivative, diagnostics)``.  The result is
    ``(state, RK4StepDiagnostics)`` and scalar diagnostic powers are combined
    with the same 1/6, 2/6, 2/6, 1/6 quadrature as the state derivative.
    """
    dt = float(dt_s)
    if not np.isfinite(dt) or dt <= 0:
        raise ValueError("dt_s must be positive")
    y = layout.pack(state)
    diagnostics = []

    def f(v):
        result = derivative(layout.unpack(v))
        if collect_diagnostics:
            if not isinstance(result, tuple) or len(result) != 2:
                raise ValueError("diagnostic RK4 derivative must return (derivative, diagnostics)")
            result, diagnostic = result
            diagnostics.append(diagnostic)
        return layout.pack_derivative(result)

    k1 = f(y)
    k2 = f(y + 0.5 * dt * k1)
    k3 = f(y + 0.5 * dt * k2)
    k4 = f(y + dt * k3)
    result = layout.unpack(y + dt * (k1 + 2 * k2 + 2 * k3 + k4) / 6)
    result = replace(
        result,
        quaternion_body_to_enu_wxyz=tuple(normalize_quaternion(result.quaternion_body_to_enu_wxyz)),
    )
    if not collect_diagnostics:
        return result
    stages = tuple(diagnostics)
    return result, RK4StepDiagnostics(stages, _weighted_diagnostics(stages))
