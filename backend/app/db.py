"""SQLite 连接、建表与种子数据。"""

from __future__ import annotations

from .db_dialect import POSTGRES, resolve_backend

import json
import random
import sqlite3
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Iterator

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "cargo.db"

# 线网 / 车池都以前端的 public/data 为唯一来源，避免前后端各存一份
DATA_DIR = Path(__file__).resolve().parents[2] / "public" / "data"
LINE_NETWORK_PATH = DATA_DIR / "line_network.json"
AGV_POOL_PATH = DATA_DIR / "agv_pool.json"

# 兜底线网：line_network.json 缺失时用（与前端 localRouteEngine.js 保持一致）
LINE_DEFINITIONS: list[dict] = [
    {
        "name": "1号线/罗宝线",
        "stations": [
            "罗湖", "国贸", "老街", "大剧院", "科学馆", "华强路", "岗厦", "会展中心", "购物公园", "香蜜湖",
            "车公庙", "竹子林", "侨城东", "华侨城", "世界之窗", "白石洲", "高新园", "深大", "桃园", "大新",
            "鲤鱼门", "前海湾", "新安", "宝安中心", "宝体", "坪洲", "西乡", "固戍", "后瑞", "机场东",
        ],
    },
    {
        "name": "2号线/8号线",
        "stations": [
            "赤湾", "蛇口港", "海上世界", "水湾", "东角头", "湾厦", "海月", "登良", "后海", "科苑",
            "红树湾", "世界之窗", "侨城北", "深康", "安托山", "侨香", "香蜜", "香梅北", "景田", "莲花西",
            "福田", "市民中心", "岗厦北", "华强北", "燕南", "大剧院", "湖贝", "黄贝岭", "新秀",
        ],
    },
    {
        "name": "3号线/龙岗线",
        "stations": [
            "福保", "益田", "石厦", "购物公园", "福田", "少年宫", "莲花村", "华新", "通新岭", "红岭",
            "老街", "晒布", "翠竹", "田贝", "水贝", "草埔", "布吉", "木棉湾", "大芬", "丹竹头",
            "六约", "塘坑", "横岗", "永湖", "荷坳", "大运", "爱联", "吉祥", "龙城广场", "南联", "双龙",
        ],
    },
    {
        "name": "5号线/环中线",
        "stations": [
            "赤湾", "荔湾", "铁路公园", "妈湾", "前湾公园", "前湾", "桂湾", "前海湾", "临海", "宝华",
            "宝安中心", "翻身", "灵芝", "洪浪北", "兴东", "留仙洞", "西丽", "大学城", "塘朗", "长岭陂",
            "民治", "深圳北", "白石龙", "民乐", "坂田", "杨美", "上水径", "下水径", "长龙", "布吉",
            "百鸽笼", "布心", "太安", "怡景", "黄贝岭",
        ],
    },
    {
        "name": "11号线/机场线",
        "stations": [
            "岗厦北", "华强南", "红岭南", "福田", "车公庙", "红树湾南", "后海", "南山", "前海湾", "宝安",
            "碧海湾", "机场", "机场北", "福永", "桥头", "塘尾", "马安山", "沙井", "后亭", "松岗", "碧头",
        ],
    },
    {
        "name": "14号线/东部快线",
        "stations": [
            "岗厦北", "黄木岗", "清水河", "布吉", "石芽岭", "六约北", "四联", "坳背", "大运", "宝龙",
            "锦龙", "坪山围", "坪山广场", "坪山中心", "坑梓", "沙田",
        ],
    },
]

MONTHS = ["2025-12", "2025-11", "2025-10", "2025-09", "2025-08", "2025-07",
          "2025-06", "2025-05", "2025-04", "2025-03", "2025-02", "2025-01"]
WAYBILLS_PER_CELL = 8      # 每个（线路,站,月）的运单数 → 123×12×8 ≈ 1.18 万单
ORDER_COUNT = 4000         # 订单数（一单可拆多票）
CUSTOMER_COUNT = 50
TRACK_NODES = 4            # 每条轨迹的节点数（取货/装车/到站/交付）
CATEGORIES = ["电子产品", "生鲜食品", "日用百货", "工业配件", "医疗物资"]
HOUR_POOL = [7, 8, 9, 10, 11, 12, 14, 15, 16, 17, 18, 19, 20, 21, 6, 13, 22, 23]
STATIONS_PER_LINE = 8

