"""Independent performance-reference parsing and cross-model comparison.

The external OpenAP and BlueSky datasets are independent references, not ground truth.
This module reads them without changing or participating in the BADA trajectory integrator.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from Home.BadaAircraftPerformance.BadaAircraftPerformanceFile import AircraftPerformance

REFERENCE_QUALIFIER = "independent-reference / not-ground-truth"
BADA_QUALIFIER = REFERENCE_QUALIFIER
_MAX_XML_BYTES = 2_000_000


@dataclass(frozen=True)
class Observation:
    field: str
    value: float | None
    unit: str
    definition: str
    source: str
    status: str = "present"
    note: str | None = None
    minimum: float | None = None
    maximum: float | None = None
    envelope_kind: str | None = None
    consumed: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _finite(value: Any, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}: missing or non-numeric value") from exc
    if not math.isfinite(number):
        raise ValueError(f"{label}: value must be finite")
    return number


def _obs(field: str, value: Any, unit: str, definition: str, source: str,
         note: str | None = None, *, minimum: Any = None, maximum: Any = None,
         envelope_kind: str | None = None, consumed: bool | None = None) -> Observation:
    label = f"{source}.{field}"
    return Observation(field, _finite(value, label), unit, definition, source, note=note,
                       minimum=None if minimum is None else _finite(minimum, f"{label}.minimum"),
                       maximum=None if maximum is None else _finite(maximum, f"{label}.maximum"),
                       envelope_kind=envelope_kind, consumed=consumed)


def _missing(field: str, unit: str, definition: str, source: str,
             note: str) -> Observation:
    return Observation(field, None, unit, definition, source, "missing", note)


def _resolve_openap(resources: Path) -> Path:
    candidates = (resources / "OpenAP" / "fixwing", resources / "fixwing", resources)
    for candidate in candidates:
        if (candidate / "aircraft.json").is_file():
            return candidate
    raise FileNotFoundError("OpenAP aircraft.json not found below resources directory")


def _select_openap_engine(root: Path, candidates: list[str]) -> tuple[str | None, list[str]]:
    """Reproduce legacy startswith/last-match/first-candidate engine selection."""
    path = root / "engines.csv"
    if not path.is_file() or not candidates:
        return None, ["engine selection unavailable: engines.csv or aircraft candidates missing"]
    with path.open(newline="", encoding="utf-8") as stream:
        engine_names = [str(row.get("name", "")) for row in csv.DictReader(stream)]
    matches = [name for name in engine_names if name.startswith(candidates[0])]
    warnings = []
    if len(candidates) > 1:
        warnings.append("only the first aircraft engine candidate is used")
    if len(matches) > 1:
        warnings.append(f"multiple startswith matches; last row selected: {matches!r}")
    if not matches:
        warnings.append(f"no startswith match for first candidate {candidates[0]!r}")
        return None, warnings
    return matches[-1], warnings


def parse_openap(resources_dir: str | Path, aircraft: str) -> list[Observation]:
    """Parse OpenAP aircraft, drag-polar and WRAP files with standard-library readers."""
    code = aircraft.upper()
    root = _resolve_openap(Path(resources_dir))
    with (root / "aircraft.json").open(encoding="utf-8") as stream:
        database = json.load(stream)
    record = database.get(code)
    if not isinstance(record, dict):
        raise ValueError(f"OpenAP aircraft {code!r} is missing")

    result = [
        _obs("wing_area", record.get("wa"), "m^2", "planform wing area", "openap"),
        _obs("maximum_takeoff_mass", record.get("mtow"), "kg", "MTOW", "openap"),
        _obs("maximum_landing_mass", record.get("mlw"), "kg", "MLW", "openap"),
        _obs("operating_empty_mass", record.get("oew"), "kg", "OEW", "openap"),
    ]

    polar_path = root / "dragpolar.csv"
    with polar_path.open(newline="", encoding="utf-8") as stream:
        rows = {row["mdl"].upper(): row for row in csv.DictReader(stream)}
    polar = rows.get(code)
    if polar is None:
        result.append(_missing("drag_polar", "dimensionless", "OpenAP drag polar", "openap",
                               "aircraft row absent from dragpolar.csv"))
    else:
        for key, value in polar.items():
            if key == "mdl":
                continue
            if key.startswith("k_"):
                definition = "quadratic induced-drag coefficient in CD = CD0 + k*CL^2"
                note = "same CD = CD0 + k*CL^2 form as CD2; compare only mapped phases"
            elif key.startswith("e_"):
                definition = f"OpenAP {key}: displayed efficiency factor"
                note = "display only; not the k/CD2 coefficient"
            else:
                definition = f"OpenAP {key}"
                note = "display only"
            result.append(_obs(f"drag_polar.{key}", value, "dimensionless",
                               definition, "openap", note))

    engine_candidates = [str(name) for name in record.get("engines", [])]
    selected_engine, selection_warnings = _select_openap_engine(root, engine_candidates)
    result.append(Observation("engine_selection", None, "identifier",
                              "OpenAP startswith scan; last matching row wins", "openap",
                              "metadata", selected_engine))
    for warning in selection_warnings:
        result.append(Observation("warning.engine_selection", None, "text",
                                  "OpenAP engine selection ambiguity", "openap", "warning",
                                  warning))

    wrap_path = root / "wrap" / f"{code.lower()}.txt"
    if not wrap_path.is_file():
        result.append(_missing("wrap", "mixed", "OpenAP WRAP profile", "openap",
                               "aircraft WRAP file absent"))
        return result
    rows: dict[str, dict[str, str]] = {}
    with wrap_path.open(encoding="utf-8") as stream:
        next(stream, None)
        for line_number, line in enumerate(stream, start=2):
            columns = line.split()
            if not columns:
                continue
            if len(columns) < 8:
                raise ValueError(f"OpenAP WRAP line {line_number}: too few columns")
            variable, phase = columns[:2]
            opt, minimum, maximum, model, parameters = columns[-5:]
            rows[variable] = {
                "variable": variable,
                "flight_phase": phase,
                "name": " ".join(columns[2:-5]),
                "opt": opt,
                "min": minimum,
                "max": maximum,
                "model": model,
                "parameters": parameters,
            }
    specifications = {
        "to_v_lof": ("takeoff_speed", "m/s", "liftoff speed"),
        "cl_v_cas_const": ("climb_cas", "m/s", "constant climb CAS"),
        "cl_v_mach_const": ("climb_mach", "Mach", "constant climb Mach"),
        "cr_v_cas_mean": ("cruise_cas", "m/s", "mean cruise CAS"),
        "cr_v_mach_mean": ("cruise_mach", "Mach", "mean cruise Mach"),
        "de_v_cas_const": ("descent_cas", "m/s", "constant descent CAS"),
        "de_v_mach_const": ("descent_mach", "Mach", "constant descent Mach"),
        "fa_va_avg": ("approach_speed", "m/s", "mean final-approach airspeed"),
        "ld_v_app": ("landing_speed", "m/s", "touchdown speed"),
        "cr_h_max": ("maximum_observed_cruise_altitude", "km",
                     "WRAP maximum cruise altitude"),
    }
    for variable, (field, unit, definition) in specifications.items():
        row = rows.get(variable)
        if row is None:
            result.append(_missing(field, unit, definition, "openap",
                                   f"WRAP variable {variable} absent"))
            continue
        result.append(_obs(field, row.get("opt"), unit, definition, "openap",
                           "empirical statistical envelope; not truth or a certified limit",
                           minimum=row.get("min"), maximum=row.get("max"),
                           envelope_kind="empirical-statistical"))
    return result


_ALLOWED_UNITS = {
    "kg": ("kg", 1.0), "m": ("m", 1.0), "ft": ("ft", 1.0),
    "sqm": ("m^2", 1.0), "sqft": ("ft^2", 1.0), "m/s": ("m/s", 1.0),
    "kts": ("kt", 1.0), "fpm": ("ft/min", 1.0), "none": ("Mach", 1.0),
}


def _safe_xml(path: Path) -> ElementTree.Element:
    data = path.read_bytes()
    if len(data) > _MAX_XML_BYTES:
        raise ValueError(f"XML file exceeds {_MAX_XML_BYTES} bytes: {path}")
    upper = data.upper()
    if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
        raise ValueError(f"DTD and entity declarations are forbidden: {path}")
    try:
        return ElementTree.fromstring(data)
    except ElementTree.ParseError as exc:
        raise ValueError(f"invalid XML: {path}") from exc


def _xml_value(root: ElementTree.Element, xpath: str, expected_units: set[str],
               label: str, *, unit_optional: bool = False) -> tuple[float, str]:
    node = root.find(xpath)
    if node is None or node.text is None or not node.text.strip():
        raise ValueError(f"{label}: required XML value is missing")
    raw_unit = node.get("unit")
    if raw_unit is None and unit_optional:
        raw_unit = "none"
    if raw_unit not in expected_units or raw_unit not in _ALLOWED_UNITS:
        raise ValueError(f"{label}: unsupported or incorrect unit {raw_unit!r}")
    output_unit, factor = _ALLOWED_UNITS[raw_unit]
    return _finite(node.text.strip(), label) * factor, output_unit


def _append_bs_engine_warnings(root: Path, engine_nodes: list[ElementTree.Element],
                               result: list[Observation]) -> None:
    for node in engine_nodes:
        name = (node.text or "").strip()
        path = root / "engines" / f"{name}.xml"
        if not name or not path.is_file():
            continue
        engine_xml = _safe_xml(path)
        kg_s = [ff for ff in engine_xml.findall("./ff/*") if ff.get("unit") == "kg/s"]
        if kg_s:
            result.append(Observation("warning.engine_fuel_flow_units", None, "text",
                                      "BlueSky engine XML declares per-engine kg/s fuel flow",
                                      "bluesky", "warning",
                                      f"{name}: preserve kg/s; legacy /60 conversion risks a 60x scale difference"))


def _resolve_bs(resources: Path) -> Path:
    candidates = (resources / "BS", resources)
    for candidate in candidates:
        if (candidate / "aircraft").is_dir() and (candidate / "procedures").is_dir():
            return candidate
    raise FileNotFoundError("BlueSky BS aircraft/procedures directories not found")


def parse_bluesky(resources_dir: str | Path, aircraft: str) -> list[Observation]:
    """Parse local BlueSky BS XML, rejecting DTDs, entities and invalid units/values."""
    code = aircraft.upper()
    root = _resolve_bs(Path(resources_dir))
    aircraft_path = root / "aircraft" / f"{code}.xml"
    procedure_path = root / "procedures" / f"{code}_proc.xml"
    aircraft_xml = _safe_xml(aircraft_path)
    procedure_xml = _safe_xml(procedure_path)
    result: list[Observation] = []
    raw_aircraft = aircraft_path.read_text(encoding="utf-8")
    engine_nodes = aircraft_xml.findall("./engine/eng")
    engine_ids = [node.get("id") for node in engine_nodes]
    if len(engine_ids) != len(set(engine_ids)):
        result.append(Observation("warning.duplicate_engine_id", None, "text",
                                  "duplicate BlueSky aircraft engine id", "bluesky", "warning",
                                  f"engine ids: {engine_ids!r}"))
    if re.search(r"<!--[^>]*(?:currently BADA value|to be precise)[^>]*-->", raw_aircraft,
                 re.IGNORECASE):
        result.append(Observation("warning.comment_conflict", None, "text",
                                  "source comment indicates alternate/conflicting value",
                                  "bluesky", "warning", "review aircraft XML comments"))
    cfe = aircraft_xml.find("./aerodynamics/Cfe")
    if cfe is not None and cfe.text:
        result.append(_obs("skin_friction_coefficient", cfe.text, "dimensionless",
                           "BlueSky equivalent skin-friction coefficient Cfe", "bluesky",
                           "not CD0; no CD0 derived", consumed=False))
    specs = [
        (aircraft_xml, "./dimensions/wing_area", {"sqm"}, "wing_area", "planform wing area"),
        (aircraft_xml, "./weights/MTOW", {"kg"}, "maximum_takeoff_mass", "MTOW"),
        (aircraft_xml, "./weights/MLW", {"kg"}, "maximum_landing_mass", "MLW"),
        (aircraft_xml, "./weights/OEW", {"kg"}, "operating_empty_mass", "OEW"),
        (aircraft_xml, "./weights/MZFW", {"kg"}, "maximum_zero_fuel_mass", "MZFW"),
        (aircraft_xml, "./limits/max_alt", {"ft"}, "maximum_operating_altitude",
         "maximum operating altitude"),
        (aircraft_xml, "./limits/max_spd", {"kts"}, "vmo", "maximum operating CAS"),
        (aircraft_xml, "./limits/max_MA", {"none"}, "mmo", "maximum operating Mach"),
        (aircraft_xml, "./speeds/to_spd", {"kts", "m/s"}, "takeoff_speed", "takeoff speed"),
        (aircraft_xml, "./speeds/ld_spd", {"kts", "m/s"}, "landing_speed", "landing speed"),
        (procedure_xml, "./speeds/cl_Ma", {"none"}, "climb_mach", "constant climb Mach"),
        (procedure_xml, "./speeds/cr_Ma", {"none"}, "cruise_mach", "cruise Mach"),
        (procedure_xml, "./speeds/ds_Ma", {"none"}, "descent_mach", "constant descent Mach"),
        (procedure_xml, "./speeds/ds_cas", {"kts"}, "descent_cas", "constant descent CAS"),
        (procedure_xml, "./speeds/ap_cas", {"kts"}, "approach_speed", "approach CAS"),
    ]
    for tree, xpath, units, field, definition in specs:
        value, unit = _xml_value(tree, xpath, units, f"bluesky.{field}",
                                 unit_optional="none" in units)
        is_procedure = tree is procedure_xml
        result.append(_obs(field, value, unit, definition, "bluesky",
                           "declared-but-not-consumed" if is_procedure else None,
                           consumed=False if is_procedure else None))
    oew = next((item for item in result if item.field == "operating_empty_mass"), None)
    if oew is not None and oew.value == 0:
        result.append(Observation("warning.zero_oew", None, "text",
                                  "BlueSky OEW is zero and likely unavailable", "bluesky",
                                  "warning", "retain as declared; do not treat as physical zero"))
    _append_bs_engine_warnings(root, engine_nodes, result)
    return result


def _find_bada_file(bada_dir: Path, aircraft: str) -> Path:
    code = aircraft.upper()

    def matches_aircraft(path: Path) -> bool:
        return path.suffix.upper() == ".OPF" and path.stem.upper().rstrip("_") == code

    if bada_dir.is_file():
        if not matches_aircraft(bada_dir):
            raise ValueError(f"BADA file must be a .OPF for {code}: {bada_dir}")
        return bada_dir

    matches = sorted(path for path in bada_dir.glob("*.OPF")
                     if path.is_file() and matches_aircraft(path))
    if not matches:
        raise FileNotFoundError(f"BADA OPF for {code} not found in {bada_dir}")
    if len(matches) > 1:
        raise ValueError(f"ambiguous BADA OPF for {code}: {matches}")
    return matches[0]


def parse_bada(bada_dir: str | Path, aircraft: str) -> list[Observation]:
    """Extract only public static AircraftPerformance/FlightEnvelope values."""
    performance = AircraftPerformance(str(_find_bada_file(Path(bada_dir), aircraft)))
    stalls = performance.getVstallKcasKnots()
    result = [
        _obs("wing_area", performance.getWingAreaSurfaceSquareMeters(), "m^2",
             "planform wing area", "bada"),
        _obs("reference_mass", performance.getReferenceMassTons() * 1000.0, "kg",
             "BADA reference mass", "bada"),
        _obs("minimum_mass", performance.getMinimumMassTons() * 1000.0, "kg",
             "BADA minimum mass", "bada"),
        _obs("maximum_takeoff_mass", performance.getMaximumMassTons() * 1000.0, "kg",
             "MTOW", "bada"),
        _obs("maximum_operating_altitude", performance.getMaxOpAltitudeFeet(), "ft",
             "maximum operating altitude", "bada"),
        _obs("vmo", performance.getVmoCasKnots(), "kt", "maximum operating CAS", "bada"),
        _obs("mmo", performance.getMaxOpMachNumber(), "Mach", "maximum operating Mach", "bada"),
    ]
    phase_names = {"CR": "cruise", "IC": "initial_climb", "TO": "takeoff",
                   "AP": "approach", "LD": "landing"}
    for phase, value in stalls.items():
        name = phase_names.get(phase, phase.lower())
        result.append(_obs(f"stall_speed.{name}", value, "kt",
                           f"BADA {phase} configuration stall CAS", "bada"))
    drag = performance.getDragCoeff()
    mapped_phases = {"CR": "clean", "TO": "takeoff", "LD": "landing"}
    for phase, value in drag["CD2"].items():
        mapped = mapped_phases.get(phase)
        status = "present" if mapped else "not_comparable"
        definition = ("quadratic induced-drag coefficient in CD = CD0 + k*CL^2"
                      if mapped else f"BADA {phase} CD2")
        result.append(Observation(f"drag_polar.k_{mapped or phase.lower()}", value,
                                  "dimensionless", definition, "bada", status,
                                  (f"BADA {phase} mapped to OpenAP {mapped}"
                                   if mapped else
                                   "IC/AP configuration is not force-mapped to OpenAP")))
    for field, definition in (
        ("climb_mach", "constant climb Mach"), ("climb_cas", "constant climb CAS"),
        ("cruise_mach", "cruise Mach"), ("cruise_cas", "mean cruise CAS"),
        ("descent_mach", "constant descent Mach"),
        ("descent_cas", "constant descent CAS"),
        ("takeoff_speed", "takeoff speed"), ("approach_speed", "approach CAS"),
    ):
        result.append(_missing(field, "unknown", definition, "bada",
                               "not exposed as a matching static AircraftPerformance field"))
    return result


_CONVERSIONS = {
    ("m/s", "kt"): 1.9438444924406,
    ("kt", "m/s"): 1.0 / 1.9438444924406,
    ("km", "ft"): 3280.8398950131,
    ("ft", "km"): 1.0 / 3280.8398950131,
}


def _convert(value: float, source_unit: str, target_unit: str) -> float | None:
    if source_unit == target_unit:
        return value
    factor = _CONVERSIONS.get((source_unit, target_unit))
    return None if factor is None else value * factor


def build_comparison(openap: list[Observation], bluesky: list[Observation],
                     bada: list[Observation], aircraft: str) -> dict[str, Any]:
    """Build explicit comparable pairs while retaining missing and conflicting definitions."""
    observations = openap + bluesky + bada
    comparisons = []
    for index, left in enumerate(observations):
        if left.status != "present" or left.value is None:
            continue
        for right in observations[index + 1:]:
            if right.source == left.source or right.status != "present" or right.value is None:
                continue
            if right.field != left.field:
                continue
            item: dict[str, Any] = {
                "field": left.field,
                "left_source": left.source,
                "right_source": right.source,
                "left_definition": left.definition,
                "right_definition": right.definition,
            }
            if left.definition != right.definition:
                item.update(status="not_comparable", reason="definitions differ")
            else:
                converted = _convert(right.value, right.unit, left.unit)
                if converted is None:
                    item.update(status="not_comparable", reason="units are not safely convertible")
                else:
                    difference = left.value - converted
                    item.update(status="compared", unit=left.unit,
                                left_value=left.value, right_value=converted,
                                absolute_difference=abs(difference),
                                relative_difference=(abs(difference) / abs(converted)
                                                     if converted != 0 else None),
                                conflict=not math.isclose(left.value, converted,
                                                          rel_tol=1e-9, abs_tol=1e-12))
            comparisons.append(item)
    return {
        "schema_version": 1,
        "aircraft": aircraft.upper(),
        "disclaimer": "All sources are model/reference data, not ground truth.",
        "sources": {
            "openap": {"classification": REFERENCE_QUALIFIER},
            "bluesky": {"classification": REFERENCE_QUALIFIER},
            "bada": {"classification": BADA_QUALIFIER, "role": "model-under-comparison"},
        },
        "observations": [entry.to_dict() for entry in observations],
        "comparisons": comparisons,
    }


def _validation_evidence(resources_dir: str | Path) -> list[dict[str, Any]]:
    root = Path(resources_dir)
    paths = sorted(root.glob("*Validation Results.docx"))
    records = []
    hashes: dict[str, list[str]] = {}
    for path in paths:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        hashes.setdefault(digest, []).append(path.name)
        records.append({"name": path.name, "sha256": digest,
                        "format": "docx-opaque-blob", "consumed": False})
    for record in records:
        duplicates = hashes[record["sha256"]]
        if len(duplicates) > 1:
            record["warning"] = "duplicate evidence blob"
            record["duplicates"] = duplicates
    return records


def generate_report(resources_dir: str | Path, bada_dir: str | Path,
                    aircraft: str) -> dict[str, Any]:
    report = build_comparison(parse_openap(resources_dir, aircraft),
                              parse_bluesky(resources_dir, aircraft),
                              parse_bada(bada_dir, aircraft), aircraft)
    report["evidence_catalog"] = _validation_evidence(resources_dir)
    return report
