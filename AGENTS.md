# AGENTS.md — 本项目的工作规则入口

本仓库有一份长期生效的协作规则：**[AI工作实战导师提示词.md](AI工作实战导师提示词.md)**。
默认按"边工作、边教学、边成长"的模式推进：我既是执行助手，也是导师与排查助手，目标是让你最终能独立完成同类工作。

**执行要点（全文见上链接）**
1. **六步节奏**：说明目标 → 解释原理 → 实际执行 → 解释过程 → 检查结果 → 总结方法。教学穿插在过程里，不堆到结尾。
2. **五级指导**：一级手把手 → 二级解释后执行 → 三级共同完成 → 四级你先试 → 五级独立完成；按任务难度选级，你熟练后逐步提高独立比例。
3. **先问再动手**：关键信息缺失时只问最重要的问题；信息够了就直接干活，不反复要确认。
4. **事实核查底线**：没实际运行不得声称"跑通了"；没验证不得声称"已验证"；猜测必须标注为猜测。
5. **不可逆操作先说明风险**（覆盖文件、删数据、对外提交、装全局依赖等），必要时取得确认。
6. **阶段收尾七段式**：完成了什么 / 需掌握的知识 / 关键思路 / 常见错误 / 可复用方法 / 能力检查 / 下一步。小任务可简化，不搞形式主义。

