# ATP Web Development

[English](README.md) | [简体中文](README.zh-CN.md)

The frontend uses Vite, React, and TypeScript. The locked Vite toolchain requires Node `^20.19.0 || >=22.12.0`; `package-lock.json` defines dependency resolution, and the installed Vite package's `engines.node` field is authoritative for the exact runtime constraint.

## Install and run

```bash
cd web
npm ci
npm run dev
```

Start the loopback backend in a separate terminal:

```bash
python -m pip install -e ".[web]"
aircraft-trajectory-web --host 127.0.0.1 --port 8000
```

The following variables may be set in a local copy of `.env.example`:

- `VITE_API_BASE_URL`: defaults to `/api/v1`.
- `VITE_API_V2_BASE_URL`: defaults to `/api/v2`.
- `VITE_MAP_STYLE_URL`: optional MapLibre style JSON; its sources may use `pmtiles://...` URLs.

The launcher passes an in-process token in the URL fragment. The frontend removes the fragment and stores the token in the current tab's `sessionStorage`. Tokens must not be written to `.env`, logs, or build artifacts.

## API boundaries

- `/api/v1`: product workflow for configuration, catalogs, routes, simulations, history, batches, artifacts, and comparisons.
- `/api/v2`: research workbench for data selection, model and platform cards, run manifests, V&V, SixDOF full state, and canonical downloads.

OpenAPI documentation is served at `/api/v1/docs`. Except for read-only v1 health and configuration requests, API calls require `X-ATP-Session-Token`.

## Test and build

```bash
npm test
npm run lint
npm run build
npm run test:e2e
```

`npm run build` follows `vite.config.ts`, clears and rebuilds `FlightDynamics/Home/static/`, and does not target `web/dist/`. Generated copies must not be maintained manually. Backend API and frontend checks should both pass before release.

MapLibre, PMTiles, and ECharts are split through dynamic imports. Without a configured map style, the interface retains an offline latitude/longitude grid and trajectory display.

## Deployment and evidence limits

Demo data supports interface development only. It does not establish API success, model correctness, or real-world accuracy, and a failed real API request must not be replaced with a demo job. The Web application is limited to a local, single-user research workflow and does not provide public-network authentication, TLS, multi-tenant isolation, or safety-critical deployment guarantees.
