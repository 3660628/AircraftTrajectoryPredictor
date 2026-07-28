from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path


def test_research_import_does_not_require_fastapi_and_create_app_error_is_clear():
    script = r"""
import importlib.abc
import sys

class BlockFastAPI(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if fullname == "fastapi" or fullname.startswith("fastapi."):
            raise ModuleNotFoundError("blocked optional dependency", name="fastapi")
        return None

sys.meta_path.insert(0, BlockFastAPI())
from Home.api.research import catalog
import Home.api as api
assert catalog is not None
assert "create_app" not in api.__dict__
try:
    from Home.api import create_app
except ModuleNotFoundError as exc:
    message = str(exc)
    assert "optional web dependencies" in message
    assert "[web]" in message
else:
    raise AssertionError("create_app unexpectedly imported without FastAPI")
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_core_physics_config_collects_without_web_dependencies():
    script = r"""
import importlib.abc
import pytest
import sys

class BlockWebDependencies(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if fullname in {"fastapi", "pydantic"} or fullname.startswith(("fastapi.", "pydantic.")):
            raise ModuleNotFoundError(
                "blocked optional web dependency", name=fullname.split(".", 1)[0]
            )
        return None

sys.meta_path.insert(0, BlockWebDependencies())
raise SystemExit(pytest.main(["--collect-only", "-q", "tests/test_physics_config.py"]))
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        check=False,
        capture_output=True,
        text=True,
        env={"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"},
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_core_tests_do_not_import_home_api():
    tests_root = Path(__file__).parent
    violations = []
    for test_file in tests_root.rglob("*.py"):
        if tests_root / "api" in test_file.parents:
            continue
        module = ast.parse(test_file.read_text(encoding="utf-8"), filename=str(test_file))
        for node in ast.walk(module):
            if isinstance(node, ast.Import):
                imported = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                imported = [node.module or ""]
            else:
                continue
            if any(name == "Home.api" or name.startswith("Home.api.") for name in imported):
                violations.append(f"{test_file.relative_to(tests_root)}:{node.lineno}")

    assert violations == []


def _pytest_marker_names(node):
    return {
        marker.attr
        for marker in ast.walk(node)
        if isinstance(marker, ast.Attribute)
        and isinstance(marker.value, ast.Attribute)
        and isinstance(marker.value.value, ast.Name)
        and marker.value.value.id == "pytest"
        and marker.value.attr == "mark"
    }


def _contains_restricted_bada_path(node, tainted_names):
    return any(
        (
            isinstance(child, ast.Constant)
            and isinstance(child.value, str)
            and "Bada381DataFiles" in child.value
        )
        or (isinstance(child, ast.Name) and child.id in tainted_names)
        for child in ast.walk(node)
    )


def test_core_tests_do_not_access_project_bada_directory():
    tests_root = Path(__file__).parent
    violations = []
    for test_file in tests_root.rglob("*.py"):
        module = ast.parse(test_file.read_text(encoding="utf-8"), filename=str(test_file))
        module_markers = set()
        restricted_globals = set()
        for statement in module.body:
            if isinstance(statement, ast.Assign):
                assigned = {
                    target.id for target in statement.targets if isinstance(target, ast.Name)
                }
                if "pytestmark" in assigned:
                    module_markers.update(_pytest_marker_names(statement.value))
                if _contains_restricted_bada_path(statement.value, set()) and not any(
                    isinstance(node, ast.Name) and node.id == "tmp_path"
                    for node in ast.walk(statement.value)
                ):
                    restricted_globals.update(assigned)

        for test in module.body:
            if not isinstance(test, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if not test.name.startswith("test_"):
                continue
            markers = module_markers | _pytest_marker_names(test)
            if markers & {"local_bada", "licensed_data"}:
                continue

            tainted_names = set(restricted_globals)
            changed = True
            while changed:
                changed = False
                for node in ast.walk(test):
                    if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                        continue
                    value = node.value
                    if value is None or not _contains_restricted_bada_path(value, tainted_names):
                        continue
                    if any(
                        isinstance(child, ast.Name) and child.id == "tmp_path"
                        for child in ast.walk(value)
                    ):
                        continue
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    names = {target.id for target in targets if isinstance(target, ast.Name)}
                    if not names <= tainted_names:
                        tainted_names.update(names)
                        changed = True

            for call in (node for node in ast.walk(test) if isinstance(node, ast.Call)):
                if not _contains_restricted_bada_path(call, tainted_names):
                    continue
                if isinstance(call.func, ast.Name) and call.func.id in {"Path", "str", "repr"}:
                    continue
                if (
                    isinstance(call.func, ast.Attribute)
                    and isinstance(call.func.value, ast.Attribute)
                    and isinstance(call.func.value.value, ast.Name)
                    and call.func.value.value.id == "os"
                    and call.func.value.attr == "environ"
                    and call.func.attr == "get"
                ):
                    continue
                violations.append(f"{test_file.relative_to(tests_root)}:{call.lineno}")

    assert violations == []


def test_corrected_full_mission_tests_declare_local_bada_markers():
    test_file = Path(__file__).parent / "physics" / "test_corrected_full_mission.py"
    module = ast.parse(test_file.read_text(encoding="utf-8"))

    marker_names = {
        node.attr
        for statement in module.body
        if isinstance(statement, ast.Assign)
        and any(
            isinstance(target, ast.Name) and target.id == "pytestmark"
            for target in statement.targets
        )
        for node in ast.walk(statement.value)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Attribute)
        and isinstance(node.value.value, ast.Name)
        and node.value.value.id == "pytest"
        and node.value.attr == "mark"
    }
    test_names = {
        node.name
        for node in module.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test_")
    }

    assert marker_names == {"local_bada", "licensed_data"}
    assert test_names == {
        "test_ground_to_airborne_nominal_requires_version_matched_gpf_rules",
        "test_ground_to_airborne_capture_completes_with_fixture_rules",
        "test_real_apf_airborne_phase_chain_preserves_dual_hp_and_event_order",
        "test_real_apf_airborne_phase_chain_has_stable_dt_refinement",
    }


def test_core_source_has_no_top_level_optional_or_api_imports():
    home = Path("FlightDynamics/Home")
    violations = []
    forbidden = ("pyarrow", "pandas", "fastapi", "Home.api")
    for source in home.rglob("*.py"):
        relative = source.relative_to(home)
        if relative.parts[0] in {"api", "Bada381DataFiles"}:
            continue
        module = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
        for node in module.body:
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            if any(
                name == prefix or name.startswith(prefix + ".")
                for name in names
                for prefix in forbidden
            ):
                violations.append(f"{relative}:{node.lineno}")
    assert violations == []


def test_core_ci_selection_excludes_optional_scientific_assets():
    workflow = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "not local_raw" in workflow and "not local_bada" in workflow
    assert "not licensed_data" in workflow and "not external_oracle" in workflow
    core = workflow.split("scientific-synthetic:", 1)[0]
    assert "not parquet" in core
    assert ".[dev,parquet]" not in core and ".[dev,web]" not in core


def test_crazypad_parquet_tests_are_marked_and_run_with_the_extra():
    config = Path("pyproject.toml").read_text(encoding="utf-8")
    assert '"parquet: requires the optional pyarrow Parquet dependencies"' in config

    test_file = Path("tests/uas/test_crazypad.py")
    module = ast.parse(test_file.read_text(encoding="utf-8"), filename=str(test_file))
    parquet_tests = {
        test.name
        for test in module.body
        if isinstance(test, (ast.FunctionDef, ast.AsyncFunctionDef))
        and "parquet" in _pytest_marker_names(test)
    }
    assert parquet_tests == {
        "test_persistent_normalization_reuses_concurrent_winner",
        "test_persistent_normalization_rejects_inconsistent_concurrent_winner",
    }

    workflow = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    parquet = workflow.split("\n  parquet:", 1)[1].split("\n  distribution:", 1)[0]
    assert (
        'python -m pip install -e ".[dev,parquet]"' in parquet
        or "uv sync --frozen --extra dev --extra parquet" in parquet
    )
    assert (
        "python -m pytest tests/test_optional_formats.py tests/test_stage2_orchestration.py"
        in parquet
        or "uv run --no-sync pytest tests/test_optional_formats.py tests/test_stage2_orchestration.py"
        in parquet
    )
    assert (
        "python -m pytest tests/uas/test_crazypad.py -m parquet" in parquet
        or "uv run --no-sync pytest tests/uas/test_crazypad.py -m parquet" in parquet
    )


def test_observational_claim_workflow_uses_strict_complete_bundle_helper():
    producer = Path(".github/workflows/nightly-public-evidence.yml").read_text(encoding="utf-8")
    consumer = Path(".github/workflows/trusted-evidence-consumer.yml").read_text(encoding="utf-8")
    assert "source_id:" in producer and "_url:" not in producer
    assert "gh api" in consumer and "--signer-workflow" in consumer
    assert "scripts/check_trusted_artifact_bundle.py" in consumer
    for required in (
        "--expected-repository",
        "--expected-run-id",
        "--expected-head-sha",
        "--expected-bundle-sha256",
    ):
        assert required in consumer
    helper = Path("scripts/check_trusted_artifact_bundle.py").read_text(encoding="utf-8")
    for required in ("--statistics", "--civil-replay", "--normalized-map", "--segment-artifact"):
        assert required in helper
