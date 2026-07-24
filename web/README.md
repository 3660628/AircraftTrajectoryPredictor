# ATP Web

Vite + React + TypeScript 前端。默认请求稳定 `/api/v1` 接口；API 不可用时展示只读演示结果，地图自动使用离线无底图样式。

```bash
npm install
npm run dev
npm test
npm run build
npm run test:e2e
```

复制 `.env.example` 后可配置 API 与 MapLibre style。`VITE_MAP_STYLE_URL` 可指向普通 style JSON；style 中可使用 `pmtiles://...` 数据源。API 门面位于 `src/api/`，后续可替换为 OpenAPI 生成代码而不改 UI 组件。


## 地图与包体

MapLibre、PMTiles 与 ECharts 均通过动态 import 加载，并拆分为独立 Vite chunks。无网络或未配置 style 时，界面保留离线经纬网和轨迹；生产部署可把 `VITE_MAP_STYLE_URL` 指向本地 style JSON，并在 style sources 中使用 `pmtiles://` 地址。
