# AircraftTrajectoryPredictor

[English](README.md) | [简体中文](README.zh-CN.md)

AircraftTrajectoryPredictor is a research, teaching, and software-validation project with two separate simulation domains:

- **Civil BADA**: point-mass trajectories based on EUROCONTROL BADA data obtained and licensed by the operator. The legacy kernel is the default; the corrected kernel is experimental outside its established clean-Mach-cruise evidence scope.
- **UAS**: point-mass and fixed-wing/multirotor six-degree-of-freedom research models, platform parameter packages, calibration workflows, and observational-evidence tooling.

This project is not a certified flight-management, dispatch, air-traffic-control, navigation, or flight-control system.

## Capability and evidence status

| Capability | Implementation status | Runtime requirement | Evidence boundary |
|---|---|---|---|
| Civil legacy BADA | Main full-segment path | Locally licensed BADA data | Project regression and optional cross-reference evidence; no general claim of real-world accuracy |
| Civil corrected clean Mach cruise | Independent OPF/APF kernel | Compatible Jet OPF/APF data | Synthetic golden, formula, event, closure, and convergence evidence |
| Civil corrected full phase | Experimental | Compatible Jet OPF/APF data | Project invariants and step-size checks; not equivalent to the clean-Mach-cruise evidence scope |
| UAS point mass | Implemented | Bundled platforms | Deterministic project regression; real-world accuracy is insufficient |
| UAS SixDOF research baselines | Implemented | Bundled synthetic fixed-wing and quadrotor platforms | Formula, numerical, and regression evidence; not real aircraft models |
| Crazyflie 2.1 | Experimental algorithm release | Explicit base parameters and calibration overlay | Numerical release depends on trusted replay; observational, reality-accuracy, and overall evidence remain insufficient |

Evidence terminology and gates are defined in [Validation and regression](docs/VALIDATION.md).

## Installation

Python 3.12 or later is required.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
aircraft-trajectory --help
```

## Civil CLI

BADA data is not distributed with this repository. After obtaining the required license and preparing a local data directory:

```bash
export AIRCRAFT_TRAJECTORY_BADA_DIR="$HOME/private/bada"
aircraft-trajectory \
  'ADEP/LFBO/32R-LMG-RTN-TSU-ADES/LFPO/02' \
  --aircraft A320 --flight-level 310 --cruise-mach 0.78 \
  --mass-kg 62000 --output-dir ./results
```

When no route is supplied, the CLI uses the Toulouse–Paris Orly example. See the [tutorial](docs/TUTORIAL.md) for Scenario v2, explicit physics-mode selection, exports, and local Web operation.

## Local Web application

```bash
python -m pip install -e ".[web]"
aircraft-trajectory-web --host 127.0.0.1
```

The launcher binds only to a loopback address and uses an in-process session token. It does not provide public-network authentication, TLS, or multi-tenant isolation. Frontend development is documented in the [Web README](web/README.md).

## Data and licensing

- EUROCONTROL licenses BADA separately. Wheels, source distributions, and Git history must not contain OPF, APF, PTD, PTF, or `SYNONYM.NEW` files.
- Sources and licenses for bundled navigation data are recorded in [Environment data licensing](FlightDynamics/Home/Environment/DATA_LICENSE.md). The data is not certified aeronautical information.
- The civil BADA external data lake and the UAS public-evidence data lake are isolated. Missing or unknown license terms do not grant permission to download, use, or redistribute data.
- Machine-readable schemas, registries, run manifests, and evidence records are authoritative for versions, parameters, provenance, and evidence status. Markdown documents describe their use.

See [External data](docs/EXTERNAL_DATA.md) and [`THIRD_PARTY_NOTICES`](THIRD_PARTY_NOTICES).

## Documentation

The documentation entry point is [docs/index.md](docs/index.md).

## Baseline checks

```bash
python scripts/check_tutorial.py
python scripts/manage_scientific_baselines.py verify
python -m pytest tests/test_scientific_baselines.py tests/test_low_altitude_environment.py
cd web && npm test && npm run lint && npm run build
```

## Safety limitation

The software and its outputs must not be used for real-time navigation, conflict detection, flight control, operational dispatch, airworthiness certification, or other safety-critical decisions. Successful execution, project regression, BADA consistency, or agreement with an external model does not establish real-world accuracy.
