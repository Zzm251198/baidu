# 深圳轨道物流 AGV 仿真系统

基于 React 19 + Vite 6 的城市轨道货运可视化与调度仿真平台：监控页用百度地图 JS API（真实深圳底图 + 真实走位地铁线网），仿真页查路依赖百度地铁独立库（BMapSub）。

## 功能

三个页面（顶部 Tab 切换）：

1. **实时监控** — 深圳地铁线网图，点击站点查看物流态势（吞吐量 / 待命 AGV / 积压指数，示例数据）
2. **货运数据** — 运力负载、品类分布、效能矩阵、24h 流量图表（示例数据）
3. **仿真模拟** — 选择起点/终点站点与货运量，完成「百度换乘查询 → 路线解析 → 列车/AGV 编排 → 成本利润测算 → 风险评估」全链路仿真；跑完可**一键导出 Excel**（运行摘要 / 列车编排 / AGV 编排 / 作业明细 / 风险评估 五个 sheet，需后端运行）
3.1 **多方案对比** — 一次点击跑完「路径策略 × 派车算法」的候选矩阵（同路自动去重，用帕累托前沿标出推荐），
   并可切换两种路径策略（均衡 / 少换乘 / 时间优先）与两种派车算法（就近匹配 / 大运力优先）
3.2 **推演舞台（离散事件）** — 仿真结果按时钟推进播放（订单 → 发车 → 到站 → 换挂 → 交付），可暂停/倍速/跳完成
3.3 **批量仿真** — N 单共享 250 台车队与班次柜位，含跨站调度、等班次、低电回充，输出在用车利用率/满载率/回充次数
3.4 **蒙特卡洛不确定性分析** — 同一单跑 100/200/500 次（延误 U(0,15) 分、故障率 1%），输出**准点率 / P50·P90 时效 / 利润区间 P10~P90** 与时长分布直方图（同种子可复现）
3.5 **批量多场景** — 换 N 个种子（= N 种订单到达场景）各跑一次批量仿真，输出完成率 / 利润 P10~P90 / P90 时效 / 回充均值的分布（30 场景约 0.2 秒）

![单票蒙特卡洛](docs/img/monte-carlo.png)

![批量多场景](docs/img/batch-monte-carlo.png)

**后端数据库组成**（SQLite 单文件 5 张表：线网 / 运单 / 告警 / 车队快照 / 仿真审计）：

![后端数据库组成](docs/img/db-schema.png)

**表字段级详细组成**（含约束徽章 / 取值域 / 实测范围）：

![数据库表详细组成](docs/img/db-tables.png)

**原始数据库查询截图**（sqlite3 对 cargo.db 的 `.tables` / `.schema` / 各表真实数据）：

![原始数据库查询](docs/img/db-raw.png)

**原始数据库数据图表**（品类/月份/站点货量/仿真利润分布/车队状态/热门 OD，全部来自真实 SQL 聚合）：

![原始数据库数据图表](docs/img/db-charts.png)


## 快速开始

```bash
npm install                 # 安装依赖
cp .env.example .env.local  # 配置百度地图 AK（必填，否则地图无法加载）
npm run dev                 # 开发服务器 http://localhost:3000
npm run build               # 生产构建（输出 dist/）
```

