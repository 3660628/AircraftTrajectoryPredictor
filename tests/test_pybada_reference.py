import json
import os
import subprocess
from pathlib import Path

import pytest
from Home.Experiments.pybada_reference import PyBADAReferenceError, query_pybada_reference

from scripts.validate_pybada_reference import main


def _fake_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "pybada"
    package = repo / "src" / "pyBADA"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    common = r"""
import os

class FakePTF:
    def __init__(self, ac): self.ac = ac
    def _series(self, phase, altitudes):
        count = len(altitudes)
        if phase == "cruise": data = [[250.0 + i for i in range(count)], [10.0] * count, [11.0] * count, [12.0] * count]
        elif phase == "climb": data = [[240.0 + i for i in range(count)], [1200.0] * count, [1100.0] * count, [1000.0] * count, [14.0] * count]
        else: data = [[230.0 + i for i in range(count)], [900.0] * count, [8.0] * count]
        if self.ac.ICAO == "WIDTH" and phase == "climb": data.pop()
        if self.ac.ICAO == "NAN" and phase == "cruise": data[0][0] = float("nan")
        if self.ac.ICAO == "NULL" and phase == "cruise": data[1][0] = None
        if self.ac.ICAO == "LENGTH" and phase == "descent": data[0].pop()
        return data
    def PTF_cruise(self, masses, altitudes, delta): return self._series("cruise", altitudes)
    def PTF_climb(self, masses, altitudes, delta): return self._series("climb", altitudes)
    def PTF_descent(self, masses, altitudes, delta): return self._series("descent", altitudes)

class FakeAircraft:
    def __init__(self, badaVersion, acName):
        self.BADAFamilyName = "BADA3"; self.BADAVersion = badaVersion; self.ICAO = acName
        self.WTC = "M"; self.VMO = 350.0; self.MMO = 0.82; self.MTOW = 77000.0
        self.MREF = 64000.0; self.hmo = 39000.0; self.S = 122.6
        self.engineType = os.environ.get("PYBADA_TEST_SECRET", "JET")
        self.mass = {"minimum": 40000.0, "reference": 64000.0, "maximum": 77000.0}
        if acName == "MASS": self.mass["maximum"] = 30000.0
        self.PTF = FakePTF(self)
"""
    (package / "bada3.py").write_text(
        common + "\nBada3Aircraft = FakeAircraft\nPTF = FakePTF\n", encoding="utf-8"
    )
    dummy = "class Dummy:\n    def __init__(self, badaVersion, acName):\n        self.BADAVersion=badaVersion; self.BADAFamilyName='DUMMY'; self.mass={'minimum':1.0,'reference':2.0,'maximum':3.0}\n"
    (package / "bada4.py").write_text(dummy + "Bada4Aircraft=Dummy\n", encoding="utf-8")
    (package / "badaH.py").write_text(dummy + "BadaHAircraft=Dummy\n", encoding="utf-8")
    evidence = repo / "data" / "A320.PTF"
    evidence.parent.mkdir()
    evidence.write_text("invented fake table marker", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
         "commit", "-qm", "fake reference"], check=True
    )
    return repo


def _trusted(repo: Path) -> dict[str, str]:
    commit = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True,
                            capture_output=True, text=True).stdout.strip()
    from Home.Experiments.pybada_reference import _tree_digest
    return {"expected_commit": commit, "expected_code_tree": _tree_digest(repo / "src")}


def _query(repo: Path, aircraft: str = "A320", altitudes: list[float] | None = None):
    return query_pybada_reference(
        repo, family="BADA3", version="bada_316", aircraft=aircraft,
        altitudes_ft=altitudes or [0, 10000], delta_temp_k=5, **_trusted(repo),
    )


def test_fake_oracle_emits_versioned_named_record_contract(tmp_path):
    repo = _fake_repo(tmp_path)
    result = _query(repo)

    assert result["schema_version"] == 2
    assert result["mass_points_kg"] == [48000.0, 64000.0, 77000.0]
    climb = result["ptf"]["climb"]
    assert climb["records"][1] == {
        "altitude_ft": 10000.0, "tas_kt": 241.0, "vertical_rate_low_fpm": 1200.0,
        "vertical_rate_nominal_fpm": 1100.0, "vertical_rate_high_fpm": 1000.0,
        "fuel_flow_nominal_kg_min": 14.0,
    }
    assert climb["units"]["vertical_rate_nominal_fpm"] == "ft/min"
    assert "series" not in climb
    assert result["classification"].endswith("not-ground-truth")
    assert result["cross_version_not_ground_truth"] is True
    source = result["source"]
    assert source["reference_family"] == "BADA3"
    assert source["reference_version"] == source["reported_data_version"] == "bada_316"
    assert len(source["repository_git_commit"]) == 40
    evidence = result["file_evidence"]
    assert evidence[0]["path"] == "data/A320.PTF" and not evidence[0]["contents_consumed"]
    assert "invented fake table marker" not in json.dumps(result)


