from __future__ import annotations

import pytest
from Home.api.research import compatible_platform_data, validate_selection
from Home.Data import DatasetKey
from Home.Data.application_catalog import (
    application_catalog,
    resolve_application_runtime_bundle,
)

pytestmark = pytest.mark.api


def _key(value: DatasetKey) -> dict[str, str]:
    return {
        "domain": value.domain,
        "source_id": value.source_id,
        "dataset_id": value.dataset_id,
        "version": value.version,
    }


def test_api_lists_only_compatible_packaged_uas_data():
    compatible = compatible_platform_data("crazyflie_2_1_public_v1")["items"]
    assert [item["key"]["domain"] for item in compatible] == [
        "uas-platform-parameters"
    ]


def test_validate_selection_digest_matches_runtime_bundle_digest():
    parameters = application_catalog().require_unambiguous("uas-platform-parameters")
    wire = {
        "domains": [
            {"domain": parameters.key.domain, "keys": [_key(parameters.key)]}
        ]
    }
    result = validate_selection(wire)
    bundle = resolve_application_runtime_bundle(wire)
    assert result == {
        "valid": True,
        "bundle_digest": bundle.digest,
        "conflicts": [],
        "warnings": [],
    }
