# ATP Web 开发

> 用途：说明 React 前端的安装、后端联调、API 分工、测试与静态构建。适用对象：Web 开发者和本地集成人员。

前端使用 Vite、React 和 TypeScript。当前 Vite 工具链要求 Node `^20.19.0 || >=22.12.0`；依赖锁定以 `package-lock.json` 为准。具体约束以已锁定 Vite 包的 `engines.node` 为权威。

## 安装与开发

```bash
cd web
npm ci
npm run dev
```

另开终端启动回环后端：

```bash
python -m pip install -e ".[web]"
aircraft-trajectory-web --host 127.0.0.1 --port 8000
```

复制 `.env.example` 后可配置：

- `VITE_API_BASE_URL`：默认 `/api/v1`
- `VITE_API_V2_BASE_URL`：默认 `/api/v2`
- `VITE_MAP_STYLE_URL`：可选 MapLibre style JSON；其 source 可使用 `pmtiles://...`

启动器通过 URL fragment 传递进程内 token，前端移除 fragment 并保存到当前标签页 `sessionStorage`。不要把 token 写入 `.env`、日志或构建产物。

## API 职责

- `/api/v1`：产品工作流，包括 config、catalog、route、simulation、history、batch、artifact 和 comparisons。
- `/api/v2`：研究工作台，包括 data selection、model/platform cards、run manifest、V&V、SixDOF full-state 与 canonical downloads。

OpenAPI 文档位于 `/api/v1/docs`。除 v1 health/config 的只读请求外，API 需要 `X-ATP-Session-Token`。

## 测试与构建

```bash
npm test
npm run lint
npm run build
npm run test:e2e
```

`npm run build` 按 `vite.config.ts` 直接生成 Python 包内的 `FlightDynamics/Home/static/`，并清空后重建该目录。`web/dist/` 不是当前构建目标；不要手工维护任何生成副本。提交前应同时验证后端 API 与前端测试。

MapLibre、PMTiles 与 ECharts 通过动态 import 分块。未配置地图 style 时仍显示离线经纬网和轨迹。

## Demo 边界

Demo 数据只用于界面展示和开发，不建立 API 成功、模型正确或现实准确证据。真实 API 请求失败时，产品流程不得用 demo job 掩盖错误。Web 仅支持本机单用户研究工作流，不提供公网认证、TLS、多租户隔离或安全关键部署保证。