SCHEMA = """
CREATE TABLE IF NOT EXISTS lines (
    name     TEXT PRIMARY KEY,
    stations TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS waybills (
    id           TEXT PRIMARY KEY,
    waybill_no   TEXT NOT NULL UNIQUE,
    order_no     TEXT REFERENCES orders(order_no),
    line_name    TEXT NOT NULL,
    station      TEXT NOT NULL,
    month        TEXT NOT NULL CHECK (month GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]' AND CAST(substr(month, 6, 2) AS INTEGER) BETWEEN 1 AND 12),
    category     TEXT NOT NULL,
    weight_ton   REAL NOT NULL CHECK (weight_ton > 0),
    piece_count  INTEGER NOT NULL CHECK (piece_count >= 0),
    distance_km  REAL NOT NULL CHECK (distance_km >= 0),
    duration_min INTEGER NOT NULL CHECK (duration_min >= 0),
    hour         INTEGER NOT NULL CHECK (hour BETWEEN 0 AND 23)
);
CREATE INDEX IF NOT EXISTS idx_waybills_line    ON waybills(line_name);
CREATE INDEX IF NOT EXISTS idx_waybills_month   ON waybills(month);
CREATE INDEX IF NOT EXISTS idx_waybills_station ON waybills(station);
-- 复合/部分索引：覆盖"线路/站点 + 月份"与软删过滤，避免全表扫
CREATE INDEX IF NOT EXISTS idx_wb_line_month    ON waybills(line_name, month);
CREATE INDEX IF NOT EXISTS idx_wb_station_month ON waybills(station, month);
CREATE INDEX IF NOT EXISTS idx_wb_line_station_month ON waybills(line_name, station, month);

-- ── 业务主数据：客户（2026-12 参赛版）──
CREATE TABLE IF NOT EXISTS customers (
    customer_id   TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    kind          TEXT NOT NULL CHECK (kind IN ('电商','制造','冷链','快递','商超')),
    credit_level  TEXT NOT NULL CHECK (credit_level IN ('A','B','C')),
    monthly_ton   REAL NOT NULL CHECK (monthly_ton >= 0)
);

-- ── 订单（比运单更上游：一单可拆成多张运单）──
CREATE TABLE IF NOT EXISTS orders (
    order_no             TEXT PRIMARY KEY,
    customer_id          TEXT NOT NULL REFERENCES customers(customer_id),
    order_time           TEXT NOT NULL,
    category             TEXT NOT NULL,
    weight_ton           REAL NOT NULL CHECK (weight_ton > 0),
    piece_count          INTEGER NOT NULL CHECK (piece_count >= 0),
    origin_station       TEXT NOT NULL REFERENCES station(name),
    destination_station  TEXT NOT NULL REFERENCES station(name),
    status               TEXT NOT NULL CHECK (status IN ('pending','allocated','in_transit','delivered','cancelled')),
    business_date        TEXT NOT NULL CHECK (business_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]')
);
CREATE INDEX IF NOT EXISTS idx_orders_customer ON orders(customer_id);
CREATE INDEX IF NOT EXISTS idx_orders_date     ON orders(business_date);
CREATE INDEX IF NOT EXISTS idx_orders_status   ON orders(status);

-- ── 运单轨迹（append-only：取货→装车→到站/换乘→交付）──
CREATE TABLE IF NOT EXISTS shipment_track (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    waybill_no  TEXT NOT NULL,
    node        TEXT NOT NULL CHECK (node IN ('pickup','load','transfer','arrive','deliver')),
    station     TEXT NOT NULL REFERENCES station(name),
    occurred_at TEXT NOT NULL,
    vehicle     TEXT,
    note        TEXT
);
CREATE INDEX IF NOT EXISTS idx_track_waybill ON shipment_track(waybill_no, id);
CREATE INDEX IF NOT EXISTS idx_track_time    ON shipment_track(occurred_at);

-- ── 列车时刻表（让仿真有"发车依据"，而不是纯参数）──
CREATE TABLE IF NOT EXISTS timetable (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    line_name      TEXT NOT NULL REFERENCES lines(name),
    direction      TEXT NOT NULL CHECK (direction IN ('up','down')),
    period         TEXT NOT NULL CHECK (period IN ('peak','offpeak')),
    first_train    TEXT NOT NULL,
    last_train     TEXT NOT NULL,
    headway_min    INTEGER NOT NULL CHECK (headway_min > 0),
    station_count  INTEGER NOT NULL CHECK (station_count > 0),
    run_time_min   INTEGER NOT NULL CHECK (run_time_min > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_timetable_unique ON timetable(line_name, direction, period);

-- ── 迁移版本（替代"探测式迁移"）──
CREATE TABLE IF NOT EXISTS schema_version (
    version    TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL,
    note       TEXT
);

CREATE TABLE IF NOT EXISTS alerts (
    id      INTEGER PRIMARY KEY,
    time    TEXT NOT NULL,
    type    TEXT NOT NULL,
    message TEXT NOT NULL,
    station TEXT
);

CREATE TABLE IF NOT EXISTS fleet (
    id          INTEGER PRIMARY KEY CHECK (id = 1),
    total       INTEGER NOT NULL,
    active      INTEGER NOT NULL,
    idle        INTEGER NOT NULL,
    low_battery INTEGER NOT NULL,
    charging    INTEGER NOT NULL,
    battery     TEXT NOT NULL
);

-- ── 数据集接收层（2026-11 新增：随时接收外部数据集，历史永久保留）──
-- 原始终生层：收到的数据集原样全量落库，永不改写——加工错了可从这里重放
CREATE TABLE IF NOT EXISTS raw_ingest (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    received_at    TEXT NOT NULL,
    dataset        TEXT NOT NULL,
    business_date  TEXT NOT NULL,
    source         TEXT NOT NULL DEFAULT 'manual',
    row_count      INTEGER NOT NULL,
    payload_json   TEXT NOT NULL
);

-- 车队快照（SCD-2 缓慢变化维度）：每个数据集封版旧行、插入新行，历史全保留
CREATE TABLE IF NOT EXISTS fleet_snapshots (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    valid_from       TEXT NOT NULL,
    valid_to         TEXT,
    total            INTEGER NOT NULL,
    active           INTEGER NOT NULL,
    idle             INTEGER NOT NULL,
    low_battery      INTEGER NOT NULL,
    charging         INTEGER NOT NULL,
    battery          TEXT NOT NULL,
    source_ingest_id INTEGER
);
CREATE INDEX IF NOT EXISTS idx_fleet_snap_current ON fleet_snapshots(valid_to);

-- 当前版本视图：查询层只看 valid_to IS NULL 的行
DROP VIEW IF EXISTS v_fleet_current;
CREATE VIEW v_fleet_current AS
    SELECT * FROM fleet_snapshots
    WHERE valid_from <= date('now','localtime')
      AND (valid_to IS NULL OR valid_to > date('now','localtime'))
    ORDER BY id DESC LIMIT 1;
DROP VIEW IF EXISTS "车队当前视图";
CREATE VIEW "车队当前视图" AS
    SELECT "total" AS 在线总数, "active" AS 在运台数, "idle" AS 待命台数,
           "low_battery" AS 低电台数, "charging" AS 充电台数
    FROM fleet_snapshots
    WHERE valid_from <= date('now','localtime')
      AND (valid_to IS NULL OR valid_to > date('now','localtime'))
    ORDER BY id DESC LIMIT 1;

-- 每次仿真落一条，便于复盘与审计（同输入必然同输出）
CREATE TABLE IF NOT EXISTS simulation_runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at    TEXT NOT NULL,
    origin        TEXT NOT NULL,
    destination   TEXT NOT NULL,
    station_count INTEGER NOT NULL,
    duration_min  INTEGER NOT NULL,
    transfer_count INTEGER NOT NULL,
    revenue       REAL NOT NULL,
    total_cost    REAL NOT NULL,
    profit        REAL NOT NULL,
    request_json  TEXT NOT NULL,
    result_json   TEXT NOT NULL
);
"""

