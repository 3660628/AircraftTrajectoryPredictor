from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import manage_observation_data as observations

ALL_COMMANDS = tuple(observations.COMMAND_HANDLERS)


def _catalog(catalog_id: str) -> dict[str, object]:
    return {"catalogId": catalog_id, "sources": []}


def _run_stubbed(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    command: str,
    *extra: str,
) -> tuple[int, dict[str, object], str, Path]:
    loaded_path = None

    def load_catalog(path: Path) -> dict[str, object]:
        nonlocal loaded_path
        loaded_path = path
        return _catalog("selected-catalog")

    monkeypatch.setattr(observations, "load_catalog", load_catalog)
    monkeypatch.setattr(observations, "state_root", lambda path: tmp_path / "state")
    monkeypatch.setattr(observations, "observation_lake_cap", lambda value: 1234)
    monkeypatch.setitem(
        observations.COMMAND_HANDLERS,
        command,
        lambda context: {"handled": command, "family": context.catalog_family},
    )
    result = observations.main([command, "--project-root", str(tmp_path), *extra])
    captured = capsys.readouterr()
    return result, json.loads(captured.out), captured.err, loaded_path


@pytest.mark.parametrize("command", ALL_COMMANDS)
def test_every_command_routes_through_a_handler_with_command_aware_default(
    monkeypatch, capsys, tmp_path, command
):
    code, output, stderr, loaded_path = _run_stubbed(
        monkeypatch, capsys, tmp_path, command
    )
    expected_family = "civil" if command in observations.CIVIL_COMMANDS else "uas"
    assert code == 0
    assert output == {
        "catalog": {
            "catalogFamily": expected_family,
            "catalogId": "selected-catalog",
            "catalogPath": str(observations.CATALOG_PATHS[expected_family]),
        },
        "result": {"family": expected_family, "handled": command},
    }
    assert loaded_path == tmp_path / observations.CATALOG_PATHS[expected_family]
    if command in observations.AMBIGUOUS_COMMANDS:
        assert "Deprecation warning" in stderr
        assert "--catalog-family uas" in stderr
    else:
        assert stderr == ""


def test_explicit_catalog_family_selects_catalog_without_warning(
    monkeypatch, capsys, tmp_path
):
    code, output, stderr, loaded_path = _run_stubbed(
        monkeypatch, capsys, tmp_path, "list", "--catalog-family", "civil"
    )
    assert code == 0 and stderr == ""
    assert output["catalog"]["catalogFamily"] == "civil"
    assert loaded_path == tmp_path / observations.CATALOG_PATHS["civil"]


def test_explicit_catalog_is_project_root_relative_and_identified(
    monkeypatch, capsys, tmp_path
):
    code, output, stderr, loaded_path = _run_stubbed(
        monkeypatch, capsys, tmp_path, "manifest", "--catalog", "catalogs/custom.json"
    )
    assert code == 0 and stderr == ""
    assert loaded_path == tmp_path / "catalogs/custom.json"
    assert output["catalog"] == {
        "catalogFamily": "custom",
        "catalogId": "selected-catalog",
        "catalogPath": "catalogs/custom.json",
    }


def test_catalog_and_catalog_family_are_mutually_exclusive():
    with pytest.raises(SystemExit) as error:
        observations.parser().parse_args(
            ["list", "--catalog", "custom.json", "--catalog-family", "uas"]
        )
    assert error.value.code == 2


def test_warning_is_stderr_only_and_stdout_remains_json(monkeypatch, capsys, tmp_path):
    code, output, stderr, _ = _run_stubbed(monkeypatch, capsys, tmp_path, "list")
    assert code == 0
    assert output["catalog"]["catalogId"] == "selected-catalog"
    assert "Deprecation warning" in stderr
