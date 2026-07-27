"""Isolated adapter for a caller-supplied pyBADA reference checkout.

pyBADA is an external oracle, not ground truth or a runtime dependency. Its upstream
code is EUPL-1.2 licensed with additional terms in ``AMENDMENT_TO_EUPL_license.md``.
This adapter runs a trusted local checkout in a subprocess for dependency separation;
the process boundary is not a security sandbox, and this module never imports pyBADA.
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Protocol

REFERENCE_CLASSIFICATION = "external-oracle / not-ground-truth"
LICENSE_PROVENANCE = {
    "upstream": "EUROCONTROL pyBADA",
    "license": "EUPL-1.2",
    "amendment": "AMENDMENT_TO_EUPL_license.md (additional upstream terms)",
    "relationship": ("trusted local checkout invoked unchanged in a subprocess for dependency "
                     "separation, not as a security sandbox; no upstream source or data copied"),
}
EXECUTION_TRUST = "trusted-local-code"
ISOLATION = "environment-hygiene-only"


class SandboxAdapter(Protocol):
    """Optional real containment boundary supplied by the caller."""

    def run(self, *, argv: list[str], input_text: str, env: dict[str, str], cwd: str,
            timeout: float) -> subprocess.CompletedProcess[str]: ...


CAVEATS = [
    "pyBADA is an external model oracle, not ground truth.",
    "The oracle BADA/data version may differ from the model integrated by this project.",
    "PTF/PTD files are inventoried only by existence and fingerprint; contents are not copied.",
]

_WORKER = r'''
import contextlib, hashlib, json, math, subprocess, sys
from pathlib import Path

def clean(value):
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value): raise ValueError("oracle returned non-finite number")
        return value
    if isinstance(value, dict): return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)): return [clean(v) for v in value]
    if hasattr(value, "item"): return clean(value.item())
    raise TypeError("oracle returned unsupported value: " + type(value).__name__)

def number(value, label, nullable=False):
    value=clean(value)
    if value is None and nullable: return None
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(label + " must be a numeric value" + (" or null" if nullable else ""))
    value=float(value)
    if not math.isfinite(value): raise ValueError(label + " must be finite")
    return value

def records(raw, altitudes, fields, phase):
    raw=clean(raw)
    width=len(raw) if isinstance(raw, list) else "non-list"
    if not isinstance(raw, list) or len(raw) != len(fields):
        raise ValueError(f"{phase} row width {width}; expected {len(fields)} fields")
    for field, series in zip(fields, raw):
        length=len(series) if isinstance(series, list) else "non-list"
        if not isinstance(series, list) or len(series) != len(altitudes):
            raise ValueError(f"{phase} field {field} returned {length} values; expected {len(altitudes)}")
    out=[]
    for index, (altitude, row) in enumerate(zip(altitudes, zip(*raw))):
        record={"altitude_ft": number(altitude, f"{phase} altitude {index}")}
        for field, value in zip(fields, row):
            parsed=number(value, f"{phase} row {index} field {field}", nullable=True)
            if phase == "descent" and field == "vertical_rate_fpm" and parsed is not None and parsed > 0:
                parsed=-parsed
            record[field]=parsed
        out.append(record)
    return out

def commit(repo):
    try:
        return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True,
                              capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:
        return None

def fingerprints(repo):
    out=[]
    for path in sorted(repo.rglob("*")):
        if path.is_file() and path.suffix.upper() in {".PTF", ".PTD"}:
            data=path.read_bytes()
            out.append({"path": path.relative_to(repo).as_posix(), "exists": True,
                        "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                        "contents_consumed": False})
    return out

def aircraft_class(family):
    if family == "BADA3":
        from pyBADA.bada3 import Bada3Aircraft
        return Bada3Aircraft
    if family == "BADA4":
        from pyBADA.bada4 import Bada4Aircraft
        return Bada4Aircraft
    if family == "BADAH":
        from pyBADA.badaH import BadaHAircraft
        return BadaHAircraft
    raise ValueError("unsupported family: " + family)

def main():
    q=json.load(sys.stdin); repo=Path(q["reference_repo"]).resolve()
    sys.path.insert(0, str(repo / "src"))
    family=q["family"]; version=q["version"]; name=q["aircraft"]
    catalog={
      "BADA3": {"versions": {"bada_316": {"coverage": "complete", "aircraft": "upstream dataset"}}},
      "BADA4": {"versions": {"DUMMY": {"coverage": "dummy-only", "aircraft": ["DUMMY"]}}},
      "BADAH": {"versions": {"DUMMY": {"coverage": "dummy-only", "aircraft": ["DUMMY"]}}},
    }
    if family in {"BADA4", "BADAH"} and (version.upper() != "DUMMY" or name.upper() != "DUMMY"):
        raise ValueError(f"{family} reference coverage is DUMMY only; explicitly request --version DUMMY --aircraft DUMMY")
    cls=aircraft_class(family)
    ac=cls(badaVersion=version, acName=name)
    static={key: clean(getattr(ac, attr, None)) for key, attr in {
      "family":"BADAFamilyName", "data_version":"BADAVersion", "icao":"ICAO", "wake_turbulence":"WTC",
      "vmo_kt":"VMO", "mmo":"MMO", "mtow_kg":"MTOW", "reference_mass_kg":"MREF",
      "maximum_altitude_ft":"hmo", "wing_area_m2":"S", "engine_type":"engineType"}.items()}
    mass=getattr(ac, "mass", {})
    masses=[number(min(1.2*mass["minimum"], mass["reference"]), "low mass"),
            number(mass["reference"], "reference mass"),
            number(mass["maximum"], "maximum mass")]
    if any(value <= 0 for value in masses) or not masses[0] <= masses[1] <= masses[2]:
        raise ValueError("mass points must be positive and monotonically non-decreasing")
    phases={}
    if family == "BADA3":
        ptf=getattr(ac, "PTF", None)
        if ptf is None:
            from pyBADA.bada3 import PTF
            ptf=PTF(ac)
        fields={"cruise":["tas_kt","fuel_flow_low_kg_min","fuel_flow_nominal_kg_min","fuel_flow_high_kg_min"],
                "climb":["tas_kt","vertical_rate_low_fpm","vertical_rate_nominal_fpm","vertical_rate_high_fpm","fuel_flow_nominal_kg_min"],
                "descent":["tas_kt","vertical_rate_fpm","fuel_flow_nominal_kg_min"]}
        units={"altitude_ft":"ft", "tas_kt":"kt", "fuel_flow_low_kg_min":"kg/min",
               "fuel_flow_nominal_kg_min":"kg/min", "fuel_flow_high_kg_min":"kg/min",
               "vertical_rate_low_fpm":"ft/min", "vertical_rate_nominal_fpm":"ft/min",
               "vertical_rate_high_fpm":"ft/min", "vertical_rate_fpm":"ft/min"}
        for phase in ("cruise", "climb", "descent"):
            raw=getattr(ptf, "PTF_"+phase)(masses, q["altitudes_ft"], q["delta_temp_k"])
            phases[phase]={"units":{key:units[key] for key in ["altitude_ft", *fields[phase]]},
                           "nullable_fields":fields[phase],
                           "records":records(raw, q["altitudes_ft"], fields[phase], phase)}
            if phase == "descent":
                phases[phase]["vertical_rate_convention"]={
                    "output":"signed; negative denotes descent",
                    "source":"pyBADA PTF_descent ROD may be positive; positive source values are negated"}
    return {"catalog":catalog, "request":{"family":family,"version":version,"aircraft":name,
            "altitudes_ft":q["altitudes_ft"],"delta_temp_k":q["delta_temp_k"]},
            "source":{"reference_family":family,"reference_version":version,
                      "reported_data_version":static["data_version"],
                      "repository_git_commit":commit(repo)},
            "static":static,"mass_points_kg":masses,"ptf":phases,
            "file_evidence":fingerprints(repo)}

try:
    with contextlib.redirect_stdout(sys.stderr):
        result=main()
    print(json.dumps({"ok":True,"result":result}, allow_nan=False, separators=(",",":")))
except Exception as exc:
    print(json.dumps({"ok":False,"error":{"type":type(exc).__name__,"message":str(exc)}},
                     allow_nan=False, separators=(",",":")))
    raise SystemExit(2)
'''

class PyBADAReferenceError(RuntimeError):
    """The isolated pyBADA oracle rejected or could not answer a request."""


def _finite_list(values: list[float | int], label: str) -> list[float]:
    if not values:
        raise ValueError(f"{label} must not be empty")
    result = [float(value) for value in values]
    if not all(math.isfinite(value) for value in result):
        raise ValueError(f"{label} values must be finite")
    return result


def query_pybada_reference(reference_repo: str | Path, *, family: str, version: str,
                            aircraft: str, altitudes_ft: list[float | int],
                            delta_temp_k: float = 0.0, timeout: float = 120.0,
                            expected_commit: str | None = None,
                            expected_code_tree: str | None = None,
                            sandbox: SandboxAdapter | None = None) -> dict[str, Any]:
    """Run a trusted local pyBADA checkout in a dependency-isolated subprocess.

    The subprocess boundary is not a security sandbox.
    """
    repo = Path(reference_repo).expanduser().resolve()
    if not (repo / "src").is_dir():
        raise FileNotFoundError(f"pyBADA reference repository has no src directory: {repo}")
    family = family.upper()
    if family not in {"BADA3", "BADA4", "BADAH"}:
        raise ValueError("family must be BADA3, BADA4, or BADAH")
    delta = float(delta_temp_k)
    if not math.isfinite(delta):
        raise ValueError("delta_temp_k must be finite")
    altitudes = _finite_list(altitudes_ft, "altitudes_ft")
    if any(current <= previous for previous, current in zip(altitudes, altitudes[1:])):
        raise ValueError("altitudes_ft must be strictly increasing")
    commit = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], check=True, capture_output=True,
        text=True, timeout=5,
    ).stdout.strip()
    code_tree = _tree_digest(repo / "src")
    if expected_commit is None and expected_code_tree is None:
        raise ValueError("pyBADA trusted checkout requires explicit expected commit or code tree")
    if expected_commit is not None and commit != expected_commit:
        raise ValueError("pyBADA checkout commit is not explicitly trusted")
    if expected_code_tree is not None and code_tree != expected_code_tree:
        raise ValueError("pyBADA checkout code tree is not explicitly trusted")
    request = {"reference_repo": str(repo), "family": family, "version": version,
               "aircraft": aircraft, "altitudes_ft": altitudes, "delta_temp_k": delta}
    inherited_names = ("PATH", "HOME", "TMPDIR", "SYSTEMROOT", "WINDIR", "LANG", "LC_ALL")
    env = {name: os.environ[name] for name in inherited_names if name in os.environ}
    env.update(PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
    try:
        with tempfile.TemporaryDirectory(prefix="pybada-reference-") as workdir:
            argv = [sys.executable, "-I", "-c", _WORKER]
            if sandbox is None:
                completed = subprocess.run(argv, input=json.dumps(request), text=True,
                                           capture_output=True, env=env, cwd=workdir,
                                           timeout=timeout, check=False)
            else:
                completed = sandbox.run(argv=argv, input_text=json.dumps(request), env=env,
                                        cwd=workdir, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise PyBADAReferenceError(f"oracle timed out after {timeout} seconds") from exc
    try:
        envelope = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        detail = completed.stderr.strip() or completed.stdout.strip() or "no output"
        raise PyBADAReferenceError(f"oracle did not return strict JSON: {detail}") from exc
    if completed.returncode or not envelope.get("ok"):
        error = envelope.get("error", {})
        raise PyBADAReferenceError(f"{error.get('type', 'oracle error')}: {error.get('message', '')}")
    result = envelope["result"]
    result.update(schema_version=2, classification=REFERENCE_CLASSIFICATION,
                  execution_trust=EXECUTION_TRUST, isolation=(
                      "sandbox-adapter" if sandbox is not None else ISOLATION
                  ),
                  cross_version_not_ground_truth=True,
                  license_provenance=LICENSE_PROVENANCE, caveats=CAVEATS)
    json.dumps(result, allow_nan=False)
    return result


def _tree_digest(root: Path) -> str:
    digest = __import__("hashlib").sha256()
    for path in sorted(root.rglob("*")):
        if path.is_file():
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(__import__("hashlib").sha256(path.read_bytes()).digest())
    return digest.hexdigest()


__all__ = ["CAVEATS", "EXECUTION_TRUST", "ISOLATION", "LICENSE_PROVENANCE",
           "PyBADAReferenceError", "REFERENCE_CLASSIFICATION", "SandboxAdapter",
           "query_pybada_reference"]
