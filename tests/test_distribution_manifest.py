import importlib.util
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
        artifact.name: errors
        for artifact in artifacts
        if (errors := MODULE.validate(artifact))
    }
    assert not failures
