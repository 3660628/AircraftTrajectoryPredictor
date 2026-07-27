import importlib.util
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts" / "check_distribution.py"
SPEC = importlib.util.spec_from_file_location("check_distribution", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_built_distribution_manifests() -> None:
    artifacts = sorted(Path("dist").glob("*.whl")) + sorted(Path("dist").glob("*.tar.gz"))
    if not artifacts:
        pytest.skip("build artifacts are checked by the release job")
    failures = {
        artifact.name: errors for artifact in artifacts if (errors := MODULE.validate(artifact))
    }
    assert not failures


def test_pytest_excludes_external_bada_data() -> None:
    import tomllib

    with Path("pyproject.toml").open("rb") as stream:
        pytest_options = tomllib.load(stream)["tool"]["pytest"]["ini_options"]

    excluded = pytest_options.get("norecursedirs", [])
    assert "FlightDynamics/Home/Bada381DataFiles" in excluded
    assert "FlightDynamics/Home/Tests" not in excluded
    assert "tests" not in excluded


def test_local_agent_state_is_gitignored() -> None:
    result = subprocess.run(
        ["git", "check-ignore", "--quiet", ".omc/state/subagent-tracking.json"],
        cwd=Path(__file__).parents[1],
        check=False,
    )
    assert result.returncode == 0


def test_uas_raw_cache_and_large_formats_are_forbidden() -> None:
    assert MODULE._is_forbidden("Home/UAS/PublicData/raw/source/log.ulg")
    assert MODULE._is_forbidden("datasets/terrain.tif")
    assert MODULE._is_forbidden("datasets/telemetry.hdf5")


def test_source_distribution_requires_canonical_and_compatibility_tutorials() -> None:
    assert "docs/TUTORIAL.md" in MODULE.REQUIRED_PATH_SUFFIXES
    assert "docs/TUTORIAL.zh-CN.md" in MODULE.REQUIRED_PATH_SUFFIXES
