# AircraftTrajectoryPredictor Tutorial

[English](TUTORIAL.md) | [简体中文](TUTORIAL.zh-CN.md)

This tutorial defines a reproducible local research workflow. The project is not a certified navigation, dispatch, air-traffic-control, or flight-control system. Data licensing must be established before results are interpreted.

## 1. Install the project

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev,web]"
aircraft-trajectory --help
aircraft-trajectory-web --help
```

Weather, Parquet, and terrain support use the `.[weather]`, `.[parquet]`, and `.[terrain]` extras, respectively.

## 2. Configure civil BADA data

BADA is not included in source or distribution artifacts. After obtaining the required license, place compatible `SYNONYM.NEW` and OPF files, plus APF files required by corrected mode, in a local directory.

```bash
export AIRCRAFT_TRAJECTORY_BADA_DIR="$HOME/private/bada"
aircraft-trajectory --version
```

The two BADA environment variables have separate scopes:

- `AIRCRAFT_TRAJECTORY_BADA_DIR`: runtime directory for the CLI, Web application, and normal simulations; equivalent to the `--bada-dir` CLI option.
- `ATP_BADA_DIR`: used only by the locally licensed A320 baseline commands in `scripts/manage_scientific_baselines.py`; it is not a general runtime setting.

BADA files must not be committed or packaged. See [BADA model assumptions](MODEL_ASSUMPTIONS.md).

## 3. Run a Scenario v2 input

New experiments use Scenario v2, which requires an explicit `data` selection. The machine contract is [scenario-v2.schema.json](../FlightDynamics/Home/Scenarios/schema/scenario-v2.schema.json). Scenario v1 is frozen and remains accepted as a `legacy-defaults-v1` compatibility input. `examples/scenarios/toulouse-orly.json` is a v1 compatibility example, not a template for new scenarios.

After preparing a v2 file:

```bash
python -m json.tool /path/to/scenario-v2.json >/dev/null
aircraft-trajectory --scenario /path/to/scenario-v2.json --output-dir ./results
```

Complete dataset keys, merge policies, and overlay rules under `data.domains` are defined by the schema, the `Home.Data` catalog, and registries. Version identifiers should be read from those machine-readable sources.

## 4. Run the CLI directly

```bash
aircraft-trajectory \
  'ADEP/LFBO/32R-LMG-RTN-TSU-ADES/LFPO/02' \
  --aircraft A320 --flight-level 310 --cruise-mach 0.78 \
  --mass-kg 62000 --physics-mode legacy \
  --export json --export csv --export geojson \
  --output-dir ./results
```

`--export` may be repeated. The authoritative format list is available from `aircraft-trajectory --help`. `--run-id` and `--database` provide stable run identifiers and SQLite recording. Outputs, databases, scenarios, and artifacts may contain sensitive inputs.

The default `legacy` mode is the established full-segment path. `--physics-mode corrected` selects the independent corrected path. Corrected clean Mach cruise has synthetic golden, formula, event, closure, and convergence evidence; corrected full-phase execution remains experimental and must not be assigned the same evidence status.

Legacy and hybrid atmospheres must remain fixed standard ISA (`ΔISA = 0`, sea-level pressure `101325 Pa`, profile `standard_isa` or `bada_isa_deviation`). Descent, stall-envelope, and pressure-datum failures are fail-closed; see [BADA model assumptions](MODEL_ASSUMPTIONS.md) for energy-share selection, coordinated-turn stall load factors, ground-distance atomic retries, diagnostic fields, and common error messages.

## 5. Run the local Web workflow

The backend accepts only `127.0.0.1` or `localhost`. At startup it generates a session token and passes it to the current tab in the URL fragment.

```bash
aircraft-trajectory-web --host 127.0.0.1 --port 8000
```

For frontend development, use a separate terminal:

```bash
cd web
npm ci
npm run dev
```

The browser workflow covers vehicle and platform selection, data preflight, simulation submission, status polling, result inspection, and artifact download. OpenAPI documentation is served at `http://127.0.0.1:8000/api/v1/docs`.

- `/api/v1`: product workflow for catalogs, routes, simulations, history, batches, artifacts, and `POST /api/v1/comparisons`.
- `/api/v2`: research workbench for data selection, capability cards, platforms, manifests, V&V, SixDOF full state, and canonical downloads.

API requests require the current process token except for `GET/HEAD /api/v1/health` and `/api/v1/config`. This token is not public-network authentication.

## 6. Advanced workflows

### Export formats

JSON, CSV, GeoJSON, KML, and XLSX are core exports. Parquet requires the optional dependency:

```bash
python -m pip install -e ".[parquet]"
aircraft-trajectory --help
```

### Weather inputs

`Home.Environment.weather` reads and normalizes NetCDF and GRIB data. GRIB also requires the system ecCodes library.

```bash
python -m pip install -e ".[weather]"
python -c "from Home.Environment.weather import NetCDFWeatherSource; print(NetCDFWeatherSource.__name__)"
```

Weather files and caches should remain outside the repository with source, units, and hashes recorded.

### Calibration and uncertainty

`Home.Experiments.calibration` provides lightweight simulator-independent training/validation fitting. `Home.Experiments.uncertainty` provides sampling and sensitivity tools. The stricter UAS calibration contract is documented in [UAS calibration](UAS_CALIBRATION.md).

### Crazyflie trusted replay

Crazyflie 2.1 is an experimental algorithm release. A static SHA-256 records integrity only; a release report must replay the actual base, overlay, and evaluator configuration.

```bash
python scripts/generate_crazyflie_vv_report.py \
  --base ./FlightDynamics/Home/UAS/Platforms/data/crazyflie_2_1_public_v1 \
  --overlay ./results/calibration-overlay.json \
  --numerical-artifact ./results/crazyflie-numerical.json \
  --output ./results/crazyflie-vv-report.json
```

`--replay ./results/replay.json` is also supported. Consult the script's `--help` output for current parameters. Without a direct, independent release holdout, observational, reality-accuracy, and overall evidence remain `insufficient`.

## 7. Verify documentation and distribution boundaries

```bash
python scripts/check_tutorial.py
python -m build
python scripts/check_distribution.py dist/*.whl dist/*.tar.gz
```

BADA data, weather caches, SQLite databases, local scenarios, user data lakes, and URLs containing tokens must not be included in distributions or public repositories.
