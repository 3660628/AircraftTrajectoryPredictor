import json
from pathlib import Path

import pytest
from Home.Experiments.performance_reference import (
    _find_bada_file,
    build_comparison,
    parse_bada,
    parse_bluesky,
    parse_openap,
)

from scripts.validate_performance_references import main


def _fixtures(tmp_path: Path) -> tuple[Path, Path]:
    resources = tmp_path / "performance"
    openap = resources / "OpenAP" / "fixwing"
    (openap / "wrap").mkdir(parents=True)
    (openap / "aircraft.json").write_text(json.dumps({"A320": {
        "wa": 122.6, "mtow": 78000, "mlw": 66000, "oew": 42600,
        "engines": ["TEST", "IGNORED"]
    }}), encoding="utf-8")
    (openap / "engines.csv").write_text(
        "uid,name,type,maker,bpr,pr,thr,ff_to,ff_co,ff_app,ff_idl,fuel_lto\n"
        "1,TEST-A,TF,X,1,1,1,1,1,1,1,1\n"
        "2,TEST-B,TF,X,1,1,1,1,1,1,1,1\n", encoding="utf-8")
    (openap / "dragpolar.csv").write_text(
        "mdl,cd0_clean,k_clean,e_clean,cd0_to,k_to,e_to,cd0_ld,k_ld,e_ld,delta_cd_gear\n"
        "A320,0.018,0.039,0.799,0.019,0.036,0.851,0.023,0.034,0.903,0.017\n",
        encoding="utf-8",
    )
    (openap / "wrap" / "a320.txt").write_text(
        "variable flight phase name opt min max model parameters\n"
        "to_v_lof takeoff Liftoff 85.3 74.5 96 norm x\n"
        "cl_v_cas_const climb CAS 151 140 161 norm x\n"
        "cl_v_mach_const climb Mach 0.78 0.73 0.8 beta x\n"
        "cr_v_cas_mean cruise CAS 133 124 143 norm x\n"
        "cr_v_mach_mean cruise Mach 0.78 0.75 0.8 beta x\n"
        "de_v_cas_const descent CAS 144 135 163 norm x\n"
        "de_v_mach_const descent Mach 0.77 0.73 0.81 norm x\n"
        "fa_va_avg approach Airspeed 72 67 77 norm x\n"
        "ld_v_app landing Touchdown 69.4 62.7 76 norm x\n"
        "cr_h_max cruise Altitude 11.06 10.2 11.92 norm x\n", encoding="utf-8")
    bs = resources / "BS"
    (bs / "aircraft").mkdir(parents=True)
    (bs / "procedures").mkdir()
    (bs / "aircraft" / "A320.xml").write_text("""<aircraft_file><!-- currently BADA value -->
      <engine><eng id="1">TEST</eng><eng id="1">TEST</eng></engine>
      <aerodynamics><Cfe>0.00283</Cfe></aerodynamics>
      <weights><MTOW unit="kg">64000</MTOW><MLW unit="kg">64500</MLW><OEW unit="kg">42000</OEW><MZFW unit="kg">61000</MZFW></weights>
      <dimensions><wing_area unit="sqm">122.4</wing_area></dimensions>
      <speeds><to_spd unit="kts">145</to_spd><ld_spd unit="m/s">70.83</ld_spd></speeds>
      <limits><max_alt unit="ft">39800</max_alt><max_spd unit="kts">350</max_spd><max_MA>0.82</max_MA></limits>
    </aircraft_file>""", encoding="utf-8")
    (bs / "procedures" / "A320_proc.xml").write_text("""<procedure_file><speeds>
      <cl_Ma unit="none">0.78</cl_Ma><cr_Ma unit="none">0.79</cr_Ma>
      <ds_Ma unit="none">0.78</ds_Ma><ds_cas unit="kts">290</ds_cas>
      <ap_cas unit="kts">137</ap_cas>
    </speeds></procedure_file>""", encoding="utf-8")
    bada = tmp_path / "bada"
    bada.mkdir()
    lines = [
        "CD TEST 2 engines Jet M /", "CD 64.0 39.0 77.0 20.0 /",
        "CD 350.0 0.82 39000.0 /", "CD 1 122.6 /",
        "CD 1 CR Clean 139.0 0.0259 0.0258 /", "CD 2 IC 1 113.0 0.0284 0.0376 /",
        "CD 3 TO 1+F 104.0 0.0445 0.0328 /", "CD 4 AP 2 107.0 0.0456 0.0358 /",
        "CD 5 LD FULL 101.0 0.0838 0.0367 /",
    ]
    (bada / "A320.OPF").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return resources, bada