ALERTS_SEED = [
    (1, "10:42:15", "error", "福田站 - 货物积压预警（Level 2）", "福田"),
    (2, "10:41:03", "warning", "1号线 - 即将进入早高峰限流窗口", "会展中心"),
    (3, "10:38:22", "info", "ST-7825 到达 会展中心站", "会展中心"),
    (4, "10:35:10", "success", "任务 #9021 已下发至 11号线", None),
    (5, "10:32:05", "warning", "ST-6612 电量偏低（15%）- 请回库", "前海湾"),
    (6, "10:28:45", "info", "深圳北站 - 关键医疗物资已装车", "深圳北"),
]

FLEET_BATTERY_COLORS = [
    ("电量充足", "#10B981", "rgba(16, 185, 129, 0.6)"),
    ("中等电量", "#3B82F6", "rgba(59, 130, 246, 0.6)"),
    ("低电量", "#EF4444", "rgba(239, 68, 68, 0.6)"),
]


def load_line_definitions() -> list[dict]:
    """优先读 public/data/line_network.json（由百度线网导出），缺失时用内置 6 条骨干线。"""
    if LINE_NETWORK_PATH.exists():
        try:
            lines = json.loads(LINE_NETWORK_PATH.read_text(encoding="utf-8"))
            cleaned = [
                {"name": str(line.get("name", "")).strip(), "stations": [str(s).strip() for s in line.get("stations", []) if str(s).strip()]}
                for line in lines
                if str(line.get("name", "")).strip()
            ]
            if cleaned:
                return cleaned
        except (OSError, json.JSONDecodeError):
            pass
    return LINE_DEFINITIONS