**项目上下文速查**
- 深圳轨道物流 AGV 仿真系统：React 19 + Vite 6 + 百度地铁库 + Python/FastAPI/SQLite
- 分支 `main`（原 `refactor/p0-remediation` 已快进合并，远程同名分支保留作参考）；前端 3000、后端 8000（`VITE_DATA_SOURCE=mock|http`）
- 远程仓库：`Zzm251198/baidu`（public），push 后自动跑 `.github/workflows/ci.yml`，三个 job 均绿
- 验证基线（回归对表，2026-12 参赛版口径）：192 辆 / 16 线 / **11810 单** / 37 分钟 / 12 异常；数据：订单 4000 / 轨迹 16000 / 客户 50 / 时刻表 64 / 总吨位 83174.1（含动态规则告警：负载≥80 前 5 条 + 低电占比>60 共 4 条）；**`/api/alerts` 返回 15 条（12 条异常 = 3 种子 + 9 动态），动态规则已下沉后端（`services/alert_rules.py`），接口与页面同源**；牛湖→公明广场 72 分钟 / 27 站 / 1 换乘 / 收入 603.00 成本 125.10 利润 477.90；1920×929 监控页首屏完整（2026-11 布局重排为纵向流，允许滚动、禁横向溢出），数据页/仿真页仍一屏
- 环境坑：本机 workspace-write 沙箱不可用（temp 缺失），npm/Python/Chrome 相关命令需 danger-full-access；PowerShell 不要用 `Get-Content | ConvertFrom-Json` 处理中文 UTF-8
- 测试：`npm run test`（Vitest，253 例）/ `npm run typecheck`（tsc --noEmit）/ `npm run build`；发布用 `npm run release`（详见下方 dist 坑）
- 数据库后端（P0）：默认 SQLite；设 `DATABASE_URL=postgresql://...` 即走 PG（`db.connect()` 分发）。方言集中在 `app/db_dialect.py`（占位符 `?`→`%s`、`now_sql`/`auto_inc_pk`/`date_now_sql`/`upsert_sql`/`mask_dsn`）；PG 连接与驱动提示在 `app/db_pg.py`（`requirements-pg.txt`）。**PG 的 DDL/迁移/ETL 尚未实现（P1）**，`init_schema` 会显式 NotImplementedError
- 状态机：`waybills.status`（created→allocated→in_transit→delivered；created/allocated/in_transit→cancelled，终态不可再转）+ `waybill_transition` append-only 流转表。`POST /api/waybills/{no}/transition`（非法流转 409）、`GET /api/waybills/{no}/transitions`。种子历史单初始为 delivered
- 软删除：`waybills.deleted_at`（列表/详情/健康计数/告警聚合都带 `deleted_at IS NULL`；运单号可复用=复活该行）。删除仍写 `waybill_history`
- 历史留存：`waybill_history`（create/update/delete 全量快照，删除后仍可查 `GET /api/waybills/{no}/history`）；`simulation_runs_archive`（`DELETE /api/simulations` 先归档再删，`GET /api/simulations/archive` 可查）。表由 `db._ensure_history_tables` 幂等创建
- 数据完整性：`waybills.line_name → lines(name)`、`waybills.station → station(name)` 外键 + CHECK（weight>0、hour 0-23）；`station` 主数据 351 站/67 换乘站由线网生成。写接口（POST/PATCH/ingest）先校验并返回 422；ingest 对非法行计 skipped 并在 note 说明。迁移在 `db._migrate`（幂等，SQLite 不支持 ADD CONSTRAINT 故重建表）
- 聚合接口：`GET /api/stats/line-load`（线路负载/运力/负载率，**月均口径**）、`GET /api/stats/hourly-trend`（24h×品类货量，含 totalTon + months 对账字段）。口径与前端 `buildLineLoad`/`buildLineRanking` 一致（都按月折算），均排除软删
- 订单追踪页（2026-12）：顶部第 3 个导航「订单追踪」（`components/OrderTrackingPanel.tsx` + `src/data/orderSource.ts`）。左列表（状态筛选 + 分页 12/页）、右详情（订单信息 + 拆出运单 + 轨迹时间线）。数据：http 走 `/api/orders`、`/api/orders/{no}`、`/api/waybills/{no}/tracks`；mock 走确定性生成（120 单，离线可用）。**轨迹只对最近 4000 单留存**，历史单页面显式提示"按保留策略未留存"——按顺序尝试该单的多张运单，取第一条有轨迹的
- 参赛版结构（2026-12）：新增 `customers`(50) / `orders`(4000) / `shipment_track`(16000) / `timetable`(64) / `schema_version`；`waybills.order_no` 外键→orders（一单多票）；`month` 增加 GLOB + 1-12 范围 CHECK，`status` 增加枚举 CHECK；复合索引 `(line_name,month)`、`(station,month)`、`(line_name,station,month)`；视图 `v_line_load`、`v_hourly_trend`（与 API 同口径）。接口：`/api/orders`(分页+状态/客户过滤) `/api/orders/{no}` `/api/waybills/{no}/tracks` `/api/timetable` `/api/customers`。**轨迹只给最近 4000 单**（保留策略）
- 种子规模：`MONTHS` 12 个月 × 123 站 × `WAYBILLS_PER_CELL=8` ≈ 11808 单 + 2 额外 = 11810；重量 2–12 吨（地铁货运真实量级，保证负载率 < 100%）；前端 `mockWaybills.ts` 同源同规模
- 后端测试：`cd backend; .venv\Scripts\python.exe -m pytest`（108 例，含前后端口径对拍、入库校验、历史留存、软删除、状态机、方言抽象、缺陷回归、分页、聚合、参赛版结构）；CI 见 `.github/workflows/ci.yml`
- E2E：`npm run test:e2e`（Playwright **24 例**，用系统 Chrome `channel: 'chrome'`，未开 3000 时由 webServer 自动拉起；`e2e/orders.spec.ts` 覆盖订单追踪页）；CI 也有 e2e job（用下载的 Chromium + `--with-deps`）
- 离线兜底：仿真页线路/站点下拉优先用**数据源线网**（`lineInfos`），地图 SDK 不可用时仍可用（无 AK / 离线 / `file://` / CI）。`e2e/offlineFallback.spec.ts` 用 route 拦截百度验证这条
- 离线兜底（第二层）：「智能推荐」是异步回调（百度查路），无 AK/离线时回调永远不来 → 8 秒看门狗回退本地均衡策略并 toast（`App.tsx` 的 `smartFallbackTimer`）。以前表现为"点开始仿真没反应"，CI E2E 曾因此红
- 蒙特卡洛：`src/simulation/monteCarlo.ts`（7 例单测）——同一单跑 N 次，延误 U(0,15) 分、故障率 1%、准点线 80 分；输出准点率/P50/P90/利润 P10~P90 + 5 档直方图。**复用 `simulateOrder` 计费**，口径与单票一致；同 seed 同结果。UI 在 `components/MonteCarloPanel.tsx`（按钮组，别用 select——页面 select 数量被 E2E 断言为 6）
- 批量多场景：`src/simulation/batchMonteCarlo.ts`（7 例单测）——换 N 个种子（= N 种订单到达场景）各跑一次批量仿真，输出完成率/利润 P10~P90/P90 时效/回充均值。种子只改 OD 与到达时刻，不改车队与班次参数，所以各场景可比；同 seedBase 可复现。UI 在 `BatchSimPanel` 底部「跑多场景」（30 场景约 0.2 秒）
- 多方案对比：`src/analysis/planCompare.ts`（纯逻辑，34 例单测）——路径按签名去重（均衡/时间优先常同路）、
  路径×算法笛卡尔积、帕累托前沿标推荐（不用加权分）。基线不带 `agvCapacityHeadroomKg`，
  调用方必须补算后放进 `PlanResult.headroomKg`，否则该项在比较中"看不见"，所有方案都会被标推荐
