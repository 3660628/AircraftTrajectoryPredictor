# ATP Web 开发

[English](README.md) | [简体中文](README.zh-CN.md)

前端使用 Vite、React 和 TypeScript。锁定的 Vite 工具链要求 Node `^20.19.0 || >=22.12.0`；`package-lock.json` 定义依赖解析，已安装 Vite 包的 `engines.node` 字段是精确运行时约束的权威依据。

## 安装与运行

```bash
cd web
npm ci
npm run dev
```

在另一终端启动回环后端：

```bash
python -m pip install -e ".[web]"
aircraft-trajectory-web --host 127.0.0.1 --port 8000
```

本地复制 `.env.example` 后可设置以下变量：

- `VITE_API_BASE_URL`：默认为 `/api/v1`。
- `VITE_API_V2_BASE_URL`：默认为 `/api/v2`。
- `VITE_MAP_STYLE_URL`：可选 MapLibre style JSON；其 source 可使用 `pmtiles://...` URL。

启动器通过 URL fragment 传递进程内 token。前端移除 fragment，并将 token 保存在当前标签页的 `sessionStorage`。token 不得写入 `.env`、日志或构建工件。

## API 边界

- `/api/v1`：面向产品流程，负责配置、catalog、route、simulation、history、batch、artifact 和 comparison。
- `/api/v2`：面向研究工作台，负责数据选择、模型与平台 card、运行 manifest、V&V、SixDOF full state 和 canonical download。

OpenAPI 文档位于 `/api/v1/docs`。除 v1 health 和 configuration 的只读请求外，API 调用需要 `X-ATP-Session-Token`。

## 测试与构建

```bash
npm test
npm run lint
npm run build
npm run test:e2e
```

`npm run build` 按 `vite.config.ts` 清空并重建 `FlightDynamics/Home/static/`，不以 `web/dist/` 为目标。不得手工维护生成副本。发布前应同时通过后端 API 和前端检查。

MapLibre、PMTiles 和 ECharts 通过动态 import 分块。未配置地图 style 时，界面仍保留离线经纬网和轨迹显示。

## 部署与证据限制

Demo 数据仅用于界面开发，不构成 API 成功、模型正确或现实精度证据；真实 API 请求失败时不得以 demo job 替代。Web 应用仅适用于本地单用户研究流程，不提供公网认证、TLS、多租户隔离或安全关键部署保证。
