from __future__ import annotations

from pathlib import Path

import pytest

from Home.Environment.bluesky_reference import (
    BlueSkyNavigationReference,
    Provenance,
    merge_airport_current_first,
)


def _fixture(tmp_path: Path) -> Path:
    root = tmp_path / "resources" / "navdata"
    (root / "FIR").mkdir(parents=True)
    (root / "airports.dat").write_text(
        "# code,name,lat,lon,class,maxrunway,country,elevation\n"
        "TEST, Test Airport, 10.5, 20.5, Medium, 7000, ZZ, 123\n"
        "BAD, Broken, nan, 20, Small, 10, ZZ, 0\n",
        encoding="ascii",
    )
    (root / "awy.dat").write_text(
        "# X-Plane 640\n"
        "AAA 10 20 BBB 11 21 2 45 450 A1-B2\n"
        "AAA 91 20 BBB 11 21 2 450 45 BAD\n",
        encoding="ascii",
    )
    (root / "FIR" / "TEST.txt").write_text(
        "N050.46.00.000 E006.05.00.000\n"
        "S001.30.00.000 W002.15.30.000\n"
        "not a point\n",
        encoding="ascii",
    )
    (root / "fix.dat").write_bytes(b"")
    (root / "nav.dat").write_text("tiny", encoding="ascii")
    (root / "waypoints-old.dat").write_text("legacy", encoding="ascii")
    (root / "coastlines.dat").write_text("D 0 0", encoding="ascii")
    (root / "geo_declination_data.csv").write_text("0,0,0", encoding="ascii")
    (root / "apt.zip").write_bytes(b"PK fixture")
    return root


def test_queries_stream_synthetic_airports_and_airways(tmp_path):
    reference = BlueSkyNavigationReference(_fixture(tmp_path))

    airport = reference.airport_by_icao("test")
    assert airport is not None
    assert airport.icao == "TEST"
    assert airport.elevation_ft == pytest.approx(123)
    assert airport.provenance.relative_path == "airports.dat"

    assert [item.airway_id for item in reference.segments_by_airway("a1")] == ["A1"]
    assert len(reference.segments_by_airway("b2")) == 1


def test_fir_format_and_quality_counts_are_explicit(tmp_path):
    reference = BlueSkyNavigationReference(_fixture(tmp_path))
    points = tuple(reference.iter_fir_points())
    report = reference.quality_report()

    assert [(p.latitude_deg, p.longitude_deg) for p in points] == pytest.approx(
        [(50 + 46 / 60, 6 + 5 / 60), (-1.5, -(2 + 15 / 60 + 30 / 3600))]
    )
    assert report.count("airports.dat") == 1
    assert report.count("airports.dat", "comments") == 1
    assert report.count("airports.dat", "bad_lines") == 1
    assert report.count("awy.dat") == 2  # one physical leg belongs to two airways
    assert report.count("awy.dat", "bad_lines") == 1
    assert report.count("FIR/TEST.txt", "bad_lines") == 1
    assert {issue.code for issue in report.issues} >= {
        "invalid-airport", "invalid-airway", "invalid-fir-point"
    }


def test_reference_only_and_rejected_sources_are_metadata_only(tmp_path):
    resources = {item.name: item for item in BlueSkyNavigationReference(_fixture(tmp_path)).quality_report().resources}

    assert resources["coastlines"].status == "reference-only"
    assert resources["geo-declination"].sha256
    assert resources["apt-zip"].status == "reference-only"
    assert resources["fix"].status == "rejected"
    assert resources["navaids"].status == "rejected"
    assert resources["waypoints-old"].status == "reference-only"


def test_merge_is_current_first_and_exposes_provenance(tmp_path):
    reference = BlueSkyNavigationReference(_fixture(tmp_path))
    current = object()

    selected = merge_airport_current_first(
        current, "TEST", reference, current_provenance=Provenance("OurAirports", "Airports.csv", 7)
    )
    assert selected is not None and selected.value is current and selected.source == "current"

    supplement = merge_airport_current_first(None, "TEST", reference)
    assert supplement is not None and supplement.source == "BlueSky"
    assert supplement.value.icao == "TEST"


def test_path_traversal_is_rejected(tmp_path):
    reference = BlueSkyNavigationReference(_fixture(tmp_path))
    with pytest.raises(ValueError, match="escapes"):
        reference._path("../outside.dat")


@pytest.mark.skipif(
    not (Path(__file__).parents[3] / "resources" / "navdata" / "airports.dat").exists(),
    reason="local BlueSky resources/navdata is not installed",
)
def test_local_bluesky_navdata_integration():
    root = Path(__file__).parents[3] / "resources" / "navdata"
    report = BlueSkyNavigationReference(root).quality_report()
    assert report.count("airports.dat") > 100