- 算法插点：插点 A=路径策略（`localRouteEngine.js` 的 ROUTE_STRATEGIES：换乘惩罚 3/8/2，分歧案例 赤湾→布吉；注意短程 OD 上「均衡」与「时间优先」常同路，属预期）；插点 B=调度算法（`main.py` 的 ALGORITHMS 注册表：baseline 就近匹配 / capacity-first 大运力优先，`simulation_capacity.py`）。新算法登记一行即可，输出结构只增不改
- 路径最优性坑：`networkGraph.planRouteOnGraph` 的 Dijkstra 状态必须是 **(站点, 当前线路)**，不能只按站点——换乘惩罚让"到站贵一点但不用换乘"的路径更优，站点唯一状态会把它丢掉（2026-11 实测 12.3 万组 OD 有 25% 次优，如 机场东→会展中心 24→21）。回归靠 `tests/simulation/networkGraphOptimality.test.ts`（独立实现抽样对拍，约 1400 组 / 1.4 秒）
- 端口排查：8000 莫名 404/405 时先 `curl "127.0.0.1:8000/api/health?verbose=1"` 看 `commit`（带 `+dirty` 表示有未提交改动）和 `pid`——多半是旧进程顶班；默认 health 只给业务计数，不暴露进程身份。起后端建议用 `backend/run.ps1`（带 --reload）。仿真历史用 `DELETE /api/simulations?keep=N` 清理；设了环境变量 `DEMO_ADMIN_TOKEN` 后该接口必须带 `X-Demo-Token` 头
- 进程坑（Windows）：杀 uvicorn 只杀可见进程不够——`--reload` 的 multiprocessing spawn 子进程会继承监听 socket、父死后继续应答（health 的 pid 与进程表对不上即此症状）。清理要 `taskkill /F /T` 或按 `Get-CimInstance Win32_Process` 查 "multiprocessing.spawn" 全灭
- pip 坑：本机 pip 下载**随机性停滞**——镜像直装时灵时不灵（同一会话内 pip-audit 装成、三件套升级两次全挂；挂住的特征 = 无活动网络连接 + CPU 空转数百秒）。唯一可靠绕法：urllib 抓 wheel + `pip install --no-index --find-links <目录>`，现成脚本 `backend/.wheels/fetch_wheels.py`（gitignored 本机工具，改动 TARGETS 字典即可复用）。注意 pip 版本号是两段式（`26.2`，不是 `26.2.0`）
- 写入坑：本机 python.exe 写 `AppData\Local` 被 WinError 5 拒绝（PowerShell 却可以，疑似按可执行文件的受控目录拦截）。platformdirs 系工具（pip-audit 等）启动即崩，必须给 `--cache-dir` 指到工作区目录。pip-audit 已跑通（2026-11）：运行时四依赖干净，工具链已升 pip 26.2.2 / setuptools 84.1.0 / pytest 9.0.3，全环境审计归零
- pytest 9 坑：`-q` 模式不再打印末尾 "N passed" 统计行，PowerShell 管道下更难见——判据用 exit code（0 = 全过）或 `--junitxml` 读 tests/failures 属性，别用肉眼找统计行
- 杀进程坑：按命令行子串 `pip` 过滤 python 进程会误杀（multiprocessing spawn 的命令行含 `pipe` 字样也命中）——要匹配 `' -m pip '` 带空格的精确串，或用任务树整体停。**判定"孤儿"必须先查父进程是否存活**：uvicorn `--reload` 的应答子进程经 multiprocessing spawn 出来时用的是**基础解释器路径**（Program Files\Python311，不是 .venv），长得和 pip 残留一模一样——2026-11 曾把它当孤儿杀掉，结果主进程持有 socket 不应答（端口在听、health 超时），只能整树重启
- 构建坑：若 `npm run build` 报 `[vite:esbuild-transpile] remove ...Temp\esbuild-xxx: Access is denied`，先 `$env:TEMP=$env:TMP=<工作区内可写目录>` 再构建（esbuild 删不掉系统临时文件）。**千万别用 `Get-Process esbuild | Stop-Process` 清"残留"**——那可能是正在跑的 dev server 的 esbuild 服务，杀了以后 vite 所有转译 500（"The service is no longer running"）
- dist 坑：`dist/index.html` 是手动构建的快照——代码更新后它不会自动跟进。**演示/拷 U 盘前必须 `npm run release`**（= build + 功能标记校验 + 生成 `release/演示版-<日期>-<commit>.html` 与使用说明；校验不过会失败退出）。标记必须选**会渲染到页面**的文案（注释里的字会被构建剥离——第一版用「推演舞台」就踩了这个坑）。2026-11 曾两次出现 dist 落后源码若干提交。手工验证 dist 是否含某特性：用 `[System.IO.File]::ReadAllText($p, UTF8)` 读再搜——PowerShell 5.1 的 `Get-Content` 对无 BOM UTF-8 按 GBK 读，中文字符串必搜不到（假阴性）
- 依赖坑：本机 npm 10.9.x 装 vitest 会崩在 `#loadPeerSet`；用 `npx -y npm@11 install` 绕过。切记 `--legacy-peer-deps` 会漏装 peer（`react-is` 被裁掉会直接导致 recharts 打包失败）
- 审计坑：本机 registry 指向 npmmirror，它不实现 audit 接口（报 NOT_IMPLEMENTED）——跑 `npm audit --registry=https://registry.npmjs.org`。npm 11 会警告 esbuild postinstall 被 allowScripts 拦截：无碍，esbuild 0.25 起用可选依赖放平台二进制，构建/测试照常。2026-11 已修至 audit 归零（vite 6.4 + vitest 4.1.12），后续新增依赖后建议复跑一次

