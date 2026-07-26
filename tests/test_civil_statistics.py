from __future__ import annotations

import json

import pytest
from Home.Validation.civil_statistics import FROZEN_THRESHOLDS, build_civil_statistics

pytestmark = [pytest.mark.observational, pytest.mark.invariant]


def test_statistics_thresholds_require_release_three_dates_and_coverage():
    assert FROZEN_THRESHOLDS == {
        "status": "research-provisional",
        "source": "repository-frozen-not-fit-to-observation-date",
        "minimumGroupsPerCell": 30,
        "minimumWindowsPerCell": 100,
        "minimumDatesPerCell": 3,
        "minimumOverallCoverage": 0.95,
        "minimumPhaseCoverage": 0.90,
    }


def test_statistics_fail_closed_on_untrusted_replay(tmp_path):
    replay = tmp_path / "replay"
    replay.mkdir()
    (replay / "result.json").write_text(json.dumps({"forged": True}))
    with pytest.raises(ValueError, match="incomplete"):
        build_civil_statistics(replay, tmp_path / "statistics", bootstrap_samples=1)
