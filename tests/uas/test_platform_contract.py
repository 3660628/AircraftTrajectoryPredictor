from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest
from Home.Simulation import UASConfig, UASPoint
from Home.UAS.Platforms.model import EvidenceStatus, EvidenceVerdict, RunProvenance
from Home.UAS.Platforms.registry import (
    capabilities,
    get_data_card,
    get_model_card,
    resolve_platform,
)


def test_static_selection_defaults_compatibility_and_unknown_ids():
    point = resolve_platform(vehicle_type="multirotor", dynamics="point_mass_v1")
    quad = resolve_platform(vehicle_type="multirotor", dynamics="six_dof_v1")
    assert point.definition.platform_id == "uas-point-mass-v1"
    assert quad.definition.platform_id == "research_quadrotor_v1"
    crazyflie = resolve_platform(vehicle_type="multirotor", dynamics="six_dof_v1", platform_id="crazyflie_2_1_public_v1", instantiate=True)
    assert crazyflie.definition.experimental and crazyflie.model.model_id == "crazyflie_2_1_public_v1"
    with pytest.raises(ValueError, match="incompatible"):
        resolve_platform(vehicle_type="fixed-wing", dynamics="six_dof_v1", platform_id="crazyflie_2_1_public_v1")
    with pytest.raises(ValueError, match="unknown platform_id"):
        resolve_platform(vehicle_type="multirotor", dynamics="six_dof_v1", platform_id="user.module:factory")


def test_capabilities_cards_and_canonical_digests_are_stable():
    first = capabilities()
    second = capabilities()
    assert first == second and tuple(x["model_id"] for x in first) == tuple(sorted(x["model_id"] for x in first))
    crazyflie = next(x for x in first if x["model_id"] == "crazyflie_2_1_public_v1")
    assert all(len(crazyflie[key]) == 64 for key in ("model_digest", "model_card_digest", "data_card_digest", "platform_digest"))
    card = get_model_card("crazyflie_2_1_public_v1")
    data = get_data_card("uas")
    assert card["claims"]["observational"] == card["claims"]["reality_accuracy"] == "insufficient"
    assert card["experimental"] is True and len(card["digest"]) == len(data["digest"]) == 64


def test_evidence_cannot_promote_reality_without_observations():
    with pytest.raises(ValueError, match="observational"):
        EvidenceStatus(observational=EvidenceVerdict.INSUFFICIENT, reality_accuracy=EvidenceVerdict.PASS)


def test_run_provenance_rejects_absolute_paths_and_nonfinite_values():
    base = dict(platform_id="p", dynamics="d", model_id=None, model_digest="0" * 64, model_card_digest="1" * 64, data_card_digest="2" * 64, platform_digest="3" * 64, implementation="i", experimental=True)
    with pytest.raises(ValueError, match="relative"):
        RunProvenance(**base, artifacts=(Path("/tmp/result.json"),))
    with pytest.raises(ValueError, match="NaN"):
        RunProvenance(**base, numerical_settings={"dt": float("nan")})


def test_legacy_uas_defaults_remain_unchanged():
    point = UASConfig(vehicle_type="multirotor", waypoints=(UASPoint(1, 0, 20),))
    six = UASConfig(vehicle_type="multirotor", waypoints=(UASPoint(1, 0, 20),), dynamics="six_dof_v1")
    assert (point.platform_id, point.model_id) == ("uas-point-mass-v1", None)
    assert (six.platform_id, six.model_id) == ("research_quadrotor_v1", "research_quadrotor_v1")


def test_platform_json_artifacts_validate_against_strict_schemas():
    jsonschema = pytest.importorskip("jsonschema")
    root = Path(__file__).parents[2] / "FlightDynamics/Home/UAS/Platforms"
    for kind in ("platform", "model-card", "data-card"):
        schema = json.loads((root / f"schema/{kind}-v1.schema.json").read_text())
        suffix = {"platform": ".platform.json", "model-card": ".model-card.json", "data-card": ".data-card.json"}[kind]
        for path in (root / "data").glob(f"*{suffix}"):
            jsonschema.validate(json.loads(path.read_text()), schema)


def test_security_sensitive_packages_do_not_use_dynamic_imports():
    home = Path(__file__).parents[2] / "FlightDynamics/Home"
    paths = list((home / "UAS/Platforms").rglob("*.py")) + list((home / "UAS/SixDOF").rglob("*.py")) + [home / "Simulation/uas.py"] + list((home / "api").glob("*.py"))
    violations = []
    for path in paths:
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and ((isinstance(node.func, ast.Name) and node.func.id == "__import__") or (isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id == "importlib" and node.func.attr == "import_module")):
                violations.append(f"{path}:{node.lineno}")
    assert not violations