def test_descent_vertical_rate_is_signed_and_source_convention_recorded(tmp_path):
    descent = _query(_fake_repo(tmp_path))["ptf"]["descent"]

    assert descent["records"][0]["vertical_rate_fpm"] == -900.0
    assert "positive source values are negated" in descent["vertical_rate_convention"]["source"]


@pytest.mark.parametrize(
    ("aircraft", "message"),
    [("WIDTH", "row width"), ("NAN", "non-finite"), ("LENGTH", "values; expected"),
     ("MASS", "mass points")],
)
def test_malformed_oracle_output_is_rejected(tmp_path, aircraft, message):
    with pytest.raises(PyBADAReferenceError, match=message):
        _query(_fake_repo(tmp_path), aircraft=aircraft)


def test_declared_nullable_field_accepts_null(tmp_path):
    cruise = _query(_fake_repo(tmp_path), aircraft="NULL")["ptf"]["cruise"]
    assert cruise["records"][0]["fuel_flow_low_kg_min"] is None
    assert "fuel_flow_low_kg_min" in cruise["nullable_fields"]


@pytest.mark.parametrize("altitudes", [[10000, 0], [0, 0]])
def test_altitudes_must_be_strictly_increasing(tmp_path, altitudes):
    with pytest.raises(ValueError, match="strictly increasing"):
        _query(_fake_repo(tmp_path), altitudes=altitudes)


def test_oracle_does_not_inherit_secret_environment_variable(tmp_path, monkeypatch):
    repo = _fake_repo(tmp_path)
    monkeypatch.setenv("PYBADA_TEST_SECRET", "must-not-reach-worker")

    assert _query(repo)["static"]["engine_type"] == "JET"


@pytest.mark.parametrize("family", ["BADA4", "BADAH"])
def test_dummy_only_families_reject_real_aircraft(tmp_path, family):
    repo = _fake_repo(tmp_path)
    with pytest.raises(PyBADAReferenceError, match="DUMMY only"):
        query_pybada_reference(
            repo, family=family, version="4.3", aircraft="A320", altitudes_ft=[0],
            **_trusted(repo)
        )
    result = query_pybada_reference(
        repo, family=family, version="DUMMY", aircraft="DUMMY", altitudes_ft=[0],
        **_trusted(repo)
    )
    assert result["ptf"] == {}


def test_cli_uses_environment_default_and_writes_strict_json(tmp_path, monkeypatch):
    repo = _fake_repo(tmp_path)
    output = tmp_path / "out" / "report.json"
    monkeypatch.setenv("PYBADA_REFERENCE_REPO", str(repo))
    assert main([
        "--family", "BADA3", "--version", "bada_316", "--aircraft", "A320",
        "--altitudes-ft", "0,10000", "--delta-temp-k", "5",
        "--expected-commit", _trusted(repo)["expected_commit"],
        "--expected-code-tree", _trusted(repo)["expected_code_tree"], "--output", str(output),
    ]) == 0
    text = output.read_text(encoding="utf-8")
    assert "NaN" not in text
    assert json.loads(text)["ptf"]["cruise"]["records"][1]["altitude_ft"] == 10000.0


LOCAL_REPO = Path(os.environ.get(
    "PYBADA_REFERENCE_REPO", "FlightDynamics/Home/Bada381DataFiles/PyBADAReference/repository"
))


def _require_or_skip_reference(repo: Path) -> None:
    if (repo / "src" / "pyBADA").is_dir():
        try:
            import pandas  # noqa: F401 -- pyBADA imports it at runtime
        except (ImportError, ModuleNotFoundError) as exc:
            if os.environ.get("ATP_REQUIRE_PYBADA_REFERENCE"):
                pytest.fail(f"pyBADA reference dependency unavailable: {exc}")
            pytest.skip(f"optional pyBADA reference dependency unavailable: {exc}")
        return
    if os.environ.get("ATP_REQUIRE_PYBADA_REFERENCE"):
        pytest.fail("ATP_REQUIRE_PYBADA_REFERENCE is set but pyBADA reference checkout is unavailable")
    pytest.skip("optional pyBADA reference checkout is unavailable")


def test_required_reference_checkout_fails_instead_of_skipping(tmp_path, monkeypatch):
    monkeypatch.setenv("ATP_REQUIRE_PYBADA_REFERENCE", "1")
    with pytest.raises(pytest.fail.Exception, match="ATP_REQUIRE_PYBADA_REFERENCE"):
        _require_or_skip_reference(tmp_path / "missing-reference")


@pytest.mark.local_bada
@pytest.mark.licensed_data
def test_optional_local_pybada_integration():
    _require_or_skip_reference(LOCAL_REPO)
    result = query_pybada_reference(
        LOCAL_REPO, family="BADA3", version="bada_316", aircraft="A320",
        altitudes_ft=[0, 10000], delta_temp_k=0, **_trusted(LOCAL_REPO),
    )
    assert result["static"]["icao"] == "A320"
    assert result["ptf"]["cruise"]["records"]
