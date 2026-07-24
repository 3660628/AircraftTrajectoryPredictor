from __future__ import annotations

import math
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

from Home.OutputFiles import DEFAULT_OUTPUT_DIRECTORY, resolve_output_path
from Home.OutputFiles.GroundTrackOutput import GroundTrackOutput
from Home.OutputFiles.KmlOutput import KmlOutput


def _xlsx_rows(path: Path) -> list[list[object]]:
    ns = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(path) as archive:
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            shared = ["".join(si.itertext()) for si in root.findall("x:si", ns)]
        sheet = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))

    rows = []
    for row in sheet.findall(".//x:sheetData/x:row", ns):
        values = []
        for cell in row.findall("x:c", ns):
            value = cell.find("x:v", ns)
            raw = "" if value is None else value.text
            if cell.get("t") == "s":
                values.append(shared[int(raw)])
            elif cell.get("t") == "inlineStr":
                values.append("".join(cell.itertext()))
            else:
                values.append(float(raw))
        rows.append(values)
    return rows


def test_default_output_directory_is_outside_installed_package():
    package_dir = Path(__file__).resolve().parents[1] / "FlightDynamics" / "Home"
    assert not DEFAULT_OUTPUT_DIRECTORY.resolve().is_relative_to(package_dir.resolve())


def test_output_paths_are_sanitized_and_do_not_overwrite(tmp_path):
    first = resolve_output_path("nested/track.kml", tmp_path)
    first.write_text("existing", encoding="utf-8")
    second = resolve_output_path("nested/track.kml", tmp_path)

    assert first == tmp_path / "track.kml"
    assert second == tmp_path / "track-1.kml"


def test_kml_has_names_coordinates_and_absolute_altitude(tmp_path):
    output = KmlOutput("synthetic.kml", output_dir=tmp_path)
    output.write("START", 1.4, 43.6, 150.0)
    output.write("END", 2.6, 44.4, 180.0)
    path = output.close()

    root = ET.parse(path).getroot()
    ns = {"k": "http://earth.google.com/kml/2.2"}
    assert [node.text for node in root.findall(".//k:Placemark/k:name", ns)] == ["START", "END"]
    assert [node.text for node in root.findall(".//k:altitudeMode", ns)] == ["absolute", "absolute"]
    coordinates = [node.text for node in root.findall(".//k:coordinates", ns)]
    assert coordinates == ["1.4,43.6,150.0", "2.6,44.4,180.0"]


def test_ground_track_xlsx_contains_expected_headers_and_values(tmp_path):
    output = GroundTrackOutput("track.xlsx", output_dir=tmp_path)
    output.writeHeaders()
    output.write(12.0, "FIX", 2.0, 44.0, 1_000.0, 1_852.0, 3_704.0, 90.0)
    path = output.close()
    rows = _xlsx_rows(path)

    assert rows[0] == GroundTrackOutput.Headers
    assert rows[1][0:5] == [12.0, "FIX", 2.0, 44.0, 1_000.0]
    assert rows[1][7] == pytest.approx(1.0)
    assert rows[1][8] == pytest.approx(2.0)
    assert all(math.isfinite(value) for value in rows[1] if isinstance(value, float))


def test_waypoint_names_are_written_as_text_not_formulas(tmp_path):
    output = GroundTrackOutput("formula-safe.xlsx", output_dir=tmp_path)
    output.writeHeaders()
    output.write(0.0, "=1+1", 2.0, 44.0, 100.0, 0.0, 0.0, 0.0)
    path = output.close()
    with zipfile.ZipFile(path) as archive:
        sheet_xml = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")
    assert "<f>1+1</f>" not in sheet_xml
    assert "=1+1" in str(_xlsx_rows(path)[1][1])
