import json
from pathlib import Path

import pytest
from Home.Experiments.pybada_reference import PyBADAReferenceError, query_pybada_reference

from scripts.validate_pybada_reference import main


def _fake_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "pybada"
    package = repo / "src" / "pyBADA"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    common = """
import os

class FakePTF:
    def __init__(self, ac): self.ac = ac
    def _data(self, phase, masses, altitudes, delta):
        return [[phase, altitude, delta, *masses] for altitude in altitudes]
    def PTF_cruise(self, masses, altitudes, delta): return self._data("cruise", masses, altitudes, delta)
    def PTF_climb(self, masses, altitudes, delta): return self._data("climb", masses, altitudes, delta)
    def PTF_descent(self, masses, altitudes, delta): return self._data("descent", masses, altitudes, delta)

class FakeAircraft:
    def __init__(self, badaVersion, acName):
        self.BADAFamilyName = "BADA3"; self.BADAVersion = badaVersion; self.ICAO = acName
        self.WTC = "M"; self.VMO = 350.0; self.MMO = 0.82; self.MTOW = 77000.0
        self.MREF = 64000.0; self.hmo = 39000.0; self.S = 122.6
        self.engineType = os.environ.get("PYBADA_TEST_SECRET", "JET")
        self.mass = {"minimum": 40000.0, "reference": 64000.0, "maximum": 77000.0}
        self.PTF = FakePTF(self)
"""
    (package / "bada3.py").write_text(common + "\nBada3Aircraft = FakeAircraft\nPTF = FakePTF\n", encoding="utf-8")
    dummy = "class Dummy:\n    def __init__(self, badaVersion, acName):\n        self.BADAVersion=badaVersion; self.BADAFamilyName='DUMMY'; self.mass={'minimum':1.0,'reference':2.0,'maximum':3.0}\n"
    (package / "bada4.py").write_text(dummy + "Bada4Aircraft=Dummy\n", encoding="utf-8")
    (package / "badaH.py").write_text(dummy + "BadaHAircraft=Dummy\n", encoding="utf-8")
    evidence = repo / "data" / "A320.PTF"
    evidence.parent.mkdir()
    evidence.write_text("opaque external table", encoding="utf-8")
    return repo


def test_fake_oracle_isolated_json_catalog_and_ptf(tmp_path):
    repo = _fake_repo(tmp_path)
    result = query_pybada_reference(repo, family="BADA3", version="bada_316",
                                    aircraft="A320", altitudes_ft=[0, 10000], delta_temp_k=5)
    assert result["catalog"]["BADA3"]["versions"]["bada_316"]["coverage"] == "complete"
    assert result["catalog"]["BADA4"]["versions"]["DUMMY"]["coverage"] == "dummy-only"
    assert result["static"]["icao"] == "A320"
    assert result["mass_points_kg"] == [48000.0, 64000.0, 77000.0]
    assert set(result["ptf"]) == {"cruise", "climb", "descent"}
    assert result["ptf"]["climb"]["series"][1][:3] == ["climb", 10000.0, 5.0]
    assert result["classification"].endswith("not-ground-truth")
    assert result["license_provenance"]["license"] == "EUPL-1.2"
    assert result["source"]["data_version"] == "bada_316"
    evidence = result["file_evidence"]
    assert evidence[0]["path"] == "data/A320.PTF" and not evidence[0]["contents_consumed"]
    assert "opaque external table" not in json.dumps(result)


def test_oracle_does_not_inherit_secret_environment_variable(tmp_path, monkeypatch):
    repo = _fake_repo(tmp_path)
    monkeypatch.setenv("PYBADA_TEST_SECRET", "must-not-reach-worker")

    result = query_pybada_reference(repo, family="BADA3", version="bada_316",
                                    aircraft="A320", altitudes_ft=[0])

    assert result["static"]["engine_type"] == "JET"


@pytest.mark.parametrize("family", ["BADA4", "BADAH"])
def test_dummy_only_families_reject_real_aircraft(tmp_path, family):
    repo = _fake_repo(tmp_path)
    with pytest.raises(PyBADAReferenceError, match="DUMMY only"):
        query_pybada_reference(repo, family=family, version="4.3", aircraft="A320",
                                altitudes_ft=[0])
    result = query_pybada_reference(repo, family=family, version="DUMMY", aircraft="DUMMY",
                                    altitudes_ft=[0])
    assert result["ptf"] == {}


def test_cli_writes_strict_json_atomically(tmp_path):
    repo = _fake_repo(tmp_path)
    output = tmp_path / "out" / "report.json"
    assert main(["--reference-repo", str(repo), "--family", "BADA3", "--version", "bada_316",
                 "--aircraft", "A320", "--altitudes-ft", "0,10000", "--delta-temp-k", "5",
                 "--output", str(output)]) == 0
    text = output.read_text(encoding="utf-8")
    assert "NaN" not in text and json.loads(text)["request"]["altitudes_ft"] == [0.0, 10000.0]


LOCAL_REPO = Path("FlightDynamics/Home/Bada381DataFiles/PyBADAReference/repository")


@pytest.mark.skipif(not (LOCAL_REPO / "src" / "pyBADA").is_dir(),
                    reason="ignored local pyBADA reference checkout is unavailable")
def test_optional_local_pybada_integration():
    result = query_pybada_reference(LOCAL_REPO, family="BADA3", version="bada_316",
                                    aircraft="A320", altitudes_ft=[0, 10000], delta_temp_k=0)
    assert result["static"]["icao"] == "A320"
    assert result["ptf"]["cruise"]["series"]
