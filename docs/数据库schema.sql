-- ============================================================
-- 轨道物流货运平台 · 数据库结构（SQLite）
-- 文件：backend/data/cargo.db
-- 由系统自动导出，用于汇报与评审
-- ============================================================

-- ── TABLE alerts ── 告警事件（静态种子）（6 行）
CREATE TABLE alerts (
    id      INTEGER PRIMARY KEY,
    time    TEXT NOT NULL,
    type    TEXT NOT NULL,
    message TEXT NOT NULL,
    station TEXT
);

-- ── TABLE fleet ── 车队汇总（单行，历史兼容）（1 行）
CREATE TABLE fleet (
    id          INTEGER PRIMARY KEY CHECK (id = 1),
    total       INTEGER NOT NULL,
    active      INTEGER NOT NULL,
    idle        INTEGER NOT NULL,
    low_battery INTEGER NOT NULL,
    charging    INTEGER NOT NULL,
    battery     TEXT NOT NULL
);

-- ── TABLE fleet_snapshots ── 车队快照（SCD-2：valid_from/valid_to）（1 行）
CREATE TABLE fleet_snapshots (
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

-- ── TABLE lines ── 线路主数据（name 主键，stations 为 JSON 站序）（16 行）
CREATE TABLE lines (
    name     TEXT PRIMARY KEY,
    stations TEXT NOT NULL
);

-- ── TABLE raw_ingest ── 原始数据批次（payload_json 全量留存，可重放）（0 行）
CREATE TABLE raw_ingest (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    received_at    TEXT NOT NULL,
    dataset        TEXT NOT NULL,
    business_date  TEXT NOT NULL,
    source         TEXT NOT NULL DEFAULT 'manual',
    row_count      INTEGER NOT NULL,
    payload_json   TEXT NOT NULL
);

-- ── TABLE simulation_runs ── 仿真审计（请求+结果双 JSON）（0 行）
CREATE TABLE simulation_runs (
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

-- ── TABLE simulation_runs_archive ── 仿真归档（清理前先归档）（0 行）
CREATE TABLE simulation_runs_archive (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id      INTEGER NOT NULL,
            archived_at TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );

-- ── TABLE station ── 站点主数据（351 站，is_transfer=1 为换乘站）（351 行）
CREATE TABLE station (name TEXT PRIMARY KEY, is_transfer INTEGER NOT NULL DEFAULT 0);

-- ── TABLE waybill_history ── 运单变更历史（增/改/删全量快照，append-only）（0 行）
CREATE TABLE waybill_history (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            waybill_no  TEXT NOT NULL,
            action      TEXT NOT NULL CHECK (action IN ('create','update','delete')),
            before_json TEXT,
            after_json  TEXT,
            changed_at  TEXT NOT NULL,
            source      TEXT
        );

-- ── TABLE waybill_transition ── 状态流转（append-only；created→allocated→in_transit→delivered）（0 行）
CREATE TABLE waybill_transition (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            waybill_no TEXT NOT NULL,
            from_status TEXT,
            to_status  TEXT NOT NULL,
            at         TEXT NOT NULL,
            actor      TEXT,
            note       TEXT
        );

-- ── TABLE waybills ── 运单事实表（外键→lines/station；CHECK 5 条；status 状态机；deleted_at 软删）（492 行）
CREATE TABLE "waybills" (
            id           TEXT PRIMARY KEY,
            waybill_no   TEXT NOT NULL UNIQUE,
            line_name    TEXT NOT NULL REFERENCES lines(name),
            station      TEXT NOT NULL REFERENCES station(name),
            month        TEXT NOT NULL,
            category     TEXT NOT NULL,
            weight_ton   REAL NOT NULL CHECK (weight_ton > 0),
            piece_count  INTEGER NOT NULL CHECK (piece_count >= 0),
            distance_km  REAL NOT NULL CHECK (distance_km >= 0),
            duration_min INTEGER NOT NULL CHECK (duration_min >= 0),
            hour         INTEGER NOT NULL CHECK (hour BETWEEN 0 AND 23),
            business_date TEXT,
            ingested_at   TEXT,
            deleted_at    TEXT,
            status        TEXT NOT NULL DEFAULT 'created'
        );

CREATE INDEX idx_fleet_snap_current ON fleet_snapshots(valid_to);
CREATE INDEX idx_waybills_line    ON waybills(line_name);
CREATE INDEX idx_waybills_month   ON waybills(month);
CREATE INDEX idx_waybills_station ON waybills(station);
CREATE INDEX idx_wb_history ON waybill_history(waybill_no, id);
CREATE INDEX idx_wb_transition ON waybill_transition(waybill_no, id);
-- ── VIEW v_fleet_current ── 当前车队视图（按本地日期取生效版本）（1 行）
CREATE VIEW v_fleet_current AS
    SELECT * FROM fleet_snapshots
    WHERE valid_from <= date('now','localtime')
      AND (valid_to IS NULL OR valid_to > date('now','localtime'))
    ORDER BY id DESC LIMIT 1;

-- ── VIEW 车队当前视图 ── （? 行）
CREATE VIEW "车队当前视图" AS
    SELECT "total" AS 在线总数, "active" AS 在运台数, "idle" AS 待命台数,
           "low_battery" AS 低电台数, "charging" AS 充电台数
    FROM "车队历史快照表"
    WHERE "valid_to" IS NULL
    ORDER BY "id" DESC LIMIT 1;