@lru_cache(maxsize=1)
def load_agv_pool_agvs() -> list[dict]:
    """逐车明细：现阶段直接读 agv_pool.json；未来接真实小车数据时
    只需把这里换成查表/消息网关，接口层不变。

    lru_cache：3448 行 JSON 不该每个请求都重读（调用方均为只读，可共享引用）；
    损坏/缺失文件返回空列表，让 /api/fleet/vehicles 走"0 台"兜底而不是 500。"""
    try:
        if not AGV_POOL_PATH.exists():
            return []
        pool = json.loads(AGV_POOL_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return pool.get("agvs", [])


def build_fleet_seed() -> tuple:
    """车队快照由 agv_pool.json 统计得出，不再单独维护一份数字。"""
    if not AGV_POOL_PATH.exists():
        return (0, 0, 0, 0, 0, [])

    pool = json.loads(AGV_POOL_PATH.read_text(encoding="utf-8"))
    agvs = pool.get("agvs", [])
    threshold = pool.get("lowBatteryThreshold", 25)

    total = len(agvs)
    active = sum(1 for a in agvs if a.get("status") == "busy")
    idle = sum(1 for a in agvs if a.get("status") == "idle")
    charging = sum(1 for a in agvs if a.get("status") == "charging")
    low_battery = sum(1 for a in agvs if a.get("battery", 100) <= threshold)

    high = sum(1 for a in agvs if a.get("battery", 0) > 60)
    medium = sum(1 for a in agvs if 30 <= a.get("battery", 0) <= 60)
    if total > 0:
        high_pct = round(high / total * 100)
        medium_pct = round(medium / total * 100)
        low_pct = max(0, 100 - high_pct - medium_pct)
    else:
        high_pct = medium_pct = low_pct = 0

    battery = [
        {"name": name, "value": value, "color": color, "glow": glow}
        for (name, color, glow), value in zip(FLEET_BATTERY_COLORS, (high_pct, medium_pct, low_pct))
    ]
    return (total, active, idle, low_battery, charging, battery)


def connect():
    """连接工厂：按 DATABASE_URL 选择后端（默认 SQLite）。

    PG 后端目前是骨架（连接可用、schema 待 P1），因此默认仍走 SQLite，
    不会影响现有 77 例测试与本地演示。
    """
    if resolve_backend() == POSTGRES:
        from . import db_pg

        return db_pg.connect()

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    # 迁移要重建表，SQLite 会用临时文件；本机 TEMP 不可写时直接炸，改走内存
    conn.execute("PRAGMA temp_store = MEMORY")
    return conn


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    conn = connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _order_no(index: int) -> str:
    """订单号：确定性、可读、唯一。"""
    return f"ORD2025{index:05d}"


def _build_customers() -> list[tuple]:
    """50 个客户：类型 + 信用等级 + 月均货量（确定性生成）。"""
    kinds = ["电商", "制造", "冷链", "快递", "商超"]
    rows = []
    for i in range(CUSTOMER_COUNT):
        rng = random.Random(f"cust|{i}")
        rows.append(
            (
                f"CUST-{i + 1:03d}",
                f"货运客户{i + 1:02d}号",
                kinds[i % len(kinds)],
                "ABC"[i % 3],
                round(80 + rng.random() * 420, 1),
            )
        )
    return rows


def _build_orders(lines: list[dict]) -> list[tuple]:
    """4000 张订单：客户、时间、品类、起止站、状态（状态分布贴近真实：85% 已交付）。"""
    all_stations = sorted({s for line in lines for s in line["stations"]})
    rows: list[tuple] = []
    for i in range(ORDER_COUNT):
        rng = random.Random(f"order|{i}")
        month = MONTHS[i % len(MONTHS)]
        day = 1 + i % 28
        hour = HOUR_POOL[i % len(HOUR_POOL)]
        order_time = f"{month}-{day:02d}T{hour:02d}:00:00"
        origin = all_stations[(i * 7) % len(all_stations)]
        dest = all_stations[(i * 13 + 5) % len(all_stations)]
        if dest == origin:
            dest = all_stations[(all_stations.index(origin) + 1) % len(all_stations)]
        bucket = i % 100
        status = (
            "delivered" if bucket < 85
            else "in_transit" if bucket < 93
            else "allocated" if bucket < 97
            else "pending" if bucket < 99
            else "cancelled"
        )
        rows.append(
            (
                _order_no(i),
                f"CUST-{i % CUSTOMER_COUNT + 1:03d}",
                order_time,
                CATEGORIES[i % len(CATEGORIES)],
                round(2 + rng.random() * 10, 1),
                max(1, round((2 + rng.random() * 10) * 1000 / 60)),
                origin,
                dest,
                status,
                order_time[:10],
            )
        )
    return rows


def _build_waybills(lines: list[dict] | None = None) -> list[tuple]:
    """运单：123 站 × 12 月 × 每格 8 单 ≈ 1.18 万单；按序挂到订单（一单多票）。"""
    rows: list[tuple] = []
    source_lines = lines if lines is not None else load_line_definitions()
    index = 0

    for line_index, line in enumerate(source_lines):
        stations = line["stations"][:STATIONS_PER_LINE]
        for station_index, station in enumerate(stations):
            for month in MONTHS:
                for seq in range(WAYBILLS_PER_CELL):
                    rng = random.Random(f"{line['name']}|{station}|{month}|{seq}")
                    category = CATEGORIES[(line_index + station_index + seq) % len(CATEGORIES)]
                    weight_ton = round(2 + rng.random() * 10, 1)
                    distance_km = round(4 + rng.random() * 26, 1)
                    avg_speed = 28 + rng.random() * 14
                    duration_min = max(6, round(distance_km / avg_speed * 60 + 4 + rng.random() * 6))
                    hour = HOUR_POOL[int(rng.random() * len(HOUR_POOL))]
                    waybill_no = f"YD{month.replace('-', '')}{line_index + 1:02d}{station_index + 1:02d}{seq + 1:02d}"
                    rows.append(
                        (
                            waybill_no,
                            waybill_no,
                            _order_no(index % ORDER_COUNT),
                            line["name"],
                            station,
                            month,
                            category,
                            weight_ton,
                            max(1, round(weight_ton * 1000 / 60)),
                            distance_km,
                            duration_min,
                            hour,
                        )
                    )
                    index += 1

    # 额外运单：外部/人工导入的样本也要随种子落库（无订单归属）
    extra_path = DATA_DIR / "extra_waybills.json"
    if extra_path.exists():
        for item in json.loads(extra_path.read_text(encoding="utf-8")):
            rows.append(
                (
                    item["waybillNo"],
                    item["waybillNo"],
                    None,
                    item["lineName"],
                    item["station"],
                    item["month"],
                    item["category"],
                    item["weightTon"],
                    item["pieceCount"],
                    item["distanceKm"],
                    item["durationMin"],
                    item["hour"],
                )
            )
    return rows


def _build_tracks(waybills: list[tuple], lines: list[dict]) -> list[tuple]:
    """轨迹：只给最近 4000 张运单存 4 个节点（历史单不存轨迹＝真实的保留策略）。"""
    from datetime import datetime, timedelta

    next_station: dict[str, str] = {}
    for line in lines:
        st = line["stations"]
        for i, name in enumerate(st[:-1]):
            next_station.setdefault(name, st[i + 1])
    try:
        agv_ids = [a["id"] for a in load_agv_pool_agvs()] or ["AGV-BASE-01"]
    except Exception:
        agv_ids = ["AGV-BASE-01"]

    rows: list[tuple] = []
    for i, wb in enumerate(waybills[:ORDER_COUNT]):
        _id, waybill_no, _order, _line, station, month, _cat, _w, _p, _d, _dur, hour = wb
        start = datetime.fromisoformat(f"{month}-{1 + i % 28:02d}T{hour:02d}:00:00")
        nxt = next_station.get(station, station)
        nodes = (
            ("pickup", station, 0, "货主处取货"),
            ("load", station, 12, "站台装车（货叉穿门洞）"),
            ("arrive", nxt, 35, "列车到站"),
            ("deliver", nxt, 70, "交付收货人"),
        )
        for node, st, plus, note in nodes:
            rows.append(
                (
                    waybill_no,
                    node,
                    st,
                    (start + timedelta(minutes=plus)).isoformat(timespec="seconds"),
                    agv_ids[i % len(agv_ids)],
                    note,
                )
            )
    return rows


def _build_timetable(lines: list[dict]) -> list[tuple]:
    """时刻表：16 线 × 2 方向 × 2 时段（高峰/平峰）。"""
    rows: list[tuple] = []
    for line in lines:
        count = len(line["stations"])
        for direction in ("up", "down"):
            for period in ("peak", "offpeak"):
                rows.append(
                    (
                        line["name"],
                        direction,
                        period,
                        "06:30" if period == "peak" else "06:00",
                        "23:00" if period == "peak" else "23:30",
                        3 if period == "peak" else 7,
                        count,
                        max(8, round(count * 2.4)),
                    )
                )
    return rows


def _migrate(conn) -> None:
    """轻量迁移（幂等）：老库升级到数据集接收版。

    1. waybills 补 business_date / ingested_at 两列（存量行回填种子口径）
    2. fleet 旧表若有数据而 fleet_snapshots 为空 → 播种一条初始快照（valid_to=NULL 即当前）
    """
    wb_cols = {row[1] for row in conn.execute("PRAGMA table_info(waybills)").fetchall()}
    if "business_date" not in wb_cols:
        conn.execute("ALTER TABLE waybills ADD COLUMN business_date TEXT")
        conn.execute("UPDATE waybills SET business_date = month || '-01'")
    if "ingested_at" not in wb_cols:
        conn.execute("ALTER TABLE waybills ADD COLUMN ingested_at TEXT")
    if "deleted_at" not in wb_cols:
        # 软删除：行保留、列表默认过滤，历史与审计都不丢
        conn.execute("ALTER TABLE waybills ADD COLUMN deleted_at TEXT")
    # 状态机：状态列 + 流转表（append-only）。存量数据视为已交付
    if "status" not in wb_cols:
        conn.execute("ALTER TABLE waybills ADD COLUMN status TEXT NOT NULL DEFAULT 'created'")
        conn.execute("UPDATE waybills SET status = 'delivered'")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS waybill_transition (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            waybill_no TEXT NOT NULL,
            from_status TEXT,
            to_status  TEXT NOT NULL,
            at         TEXT NOT NULL,
            actor      TEXT,
            note       TEXT
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_wb_transition ON waybill_transition(waybill_no, id)")
    # 种子数据（ingested_at 为空）视为历史单，状态置为已交付
    conn.execute("UPDATE waybills SET status = 'delivered' WHERE ingested_at IS NULL AND status = 'created'")

    old_fleet = conn.execute("SELECT COUNT(*) AS n FROM fleet").fetchone()["n"]
    snap_count = conn.execute("SELECT COUNT(*) AS n FROM fleet_snapshots").fetchone()["n"]
    if old_fleet > 0 and snap_count == 0:
        row = conn.execute("SELECT * FROM fleet WHERE id = 1").fetchone()
        if row:
            conn.execute(
                """INSERT INTO fleet_snapshots
                   (valid_from, valid_to, total, active, idle, low_battery, charging, battery, source_ingest_id)
                   VALUES (?, NULL, ?, ?, ?, ?, ?, ?, NULL)""",
                ("2026-11-01", row["total"], row["active"], row["idle"],
                 row["low_battery"], row["charging"], row["battery"]),
            )

    # 3. 站点主数据 + waybills 外键（2026-11：从"自由文本"升级为可校验引用）
    _ensure_station_master(conn)
    _ensure_waybills_v2(conn)
    _ensure_history_tables(conn)
    _create_business_views(conn)


def _create_business_views(conn) -> None:
    """业务视图（与 API 同口径）：线路负载、24h 品类趋势。

    单独建函数是因为 waybills 重建表时必须先 DROP 视图，重建后再恢复。
    """
    conn.executescript(
        """
        DROP VIEW IF EXISTS v_line_load;
        CREATE VIEW v_line_load AS
            SELECT line_name,
                   ROUND(SUM(weight_ton), 1) AS load_ton,
                   COUNT(*)                  AS waybill_count
            FROM waybills WHERE deleted_at IS NULL
            GROUP BY line_name;

        DROP VIEW IF EXISTS v_hourly_trend;
        CREATE VIEW v_hourly_trend AS
            SELECT hour,
                   category,
                   ROUND(SUM(weight_ton), 1) AS weight_ton,
                   COUNT(*)                  AS waybill_count
            FROM waybills WHERE deleted_at IS NULL
            GROUP BY hour, category;
        """
    )


def _ensure_history_tables(conn) -> None:
    """历史留存（append-only）：
    - waybill_history：运单的增/改/删全量快照（删除后仍可追溯）
    - simulation_runs_archive：被清理的仿真审计记录（先归档再删，不丢历史）
    """
    conn.execute(
        """CREATE TABLE IF NOT EXISTS waybill_history (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            waybill_no  TEXT NOT NULL,
            action      TEXT NOT NULL CHECK (action IN ('create','update','delete')),
            before_json TEXT,
            after_json  TEXT,
            changed_at  TEXT NOT NULL,
            source      TEXT
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_wb_history ON waybill_history(waybill_no, id)")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS simulation_runs_archive (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id      INTEGER NOT NULL,
            archived_at TEXT NOT NULL,
            payload_json TEXT NOT NULL
        )"""
    )


def _ensure_station_master(conn) -> None:
    """站点主数据表：waybills.station 的外键目标；跨线同名站标记为换乘站。"""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS station (name TEXT PRIMARY KEY, is_transfer INTEGER NOT NULL DEFAULT 0)"
    )
    counter: dict[str, int] = {}
    for line in load_line_definitions():
        for name in line["stations"]:
            counter[name] = counter.get(name, 0) + 1
    if counter:
        conn.executemany(
            """INSERT INTO station(name, is_transfer) VALUES (?, ?)
               ON CONFLICT(name) DO UPDATE SET is_transfer = excluded.is_transfer""",
            [(name, 1 if count > 1 else 0) for name, count in counter.items()],
        )


def _ensure_waybills_v2(conn) -> None:
    """给 waybills 补 order_no + month/status CHECK（SQLite 不支持 ADD CONSTRAINT → 重建表，幂等）。

    判断依据是建表语句本身：已含 order_no 与 GLOB 即视为新结构，直接返回。
    老库缺列时用常量兜底，保证数据可平移。
    """
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='waybills'").fetchone()
    ddl = (row["sql"] or "") if row else ""
    if "order_no" in ddl and "BETWEEN 1 AND 12" in ddl and "status IN (" in ddl:
        return

    # 视图引用 waybills，会阻塞 RENAME；先删后建（_create_business_views 负责恢复）
    conn.executescript("DROP VIEW IF EXISTS v_line_load; DROP VIEW IF EXISTS v_hourly_trend;")

    cols = {r[1] for r in conn.execute("PRAGMA table_info(waybills)")}
    order_expr = "order_no" if "order_no" in cols else "NULL"
    status_expr = "status" if "status" in cols else "'delivered'"
    deleted_expr = "deleted_at" if "deleted_at" in cols else "NULL"
    business_expr = "business_date" if "business_date" in cols else "month || '-01'"
    ingested_expr = "ingested_at" if "ingested_at" in cols else "NULL"

    conn.execute(
        """CREATE TABLE waybills_v2 (
            id            TEXT PRIMARY KEY,
            waybill_no    TEXT NOT NULL UNIQUE,
            order_no      TEXT REFERENCES orders(order_no),
            line_name     TEXT NOT NULL REFERENCES lines(name),
            station       TEXT NOT NULL REFERENCES station(name),
            month         TEXT NOT NULL CHECK (month GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]' AND CAST(substr(month, 6, 2) AS INTEGER) BETWEEN 1 AND 12),
            category      TEXT NOT NULL,
            weight_ton    REAL NOT NULL CHECK (weight_ton > 0),
            piece_count   INTEGER NOT NULL CHECK (piece_count >= 0),
            distance_km   REAL NOT NULL CHECK (distance_km >= 0),
            duration_min  INTEGER NOT NULL CHECK (duration_min >= 0),
            hour          INTEGER NOT NULL CHECK (hour BETWEEN 0 AND 23),
            business_date TEXT,
            ingested_at   TEXT,
            deleted_at    TEXT,
            status        TEXT NOT NULL DEFAULT 'created'
                          CHECK (status IN ('created','allocated','in_transit','delivered','cancelled'))
        )"""
    )
    conn.execute(
        f"""INSERT INTO waybills_v2
            (id, waybill_no, order_no, line_name, station, month, category, weight_ton, piece_count,
             distance_km, duration_min, hour, business_date, ingested_at, deleted_at, status)
            SELECT id, waybill_no, {order_expr}, line_name, station, month, category, weight_ton,
                   piece_count, distance_km, duration_min, hour, {business_expr}, {ingested_expr},
                   {deleted_expr}, {status_expr}
            FROM waybills"""
    )
    conn.execute("DROP TABLE waybills")
    conn.execute("ALTER TABLE waybills_v2 RENAME TO waybills")
    for sql in (
        "CREATE INDEX IF NOT EXISTS idx_waybills_line ON waybills(line_name)",
        "CREATE INDEX IF NOT EXISTS idx_waybills_month ON waybills(month)",
        "CREATE INDEX IF NOT EXISTS idx_waybills_station ON waybills(station)",
        "CREATE INDEX IF NOT EXISTS idx_wb_line_month ON waybills(line_name, month)",
        "CREATE INDEX IF NOT EXISTS idx_wb_station_month ON waybills(station, month)",
        "CREATE INDEX IF NOT EXISTS idx_wb_line_station_month ON waybills(line_name, station, month)",
    ):
        conn.execute(sql)


def init_db(force: bool = False) -> None:
    """建表 + 首次写入种子数据（库已存在则不重复灌）。"""
    with get_conn() as conn:
        conn.executescript(SCHEMA)
        # 结构先行：老库先升级到当前结构（站点主数据 + waybills 新列/约束），再决定是否重灌
        _ensure_station_master(conn)
        _ensure_waybills_v2(conn)

        if force:
            # 顺序必须是"先子后父"：waybills 引用 lines/station，先删 lines 会触发外键失败
            # 先子后父：轨迹/运单/订单/客户/时刻表 → 告警/车队 → 线网
            conn.executescript(
                "DELETE FROM shipment_track; DELETE FROM waybills; DELETE FROM orders;"
                " DELETE FROM customers; DELETE FROM timetable;"
                " DELETE FROM alerts; DELETE FROM fleet; DELETE FROM lines;"
            )

        existing = conn.execute("SELECT COUNT(*) AS n FROM waybills").fetchone()["n"]
        if existing and not force:
            _migrate(conn)  # 老库升级（补列/播种快照）后直接返回
            return

        lines = load_line_definitions()

        conn.executemany(
            "INSERT OR REPLACE INTO lines(name, stations) VALUES (?, ?)",
            [(line["name"], json.dumps(line["stations"], ensure_ascii=False)) for line in lines],
        )
        # 订单/运单都引用 station(name)：必须先建站点主数据，否则插单时外键找不到目标
        _ensure_station_master(conn)
        customers = _build_customers()
        conn.executemany(
            """INSERT OR REPLACE INTO customers(customer_id, name, kind, credit_level, monthly_ton)
               VALUES (?, ?, ?, ?, ?)""",
            customers,
        )
        conn.executemany(
            """INSERT OR REPLACE INTO orders
               (order_no, customer_id, order_time, category, weight_ton, piece_count,
                origin_station, destination_station, status, business_date)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            _build_orders(lines),
        )
        waybills = _build_waybills(lines)
        conn.executemany(
            """INSERT OR REPLACE INTO waybills
               (id, waybill_no, order_no, line_name, station, month, category,
                weight_ton, piece_count, distance_km, duration_min, hour)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            waybills,
        )
        conn.executemany(
            """INSERT OR REPLACE INTO shipment_track
               (waybill_no, node, station, occurred_at, vehicle, note)
               VALUES (?, ?, ?, ?, ?, ?)""",
            _build_tracks(waybills, lines),
        )
        conn.executemany(
            """INSERT OR REPLACE INTO timetable
               (line_name, direction, period, first_train, last_train,
                headway_min, station_count, run_time_min)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            _build_timetable(lines),
        )
        conn.execute(
            "INSERT OR REPLACE INTO schema_version(version, applied_at, note) VALUES (?, datetime('now'), ?)",
            ("2026-12-competition", "参赛版结构：客户/订单/轨迹/时刻表 + 约束与索引"),
        )
        conn.executemany(
            "INSERT OR REPLACE INTO alerts(id, time, type, message, station) VALUES (?, ?, ?, ?, ?)",
            ALERTS_SEED,
        )
        total, active, idle, low_battery, charging, battery = build_fleet_seed()
        conn.execute(
            "INSERT OR REPLACE INTO fleet(id, total, active, idle, low_battery, charging, battery) VALUES (1, ?, ?, ?, ?, ?, ?)",
            (total, active, idle, low_battery, charging, json.dumps(battery, ensure_ascii=False)),
        )

        # 种子灌完后跑迁移：新库也得到一条初始车队快照（SCD-2 起点）
        _migrate(conn)