def test_synthetic_sources_and_comparison_preserve_provenance(tmp_path):
    resources, bada_dir = _fixtures(tmp_path)
    openap = parse_openap(resources, "a320")
    bluesky = parse_bluesky(resources, "A320")
    bada = parse_bada(bada_dir, "A320")
    report = build_comparison(openap, bluesky, bada, "A320")
    assert all(source["classification"] == "independent-reference / not-ground-truth"
               for source in report["sources"].values())
    k_clean = next(item for item in openap if item.field == "drag_polar.k_clean")
    assert "CD = CD0 + k*CL^2" in k_clean.definition
    assert next(item for item in openap if item.field == "drag_polar.e_clean").note.startswith(
        "display only")
    assert next(item for item in openap if item.field == "engine_selection").note == "TEST-B"
    assert any(item.status == "warning" and item.field == "warning.engine_selection"
               for item in openap)
    wrap = next(item for item in openap if item.field == "climb_mach")
    assert (wrap.minimum, wrap.maximum, wrap.unit, wrap.envelope_kind) == (
        0.73, 0.8, "Mach", "empirical-statistical")
    wing = [item for item in report["comparisons"] if item["field"] == "wing_area" and item["left_source"] == "openap" and item["right_source"] == "bada"][0]
    assert wing["absolute_difference"] == pytest.approx(0.0)
    assert any(item.field == "climb_mach" and item.status == "missing" for item in bada)
    assert any(item.field == "warning.duplicate_engine_id" for item in bluesky)
    assert any(item.field == "warning.comment_conflict" for item in bluesky)
    assert next(item for item in bluesky if item.field == "skin_friction_coefficient").note == \
        "not CD0; no CD0 derived"
    assert next(item for item in bluesky if item.field == "climb_mach").consumed is False
    assert all(item.status == "not_comparable" for item in bada
               if item.field in {"drag_polar.k_ic", "drag_polar.k_ap"})
    assert any(item["field"] == "drag_polar.k_clean" and item["status"] == "compared"
               for item in report["comparisons"])


def test_bada_file_lookup_is_exact_and_non_recursive(tmp_path):
    bada = tmp_path / "bada"
    bada.mkdir()
    (bada / "nested").mkdir()
    (bada / "nested" / "A320.OPF").touch()
    (bada / "A320X.OPF").touch()

    with pytest.raises(FileNotFoundError, match="not found"):
        _find_bada_file(bada, "A320")
    with pytest.raises(FileNotFoundError, match="not found"):
        _find_bada_file(bada, "A32")


def test_bada_file_lookup_validates_explicit_file(tmp_path):
    matching = tmp_path / "A320__.OPF"
    matching.touch()
    assert _find_bada_file(matching, "a320") == matching

    wrong_aircraft = tmp_path / "A319.OPF"
    wrong_aircraft.touch()
    with pytest.raises(ValueError, match="must be a .OPF for A320"):
        _find_bada_file(wrong_aircraft, "A320")

    wrong_type = tmp_path / "A320.txt"
    wrong_type.touch()
    with pytest.raises(ValueError, match="must be a .OPF for A320"):
        _find_bada_file(wrong_type, "A320")


def test_bada_file_lookup_rejects_ambiguous_direct_matches(tmp_path):
    (tmp_path / "A320.OPF").touch()
    (tmp_path / "A320__.OPF").touch()

    with pytest.raises(ValueError, match="ambiguous BADA OPF for A320"):
        _find_bada_file(tmp_path, "A320")


def test_padded_a320_opf_is_resolved_and_parsed(tmp_path):
    _, source_bada = _fixtures(tmp_path)
    bada = tmp_path / "padded-bada"
    bada.mkdir()
    padded = bada / "A320__.OPF"
    padded.write_bytes((source_bada / "A320.OPF").read_bytes())

    assert _find_bada_file(bada, "A320") == padded
    observations = parse_bada(bada, "A320")
    assert next(item for item in observations if item.field == "wing_area").value == pytest.approx(
        122.6
    )


def test_xml_rejects_wrong_units_and_entities(tmp_path):
    resources, _ = _fixtures(tmp_path)
    aircraft = resources / "BS" / "aircraft" / "A320.xml"
    aircraft.write_text(aircraft.read_text().replace('unit="sqm"', 'unit="acre"'), encoding="utf-8")
    with pytest.raises(ValueError, match="unit"):
        parse_bluesky(resources, "A320")
    aircraft.write_text("<!DOCTYPE x [<!ENTITY y '1'>]><aircraft_file/>", encoding="utf-8")
    with pytest.raises(ValueError, match="forbidden"):
        parse_bluesky(resources, "A320")


def test_cli_writes_strict_json(tmp_path):
    resources, bada = _fixtures(tmp_path)
    output = tmp_path / "report.json"
    assert main(["--resources-dir", str(resources), "--bada-dir", str(bada), "--aircraft", "A320", "--output", str(output)]) == 0
    text = output.read_text(encoding="utf-8")
    assert "NaN" not in text and json.loads(text)["aircraft"] == "A320"


def test_report_catalog_marks_duplicate_docx_blobs_without_parsing(tmp_path):
    resources, bada = _fixtures(tmp_path)
    blob = b"opaque-docx-evidence"
    (resources / "AC Performance Validation Results.docx").write_bytes(blob)
    (resources / "BADA Validation Results.docx").write_bytes(blob)
    output = tmp_path / "report.json"
    assert main(["--resources-dir", str(resources), "--bada-dir", str(bada),
                 "--aircraft", "A320", "--output", str(output)]) == 0
    evidence = json.loads(output.read_text())["evidence_catalog"]
    assert len(evidence) == 2
    assert all(item["warning"] == "duplicate evidence blob" and not item["consumed"]
               for item in evidence)


@pytest.mark.local_bada
@pytest.mark.licensed_data
def test_optional_local_reference_integration():
    root = Path("FlightDynamics/Home/Bada381DataFiles/BlueSkyReference/repository/bluesky/resources/performance")
    assert parse_openap(root, "A320")
    assert parse_bluesky(root, "A320")
