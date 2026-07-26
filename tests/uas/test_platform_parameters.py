from __future__ import annotations

import copy
import json
from importlib.resources import files
from pathlib import Path

import pytest
from Home.Data import DatasetRole, canonical_digest, canonical_json, uas_platform_data_descriptors
from Home.Data.errors import OverlayError
from Home.UAS.Platforms.parameters import load_parameter_package
from Home.UAS.Platforms.registry import capabilities, get_model_card, resolve_platform


def documents():
    root = Path("FlightDynamics/Home/UAS/Platforms/data/crazyflie_2_1_public_v1")
    return [
        json.loads(path.read_text())
        for path in root.glob("*.json")
        if path.name not in {"package.json", "provenance.json"}
    ]


def test_parameter_components_validate_strict_schema_and_source_classes():
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads(
        Path(
            "FlightDynamics/Home/UAS/Platforms/schema/platform-parameters-v1.schema.json"
        ).read_text()
    )
    seen = set()
    for document in documents():
        jsonschema.validate(document, schema)
        for record in document["records"]:
            assert record["record_id"] not in seen
            seen.add(record["record_id"])
            assert record["source"]["classification"] in {
                "manufacturer-public",
                "upstream-open-source",
                "observational-fit",
                "engineering-assumption",
                "calibration-required",
            }
            assert not Path(record["source"]["path"]).is_absolute()


def test_no_guessed_manufacturer_values_and_missing_values_are_disabled():
    records = [record for document in documents() for record in document["records"]]
    manufacturer = [
        record for record in records if record["source"]["classification"] == "manufacturer-public"
    ]
    assert (
        not manufacturer
    )  # pinned electronics README is CF1 provenance, not numeric CF2.1 evidence
    for record in records:
        if record["source"]["classification"] == "calibration-required":
            assert record["value"] is None and record["effective"]["enabled"] is False
        if record["source"]["classification"] == "engineering-assumption":
            assert (
                record["source"]["reason"]
                and record["uncertainty"] is not None
                or record["record_id"].startswith("platform.")
                or record["record_id"].endswith(("axes_frd", "rotation_directions"))
            )


def replacement(base, record_id, value, *, source_class="observational-fit"):
    record = json.loads(canonical_json(base.records[record_id]))
    record["value"] = value
    record["effective"] = {"enabled": True, "reason": "explicit test calibration"}
    record["source"] = {
        "classification": source_class,
        "digest": "a" * 64,
        "path": "calibration/test.json",
        "locator": "field:test",
        "parent_digest": "b" * 64,
    }
    return record


def overlay(base, *values, allowed=("rigid_body.",)):
    operations = []
    for record_id, value in values:
        operations.append(
            {
                "action": "replace",
                "record_id": record_id,
                "base_digest": base.digest,
                "old_value_digest": canonical_digest(base.records[record_id]),
                "value": replacement(base, record_id, value),
            }
        )
    return {
        "schema_version": "calibration-overlay-v1",
        "overlay_id": "test-calibration",
        "platform_id": base.platform_id,
        "base_digest": base.digest,
        "allowed_paths": list(allowed),
        "operations": operations,
        "provenance": {
            "classification": "observational-fit",
            "digest": "a" * 64,
            "path": "calibration/test.json",
            "locator": "dataset:test",
            "parent_digest": "b" * 64,
        },
    }


def test_physical_inertia_and_rotor_validators_reject_invalid_overlay():
    base = load_parameter_package("crazyflie_2_1_public_v1")
    bad = overlay(base, ("rigid_body.inertia_body_kg_m2", [[1, 2, 0], [0, 1, 0], [0, 0, 1]]))
    with pytest.raises(ValueError, match="inertia"):
        load_parameter_package(base.platform_id, (bad,))
    rotor = overlay(
        base, ("geometry.rotor_rotation_directions", [1, 1, 1, 1]), allowed=("geometry.",)
    )
    with pytest.raises(ValueError, match="rotation"):
        load_parameter_package(base.platform_id, (rotor,))


def test_overlay_digest_identity_immutability_authority_and_conflicts():
    base = load_parameter_package("crazyflie_2_1_public_v1")
    mass = overlay(base, ("rigid_body.mass_kg", 0.03))
    resolved = load_parameter_package(base.platform_id, (mass,))
    assert (
        base.value("rigid_body.mass_kg") == 0.027 and resolved.value("rigid_body.mass_kg") == 0.03
    )
    assert base.digest != resolved.digest and resolved.overlays == ("test-calibration",)
    stale = copy.deepcopy(mass)
    stale["base_digest"] = "0" * 64
    with pytest.raises(OverlayError, match="base digest"):
        load_parameter_package(base.platform_id, (stale,))
    identity = overlay(base, ("rigid_body.mass_kg", 0.03))
    identity["operations"][0]["record_id"] = "platform.units"
    with pytest.raises(OverlayError, match="not allowed"):
        load_parameter_package(base.platform_id, (identity,))
    with pytest.raises(OverlayError, match="conflict"):
        load_parameter_package(base.platform_id, (mass, copy.deepcopy(mass)))


def test_resolved_platform_cards_capabilities_and_catalog_roles_are_derived():
    resolved = resolve_platform(
        vehicle_type="multirotor", dynamics="six_dof_v1", platform_id="crazyflie_2_1_public_v1"
    )
    assert (
        resolved.parameters is not None and resolved.parameter_digest == resolved.parameters.digest
    )
    item = next(
        item for item in capabilities() if item["platform_id"] == resolved.definition.platform_id
    )
    assert item["capabilities"]["energy"] is False and item["capabilities"]["sensors"] is False
    assert item["parameter_coverage"]["calibration_required"]
    card = get_model_card(resolved.definition.platform_id)
    assert "parameters require explicit calibration" in card["limitations"][-1]
    descriptors = uas_platform_data_descriptors(Path.cwd())
    roles = {item.key.domain: item.role for item in descriptors}
    assert roles == {
        "uas-platform-parameters": DatasetRole.RUNTIME_AUTHORITY,
        "uas-observations": DatasetRole.REFERENCE_ONLY,
        "uas-calibration-overlay": DatasetRole.SUPPLEMENT,
        "uas-reference-documentation": DatasetRole.REFERENCE_ONLY,
    }
    observation = next(item for item in descriptors if item.key.domain == "uas-observations")
    assert observation.file_count == 0 and observation.lineage.parents


def test_parameter_resources_are_installed_package_resources():
    package = files("Home.UAS.Platforms").joinpath("data/crazyflie_2_1_public_v1/package.json")
    schema = files("Home.UAS.Platforms").joinpath("schema/platform-parameters-v1.schema.json")
    assert package.is_file() and schema.is_file()
