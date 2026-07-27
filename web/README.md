# ATP Web Development

[English](#english) | [简体中文](#简体中文)

<a id="english"></a>
## English

ATP's React/Vite frontend and FastAPI backend form a local research application. Run these commands from the repository root.

### Install

Node must satisfy Vite's requirement: `^20.19.0 || >=22.12.0`. `web/package-lock.json` locks dependencies; the installed Vite package's `engines.node` field is authoritative.

```bash
python -m pip install -e ".[web]"
npm --prefix web ci
```

### Run the application

```bash
npm --prefix web run build
aircraft-trajectory-web --host 127.0.0.1 --port 8000
```

The launcher opens `http://127.0.0.1:8000/`, passing a new process-local token in the URL fragment. FastAPI serves the built frontend from `FlightDynamics/Home/static/`.

For isolated UI work or mocked tests:

```bash
npm --prefix web run dev
```

Vite has no API proxy, and the backend has no cross-origin development policy. Use the integrated build for real API calls; two separately served origins are not a supported full-stack setup.

### Configure the frontend

```bash
cp web/.env.example web/.env.local
```

Vite reads `web/.env.local`:

- `VITE_API_BASE_URL`: API v1 base; default `/api/v1`.
- `VITE_API_V2_BASE_URL`: API v2 base; default `/api/v2`. The client supports it although the template omits it.
- `VITE_MAP_STYLE_URL`: optional MapLibre style JSON; sources may use `pmtiles://`. Without it, the offline coordinate grid and trajectory display remain available.

Never put a session token in environment files, source, logs, or build artifacts.

### Session and API boundaries

Each backend process creates a token. The launcher sends it as `#session_token=...`; the frontend removes the fragment, stores the token in the tab's `sessionStorage`, and sends it as `X-ATP-Session-Token`. Only `GET` and `HEAD` requests to `/api/v1/health` and `/api/v1/config` are exempt.

Token-protected API documentation:

- Swagger UI: `http://127.0.0.1:8000/api/v1/docs`
- OpenAPI JSON: `http://127.0.0.1:8000/api/v1/openapi.json`

API v1 covers configuration, catalogs, routes, simulations, history, batches, artifacts, and comparisons. API v2 covers data selection, model and platform cards, run manifests, V&V reports, SixDOF state, and canonical downloads.

### Test and build

```bash
npm --prefix web test
npm --prefix web run lint
npm --prefix web run build
npm --prefix web run test:e2e
python -m pytest tests/api
```

The Vite build clears and rebuilds `FlightDynamics/Home/static/`, not `web/dist/`. Do not maintain generated bundles by hand. MapLibre, PMTiles, and ECharts stay dynamically split.

### Limits

Demo data is for UI development. It cannot establish API success, model correctness, or real-world accuracy, and must not conceal a failed API request. The application is designed for one local researcher; it has no public-network authentication, TLS termination, tenant isolation, or safety-critical deployment assurance.

<a id="简体中文"></a>
## 简体中文

ATP Web 由 React/Vite 前端和 FastAPI 后端组成，用于本地研究。以下命令均在仓库根目录执行。

### 安装

Node 需满足 Vite 的版本要求：`^20.19.0 || >=22.12.0`。依赖由 `web/package-lock.json` 锁定，精确的 Node 约束以已安装 Vite 包的 `engines.node` 为准。

```bash
python -m pip install -e ".[web]"
npm --prefix web ci
```

### 运行完整应用

```bash
npm --prefix web run build
aircraft-trajectory-web --host 127.0.0.1 --port 8000
```

启动器打开 `http://127.0.0.1:8000/`，并在 URL fragment 中传递当前进程新生成的 token。FastAPI 从 `FlightDynamics/Home/static/` 提供前端文件。

单独开发界面或运行模拟测试时，可启动 Vite：

```bash
npm --prefix web run dev
```

Vite 未配置 API 代理，后端也没有跨源开发策略。调用真实 API 应使用完整应用；分别启动两个 origin 不是受支持的全栈方式。

### 前端配置

```bash
cp web/.env.example web/.env.local
```

Vite 从 `web/.env.local` 读取：

- `VITE_API_BASE_URL`：API v1 地址，默认为 `/api/v1`。
- `VITE_API_V2_BASE_URL`：API v2 地址，默认为 `/api/v2`；客户端已支持，模板未设置。
- `VITE_MAP_STYLE_URL`：可选的 MapLibre 样式 JSON，数据源可使用 `pmtiles://`。未设置时仍可使用离线经纬网和轨迹显示。

会话 token 不得写入环境文件、源码、日志或构建产物。

### 会话与 API 边界

每个后端进程生成一个 token。启动器以 `#session_token=...` 传递；前端删除 fragment，将 token 保存在当前标签页的 `sessionStorage`，并通过 `X-ATP-Session-Token` 发送。只有对 `/api/v1/health` 和 `/api/v1/config` 的 `GET`、`HEAD` 请求无需 token。

以下文档端点也受 token 保护：

- Swagger UI：`http://127.0.0.1:8000/api/v1/docs`
- OpenAPI JSON：`http://127.0.0.1:8000/api/v1/openapi.json`

API v1 提供配置、目录、航路、仿真、历史、批处理、产物和对比；API v2 提供数据选择、模型卡与平台卡、运行清单、V&V 报告、SixDOF 状态和规范下载。

### 测试与构建

```bash
npm --prefix web test
npm --prefix web run lint
npm --prefix web run build
npm --prefix web run test:e2e
python -m pytest tests/api
```

Vite 会清空并重建 `FlightDynamics/Home/static/`，不会写入 `web/dist/`。不要手工维护生成的 bundle。MapLibre、PMTiles 和 ECharts 保持动态分块。

### 使用限制

Demo 数据只用于界面开发，不能证明 API 调用成功、模型正确或现实精度，也不能掩盖真实请求失败。本应用面向本地单用户研究，不提供公网认证、TLS 终止、租户隔离或安全关键部署保证。
