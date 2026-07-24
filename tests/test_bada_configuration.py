from pathlib import Path

import pytest
from Home.BadaAircraftPerformance.BadaAircraftDatabaseFile import (
    BADA_DIRECTORY_ENV,
    BadaAircraftDatabase,
)
from Home.cli import build_parser
from Home.exceptions import AircraftDataError


def _bada_fixture(tmp_path: Path) -> Path:
    root = tmp_path / "bada"
    root.mkdir()
    (root / "SYNONYM.NEW").write_text(
        "CD - TST Test Aircraft TST__ ignored ignored\n", encoding="utf-8"
    )
    (root / "TST__.OPF").write_text("fixture", encoding="utf-8")
    return root


def test_bada_directory_is_required(monkeypatch):
    monkeypatch.delenv(BADA_DIRECTORY_ENV, raising=False)
    with pytest.raises(AircraftDataError, match="BADA data directory is required"):
        BadaAircraftDatabase()


def test_bada_directory_can_be_explicit_and_is_cwd_independent(tmp_path, monkeypatch):
    root = _bada_fixture(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    database = BadaAircraftDatabase(bada_dir=root)
    assert database.read()
    assert database.aircraftPerformanceFileExists("TST")
    assert Path(database.getAircraftPerformanceFile("TST")) == root / "TST__.OPF"


def test_bada_directory_can_come_from_environment(tmp_path, monkeypatch):
    root = _bada_fixture(tmp_path)
    monkeypatch.setenv(BADA_DIRECTORY_ENV, str(root))
    assert BadaAircraftDatabase().getSynonymFilePath() == str(root / "SYNONYM.NEW")


def test_cli_exposes_bada_directory():
    args = build_parser().parse_args(["--bada-dir", "/tmp/external-bada"])
    assert args.bada_dir == Path("/tmp/external-bada")


def test_bada_synonym_rejects_path_like_opf_prefix(tmp_path):
    root = tmp_path / "bad-bada"
    root.mkdir()
    (root / "SYNONYM.NEW").write_text(
        "CD - TST Test Aircraft ../ESCAPE ignored ignored\n", encoding="utf-8"
    )
    database = BadaAircraftDatabase(bada_dir=root)
    with pytest.raises(AircraftDataError, match="invalid OPF prefix"):
        database.read()
