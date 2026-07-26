"""Trusted numerical-release replay bound to actual evaluator inputs."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from Home.UAS.Platforms.model import canonical_digest
from Home.UAS.Platforms.registry import resolve_platform

from .validation import (
    NUMERICAL_EVALUATOR_CONFIG,
    NUMERICAL_EVALUATOR_VERSION,
    evaluate_crazyflie_numerical_release,
    validate_numerical_release_artifact,
)


@dataclass(frozen=True, slots=True)
class ReplaySpecification:
    base: str
    overlay: str
    artifact: str | None = None
    seed: int = 1729
    evaluator_version: str = NUMERICAL_EVALUATOR_VERSION
    evaluator_config: dict = None

    def __post_init__(self):
        config = dict(NUMERICAL_EVALUATOR_CONFIG if self.evaluator_config is None else self.evaluator_config)
        object.__setattr__(self, "evaluator_config", config)
        if self.evaluator_version != NUMERICAL_EVALUATOR_VERSION or config != NUMERICAL_EVALUATOR_CONFIG:
            raise ValueError("unsupported evaluator version or config")

    @classmethod
    def load(cls, path):
        source = Path(path)
        value = json.loads(source.read_text(encoding="utf-8"))
        if not isinstance(value, dict) or set(value) - {
            "base", "overlay", "artifact", "seed", "evaluator_version", "evaluator_config"
        } or not {"base", "overlay"} <= set(value):
            raise ValueError("invalid replay specification")
        specification = cls(**value)
        return specification, source.parent


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def replay_input_hashes(base, overlay, resolved_platform):
    base = Path(base)
    overlay = Path(overlay)
    package = json.loads((base / "package.json").read_text(encoding="utf-8"))
    components = package.get("components")
    if not isinstance(components, list) or not components:
        raise ValueError("invalid base parameter package")
    hashes = {f"base_file:{name}": _sha256(base / name) for name in components}
    hashes.update(
        {
            "base_file:package.json": _sha256(base / "package.json"),
            "parameter_package_canonical": resolved_platform.parameter_digest,
            "overlay_file": _sha256(overlay),
            "overlay_canonical": canonical_digest(json.loads(overlay.read_text(encoding="utf-8"))),
            "evaluator_source": _sha256(Path(__file__).with_name("validation.py")),
            "evaluator_version": hashlib.sha256(NUMERICAL_EVALUATOR_VERSION.encode()).hexdigest(),
            "evaluator_config": canonical_digest(NUMERICAL_EVALUATOR_CONFIG),
        }
    )
    return dict(sorted(hashes.items()))


def trusted_replay(specification, root=Path("."), *, claimed_artifact=None):
    if not isinstance(specification, ReplaySpecification):
        raise TypeError("specification must be ReplaySpecification")
    root = Path(root)
    base = (root / specification.base).resolve()
    overlay = (root / specification.overlay).resolve()
    overlay_value = json.loads(overlay.read_text(encoding="utf-8"))
    resolved = resolve_platform(
        vehicle_type="multirotor",
        dynamics="six_dof_v1",
        platform_id="crazyflie_2_1_public_v1",
        parameter_overlays=(overlay_value,),
    )
    hashes = replay_input_hashes(base, overlay, resolved)
    actual = evaluate_crazyflie_numerical_release(
        resolved, input_hashes=hashes, seed=specification.seed
    )
    claim = claimed_artifact
    if claim is None and specification.artifact is not None:
        claim = json.loads((root / specification.artifact).read_text(encoding="utf-8"))
    if claim is not None:
        validate_numerical_release_artifact(claim)
        if canonical_digest(claim) != canonical_digest(actual):
            raise ValueError("trusted replay artifact mismatch")
    return actual