AK 申请：[百度地图开放平台控制台](https://lbsyun.baidu.com/apiconsole/key)。
建议为 AK 配置 Referer 白名单，防止被盗刷配额。

**一键起前后端（Windows，推荐）**：

```powershell
.\start-all.ps1          # 前端 mock 模式（不依赖后端，断网也能演示）
.\start-all.ps1 -Http    # 前端 http 模式（真实调用后端接口，含审计/导出）
```

脚本会先做端口预检（3000/8000 被占时给出清理命令），再各弹一个窗口起服务；关窗口即停服务。
（用 `-ExecutionPolicy Bypass`：本机默认策略会拦未签名脚本。）

前端默认跑在**本地模拟数据**上，不启动后端也能完整演示。

## 测试

```bash
npm run typecheck   # 类型检查
npm run test        # 前端单元测试（Vitest，253 例，约 3 秒）
npm run test:e2e    # 端到端测试（Playwright，22 例，约 2 分钟；用本机 Chrome，会自动拉起 dev server）
```

后端（首次需装测试依赖）：

```powershell
cd backend
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest        # 53 例
```

E2E 覆盖人眼最容易漏的基线：**1920×929 下一屏不出现纵向滚动**、
**数据页筛选链路 11810 → 768（线路）→ 156（品类）→ 13（月份）真的会变**（纯地铁 16 线口径，2026-12 参赛版）、
**导出 Excel 真的能下载到合法 xlsx**、**地图 SDK 挂掉时仿真页仍可选线路**。

CI（GitHub Actions）三个 job：类型+单测+打包 / pytest+数据口径自检 / Playwright E2E。

## 文档

- [演示脚本与答辩口径](docs/演示与答辩.md) —— 10 分钟演示路径、可量化数据、17 个答辩问答、已知局限与上线清单

CI（GitHub Actions）目前跑 typecheck / 单测 / 构建 / 后端 pytest，
E2E 需在 Linux 上额外下载 Chromium，暂留在本地跑。

## 后端（Python + SQLite）

`backend/` 下是 FastAPI + SQLite 服务，实现运单/线网/车队/告警接口，并带运单增删改查。
切到 `VITE_DATA_SOURCE=http` 后，**仿真也下沉到后端**：前端只负责查路（百度地铁库只能在浏览器跑），
列车/AGV 编排、经营指标、风险评估都由 `POST /api/simulate` 计算，结果落库可审计。

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\run.ps1                      # http://127.0.0.1:8000/docs
```

前端切到后端：

```bash
# .env.local
VITE_DATA_SOURCE=http
VITE_API_BASE=/api             # dev 由 vite.config.ts 代理到 127.0.0.1:8000
```

接口契约见 `backend/README.md` 与 `src/data/types.ts`。后端不可用时会自动回退到
本地模拟数据（控制台留 warn），不会白屏。

## 分发到别的机器（单文件版）

一条命令完成发布：

```bash
npm run release
```

它会依次做三件事，任何一步失败都会直接报错退出：

1. **构建**：`vite build` 产出 `dist/index.html`（JS/CSS 全内联）
2. **校验**：检查产物里是否含最新功能的界面标记（`仿真时钟`/`批量仿真时钟`/`车辆利用率`/`多方案对比`/`导出 Excel`）
   —— 专治"忘了重建就发出去"：曾两次出现 `dist` 落后源码若干提交
3. **打包**：复制为 `release/演示版-<日期>-<commit>.html`，并生成 `release/使用说明.txt`（含版本、SHA256、能力边界）

然后把 `release/` 里那个 html 拷到目标机器（U 盘 / 微信 / 网盘均可），双击用 Chrome 或 Edge 打开。

说明：

- 需要联网：运行时加载百度地图 SDK、Tailwind 与 Font Awesome 的 CDN 资源
- **单文件版没有后端**：导出 Excel、派车算法「大运力优先」、批量仿真、审计记录不可用
- 只想快速复查现有 `dist`：`node scripts/release.mjs --skip-build`（npm 11 不会把 `--` 后的参数透传，所以别用 `npm run release -- --skip-build`）

说明：

- file:// 模式下 5 个仿真配置 JSON 不再加载，自动使用与 `public/data` 同步的内置默认值，两套数字一致
- 若需以 http 方式运行：把整个 `dist/` 目录放到任意静态服务器根目录（此时配置 JSON 正常加载）

## 目录结构

```
App.tsx                       主入口：三页 Tab + 仿真状态管理
index.html / index.tsx        挂载点
components/
  SubwayMap.tsx               百度地铁示意图（仿真页：AK 加载、路线查询、站点弹窗）
  GeoMetroMap.tsx             监控页真实底图地图（百度 JS API + 烘焙线网数据 + 仓库层 + 实时路况）
  SimulationInsightPanel.tsx  仿真结果看板（指标卡 / T1-T5 作业链 / 换乘风险）
  ChartsPanel.tsx             货运数据页图表（纯展示，数据由上层聚合后传入）
  RightPanel.tsx              异常监控 / 站点吞吐 / AGV 电量
  StatsCards.tsx / agv.tsx / AutoScrollChart.tsx  KPI 卡片与滚动表格
src/data/
  types.ts                    领域模型与数据源契约（DataBundle / MissionDataSource）
  source.ts                   数据源工厂：按 VITE_DATA_SOURCE 选 mock 或 http
  mockSource.ts               本地模拟数据源（确定性生成，零依赖）
  httpSource.ts               后端数据源（GET /lines|waybills|fleet|alerts）
  mockWaybills.ts             演示运单数据集（由线网确定性生成，可复现）
  mockFleet.ts                车队与告警的单一数据源
  aggregations.ts             运单 → 各图表序列的聚合口径
src/hooks/
  useDataBundle.ts            统一数据入口（mock 同步 / http 异步），组件只依赖它
src/simulation/
  baiduRouteParser.js         百度路线结果解析器（含分段时长合理性纠偏）
  localRouteEngine.js         本地线网兜底引擎（百度无结果时降级）
  simulationEngine.js         仿真引擎（列车/AGV/成本/风险）
public/data/*.json            可热加载的仿真配置（AGV 池 / 运力 / 成本 / 时刻表等）
```

## 切换数据源

默认走本地模拟数据，clone 下来即可运行。接后端时只改一个环境变量：

```bash
# .env.local
VITE_DATA_SOURCE=http
VITE_API_BASE=http://localhost:8000/api
```

前端会改调以下 4 个只读接口，返回结构与 `src/data/types.ts` 中
`LineInfo[] / Waybill[] / FleetSnapshot / AlertItem[]` 一致：

```
GET {VITE_API_BASE}/lines
GET {VITE_API_BASE}/waybills
GET {VITE_API_BASE}/fleet
GET {VITE_API_BASE}/alerts
```

组件层不感知数据来源，数据页右上角会显示当前数据源。

## 说明与已知限制

- 数据页的 5 个筛选器（线路 / 车站 / 时间 / 品类 / 运单号）已真正驱动图表：
  所有数字都由同一份运单集聚合而来，改筛选条件图表会随之变化。
- 数据仍是**演示数据**（页面已标注）。换真实数据只需实现 `httpSource` 对应的 4 个接口。
- 依赖在线资源：百度地铁库、Tailwind CDN、Font Awesome CDN，需联网运行。
- 路线查询依赖百度 `BMapSub.Direction`；无网络或 AK 失效时自动回退本地路径引擎；
  会自动降级到本地线网引擎（覆盖 1/2/3/5/11/14 号线），两套都失败才提示更换站点。
- 仿真页右下的地图是**缩略视图**：百度地铁独立库的缩放接口是实例闭包、无法从外部控制，
  约 200px 高度放不下整张深圳线网。因此该面板改为「缩略地图 + 分段行程列表」，
  线路 / 上下车站 / 站数 / 时长以列表为准。