## 数据基线变更清单（改 492/248/186 类数字时必看）

基线数字散落在 **6 个地方**，只改一处必然出现"本地绿、CI 红"。以 2026-11 的 248→250 / 492→494 为例：

| # | 位置 | 内容 |
|---|---|---|
| 1 | `public/data/agv_pool.json` / `extra_waybills.json` | 车队台数与额外运单（种子源头） |
| 2 | `backend/app/db.py` | 种子组装、快照视图 `v_fleet_current` |
| 3 | `backend/tests/*.py` | `SEEDED_WAYBILL_COUNT`、fleet 250/192/33/22、告警 15/12 |
| 4 | `tests/**/*.ts` | `fleet.test.ts` 的 250/192/22、`httpSource.test.ts` 回退快照 |
| 5 | `e2e/*.ts` | `192 辆`、`在线 250 台中的 192 台`、`250 台`、`11810 → 768 → 156 → 13`、`12 个异常` |
| 6 | **`.github/workflows/ci.yml`** | 「数据口径自检」里硬编码的 `assert len(rows) == 11810`（最容易漏） |

**改动顺序（一次改完，再跑一遍）**：

1. 先 `grep -rn "492\|248\|186\|37\|13 个异常" . --exclude-dir=node_modules --exclude-dir=.git` 列全影响面
2. 改 1→2（数据与种子）→ 跑 `pytest`
3. 改 3（后端断言）→ 跑 `pytest`
4. 改 4（前端单测）→ 跑 `npm run test`
5. 改 5（E2E）→ **只跑失败文件**，最后再整包一次
6. 改 6（CI 自检）+ 文档（README / AGENTS / docs/演示与答辩.md）
7. 推送后看 CI 三 job

**连带影响提醒（本轮踩过的）**：
- 车队数变化会改「派车网点池」→ `test_simulation_parity` 的前置条件（某站唯一待命车）可能失效
- 低电车数变化会改「低电占比 >60% 的站点数」→ 动态告警 9/10、异常 12/13 跟着变
- 新增车若驻在被断言的车站（如松岗）→ `filtered["count"] == 9` 变 10
