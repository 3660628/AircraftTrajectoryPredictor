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


def test_corrected_full_mission_tests_declare_local_bada_markers():
    test_file = Path(__file__).parent / "physics" / "test_corrected_full_mission.py"
    module = ast.parse(test_file.read_text(encoding="utf-8"))

    marker_names = {
        node.attr
        for statement in module.body
        if isinstance(statement, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "pytestmark" for target in statement.targets)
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
        "test_real_opf_apf_corrected_mission_covers_all_standard_phases_without_legacy",
        "test_corrected_full_mission_has_stable_dt_refinement",
    }
