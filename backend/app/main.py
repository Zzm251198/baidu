"""深圳轨道物流货运平台 · 后端 API

启动：
    cd backend
    .venv\\Scripts\\python -m uvicorn app.main:app --reload --port 8000

接口契约与前端 src/data/types.ts 对齐，前端切换数据源：
    .env.local
    VITE_DATA_SOURCE=http
    VITE_API_BASE=/api        # dev 走 vite 代理，见 vite.config.ts
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated

from fastapi import Response, FastAPI, Header, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware

from .db import get_conn, init_db, load_agv_pool_agvs
from .schemas import (
    AlertOut,
    AgvVehicleOut,
    CostBreakdown,
    CostRequest,
    FleetOut,
    FleetVehiclesOut,
    IngestOut,
    IngestRequest,
    LineOut,
    SimulateRequest,
    SimulationRunOut,
    WaybillCreate,
    WaybillOut,
    WaybillUpdate,
)
from .services import alert_rules, export_excel, simulation
from .services import simulation_capacity

# 调度算法注册表（插点 B）：新增算法在这里登记一行即可，路由/落库/导出全复用。
ALGORITHMS = {
    "baseline": simulation.simulate,
    "capacity-first": simulation_capacity.simulate,
}


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="轨道物流货运平台 API", version="0.1.0", lifespan=lifespan)

# 前端 dev server 跑在 3000，允许跨域直连（生产建议由网关统一出口）
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _row_to_waybill(row) -> WaybillOut:
    return WaybillOut(
        id=row["id"],
        waybillNo=row["waybill_no"],
        lineName=row["line_name"],
        station=row["station"],
        month=row["month"],
        category=row["category"],
        weightTon=row["weight_ton"],
        pieceCount=row["piece_count"],
        distanceKm=row["distance_km"],
        durationMin=row["duration_min"],
        hour=row["hour"],
        businessDate=row["business_date"],
        ingestedAt=row["ingested_at"],
    )


def _git_commit() -> str:
    """当前进程跑的是哪一版代码（短 commit hash，未提交改动会标 +dirty）。

    用来抓"幽灵旧进程"：端口被老进程占着、新接口莫名 404 时，
    对一下 health 里的 commit 就知道谁在顶班。git 不可用（如拷走的裸目录）
    返回 "unknown"——这本身就是一条线索。
    """
    repo = Path(__file__).resolve().parents[2]
    try:
        head = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=3, cwd=repo,
        )
        commit = head.stdout.strip()
        if not commit:
            return "unknown"

        # 已跟踪文件有未提交改动 → 标 dirty；忽略未跟踪文件（如作业目录），它们不参与运行
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            capture_output=True, text=True, timeout=3, cwd=repo,
        )
        if dirty.stdout.strip():
            return f"{commit}+dirty"
        return commit
    except (OSError, subprocess.SubprocessError):
        return "unknown"


# 模块导入时定格：uvicorn --reload 重载模块会刷新这两个值，
# 所以它们反映的就是"此刻正在服务请求的这段代码"
_APP_STARTED_AT = datetime.now().isoformat(timespec="seconds")
_GIT_COMMIT = _git_commit()


def _require_admin_token(provided: str | None) -> None:
    """管理类接口的令牌校验。

    用 secrets.compare_digest 而不是 == ：后者在字符串比较时会"提前返回"，
    理论上可被按响应时间逐字符猜出令牌（时序攻击）。虽然是 demo，习惯要立对。
    """
    expected = os.environ.get("DEMO_ADMIN_TOKEN")
    if not expected:
        # 未配置令牌 = 本地 demo 模式，保持可用性（README 里写明了上线必须配）
        return
    if not provided or not secrets.compare_digest(provided, expected):
        raise HTTPException(status_code=403, detail="缺少或错误的管理令牌（请求头 X-Demo-Token）")


@app.get("/api/health")
def health(verbose: Annotated[bool, Query()] = False) -> dict:
    """健康检查。

    默认只返回业务计数（对外可暴露的部分）；进程身份（commit / startedAt / pid）
    属于内部信息，需要显式 ?verbose=1 才给——排障时够用，平时不泄露。
    """
    with get_conn() as conn:
        waybills = conn.execute("SELECT COUNT(*) AS n FROM waybills WHERE deleted_at IS NULL").fetchone()["n"]
        lines = conn.execute("SELECT COUNT(*) AS n FROM lines").fetchone()["n"]

    payload: dict = {
        "status": "ok",
        "lines": lines,
        "waybills": waybills,
    }
    if verbose:
        payload.update(
            {
                "commit": _GIT_COMMIT,
                "startedAt": _APP_STARTED_AT,
                "pid": os.getpid(),
            }
        )
    return payload


@app.get("/api/lines", response_model=list[LineOut])
def list_lines() -> list[LineOut]:
    with get_conn() as conn:
        rows = conn.execute("SELECT name, stations FROM lines ORDER BY name").fetchall()
    return [LineOut(name=row["name"], stations=json.loads(row["stations"])) for row in rows]


@app.get("/api/waybills", response_model=list[WaybillOut])
def list_waybills(
    line: Annotated[str | None, Query()] = None,
    station: Annotated[str | None, Query()] = None,
    month: Annotated[str | None, Query()] = None,
    category: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=20000)] = 2000,
    offset: Annotated[int, Query(ge=0)] = 0,
    response: Response = None,
) -> list[WaybillOut]:
    clauses: list[str] = ["deleted_at IS NULL"]
    params: list[object] = []
    if line:
        clauses.append("line_name = ?")
        params.append(line)
    if station:
        clauses.append("station = ?")
        params.append(station)
    if month:
        clauses.append("month = ?")
        params.append(month)
    if category:
        clauses.append("category = ?")
        params.append(category)

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = (
        f"SELECT * FROM waybills {where} "
        "ORDER BY line_name, station, month, waybill_no LIMIT ? OFFSET ?"
    )
    with get_conn() as conn:
        rows = conn.execute(sql, (*params, limit, offset)).fetchall()
        total = conn.execute(f"SELECT COUNT(*) AS n FROM waybills {where}", params).fetchone()["n"]
    if response is not None:
        # 分页元信息放在响应头，保持既有数组契约不变（前端无需改动）
        response.headers["X-Total-Count"] = str(total)
        response.headers["Access-Control-Expose-Headers"] = "X-Total-Count"
    return [_row_to_waybill(row) for row in rows]


@app.get("/api/waybills/{waybill_no}", response_model=WaybillOut)
def get_waybill(waybill_no: str) -> WaybillOut:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM waybills WHERE waybill_no = ? AND deleted_at IS NULL", (waybill_no,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="运单不存在")
    return _row_to_waybill(row)


def _assert_line_station(conn, line_name: str, station: str) -> None:
    """入库前校验（外键的友好前置）：线路必须存在，站点必须属于该线路。

    外键能挡住脏数据，但报错是 SQLite 原文（FOREIGN KEY constraint failed），
    对调用方没信息量。这里先给出 422 + 具体原因。
    """
    row = conn.execute("SELECT stations FROM lines WHERE name = ?", (line_name,)).fetchone()
    if not row:
        raise HTTPException(status_code=422, detail=f"线路不存在：{line_name}")
    if station not in json.loads(row["stations"]):
        raise HTTPException(status_code=422, detail=f"站点「{station}」不属于线路「{line_name}」")


def _record_waybill_history(conn, waybill_no: str, action: str, before, after) -> None:
    """运单历史（append-only）：增/改/删都留全量快照，删除后仍可追溯。"""
    conn.execute(
        """INSERT INTO waybill_history (waybill_no, action, before_json, after_json, changed_at, source)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (
            waybill_no,
            action,
            json.dumps(dict(before), ensure_ascii=False) if before is not None else None,
            json.dumps(dict(after), ensure_ascii=False) if after is not None else None,
            datetime.now().isoformat(timespec="seconds"),
            "api",
        ),
    )


@app.post("/api/waybills", response_model=WaybillOut, status_code=201)
def create_waybill(payload: WaybillCreate) -> WaybillOut:
    with get_conn() as conn:
        _assert_line_station(conn, payload.lineName, payload.station)
        exists = conn.execute("SELECT deleted_at FROM waybills WHERE waybill_no = ?", (payload.waybillNo,)).fetchone()
        if exists and exists["deleted_at"] is None:
            raise HTTPException(status_code=409, detail="运单号已存在")
        if exists:
            # 已软删的运单号复用：覆盖字段并复活（不新增行，避免 UNIQUE 冲突）
            conn.execute(
                """UPDATE waybills SET line_name=?, station=?, month=?, category=?, weight_ton=?,
                       piece_count=?, distance_km=?, duration_min=?, hour=?, deleted_at=NULL, status='created'
                   WHERE waybill_no=?""",
                (payload.lineName, payload.station, payload.month, payload.category, payload.weightTon,
                 payload.pieceCount, payload.distanceKm, payload.durationMin, payload.hour, payload.waybillNo),
            )
            revived = conn.execute("SELECT * FROM waybills WHERE waybill_no = ?", (payload.waybillNo,)).fetchone()
            _record_waybill_history(conn, payload.waybillNo, "update", None, revived)
            return _row_to_waybill(revived)
        conn.execute(
            """INSERT INTO waybills
               (id, waybill_no, line_name, station, month, category,
                weight_ton, piece_count, distance_km, duration_min, hour)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                payload.waybillNo,
                payload.waybillNo,
                payload.lineName,
                payload.station,
                payload.month,
                payload.category,
                payload.weightTon,
                payload.pieceCount,
                payload.distanceKm,
                payload.durationMin,
                payload.hour,
            ),
        )
        row = conn.execute("SELECT * FROM waybills WHERE waybill_no = ? AND deleted_at IS NULL", (payload.waybillNo,)).fetchone()
        _record_waybill_history(conn, payload.waybillNo, "create", None, row)
    return _row_to_waybill(row)


@app.patch("/api/waybills/{waybill_no}", response_model=WaybillOut)
def update_waybill(waybill_no: str, payload: WaybillUpdate) -> WaybillOut:
    fields = payload.model_dump(exclude_none=True)
    if not fields:
        raise HTTPException(status_code=400, detail="没有需要更新的字段")

    column_map = {
        "station": "station",
        "month": "month",
        "category": "category",
        "weightTon": "weight_ton",
        "pieceCount": "piece_count",
        "distanceKm": "distance_km",
        "durationMin": "duration_min",
        "hour": "hour",
    }
    assignments = ", ".join(f"{column_map[key]} = ?" for key in fields)
    values = list(fields.values())

    with get_conn() as conn:
        before = conn.execute("SELECT * FROM waybills WHERE waybill_no = ? AND deleted_at IS NULL", (waybill_no,)).fetchone()
        if "station" in fields:
            # 只改站时也要保证站点存在于主数据（线路归属由现有行的 line_name 决定）
            current = conn.execute("SELECT line_name FROM waybills WHERE waybill_no = ?", (waybill_no,)).fetchone()
            if current is None:
                raise HTTPException(status_code=404, detail="运单不存在")
            _assert_line_station(conn, current["line_name"], fields["station"])
        cursor = conn.execute(
            f"UPDATE waybills SET {assignments} WHERE waybill_no = ?", (*values, waybill_no)
        )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="运单不存在")
        row = conn.execute("SELECT * FROM waybills WHERE waybill_no = ? AND deleted_at IS NULL", (waybill_no,)).fetchone()
        _record_waybill_history(conn, waybill_no, "update", before, row)
    return _row_to_waybill(row)


@app.delete("/api/waybills/{waybill_no}", status_code=204)
def delete_waybill(waybill_no: str) -> None:
    with get_conn() as conn:
        before = conn.execute("SELECT * FROM waybills WHERE waybill_no = ? AND deleted_at IS NULL", (waybill_no,)).fetchone()
        if before is None:
            raise HTTPException(status_code=404, detail="运单不存在")
        conn.execute("UPDATE waybills SET deleted_at = ? WHERE waybill_no = ?",
                     (datetime.now().isoformat(timespec="seconds"), waybill_no))
        _record_waybill_history(conn, waybill_no, "delete", before, None)


@app.get("/api/waybills/{waybill_no}/history")
def waybill_history(waybill_no: str) -> list[dict]:
    """运单变更历史：create / update / delete 全量快照，按时间倒序。"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, action, before_json, after_json, changed_at, source FROM waybill_history WHERE waybill_no = ? ORDER BY id DESC",
            (waybill_no,),
        ).fetchall()
    return [
        {
            "id": r["id"],
            "action": r["action"],
            "before": json.loads(r["before_json"]) if r["before_json"] else None,
            "after": json.loads(r["after_json"]) if r["after_json"] else None,
            "changedAt": r["changed_at"],
            "source": r["source"],
        }
        for r in rows
    ]


WAYBILL_TRANSITIONS = {
    "created": {"allocated", "cancelled"},
    "allocated": {"in_transit", "cancelled"},
    "in_transit": {"delivered", "cancelled"},
    "delivered": set(),
    "cancelled": set(),
}


@app.post("/api/waybills/{waybill_no}/transition")
def transition_waybill(waybill_no: str, payload: dict) -> dict:
    """运单状态流转（受控）：非法流转返回 409，每次流转写一条 append-only 记录。"""
    to_status = str(payload.get("to") or "").strip()
    note = str(payload.get("note") or "")
    with get_conn() as conn:
        row = conn.execute(
            "SELECT status FROM waybills WHERE waybill_no = ? AND deleted_at IS NULL", (waybill_no,)
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="运单不存在")
        from_status = row["status"]
        if to_status not in WAYBILL_TRANSITIONS.get(from_status, set()):
            raise HTTPException(status_code=409, detail=f"非法流转：{from_status} → {to_status}")
        at = datetime.now().isoformat(timespec="seconds")
        conn.execute(
            "INSERT INTO waybill_transition (waybill_no, from_status, to_status, at, actor, note) VALUES (?, ?, ?, ?, ?, ?)",
            (waybill_no, from_status, to_status, at, "api", note),
        )
        conn.execute("UPDATE waybills SET status = ? WHERE waybill_no = ?", (to_status, waybill_no))
    return {"waybillNo": waybill_no, "from": from_status, "to": to_status, "at": at}


@app.get("/api/waybills/{waybill_no}/transitions")
def list_transitions(waybill_no: str) -> dict:
    """运单状态与完整流转历史（倒序）。"""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT status FROM waybills WHERE waybill_no = ? AND deleted_at IS NULL", (waybill_no,)
        ).fetchone()
        rows = conn.execute(
            "SELECT from_status, to_status, at, actor, note FROM waybill_transition WHERE waybill_no = ? ORDER BY id DESC",
            (waybill_no,),
        ).fetchall()
    if row is None:
        raise HTTPException(status_code=404, detail="运单不存在")
    return {
        "waybillNo": waybill_no,
        "status": row["status"],
        "transitions": [
            {"from": r["from_status"], "to": r["to_status"], "at": r["at"], "actor": r["actor"], "note": r["note"]}
            for r in rows
        ],
    }


@app.get("/api/stats/line-load")
def stats_line_load() -> list[dict]:
    """线路负载（后端聚合，替代前端全量计算）。

    口径与前端 buildLineLoad 一致：负载=该线运单重量和；运力=800+站数×40；负载率=负载/运力。
    """
    with get_conn() as conn:
        months = conn.execute("SELECT COUNT(DISTINCT month) AS n FROM waybills WHERE deleted_at IS NULL").fetchone()["n"]
        rows = conn.execute(
            """SELECT line_name, ROUND(SUM(weight_ton) / :months, 1) AS load
               FROM waybills WHERE deleted_at IS NULL GROUP BY line_name""",
            {"months": max(1, months)},
        ).fetchall()
        stations = {
            r["name"]: len(json.loads(r["stations"]))
            for r in conn.execute("SELECT name, stations FROM lines")
        }
    result = []
    for row in rows:
        station_count = stations.get(row["line_name"], 0)
        capacity = 800 + station_count * 40
        load = float(row["load"] or 0)
        result.append(
            {
                "lineName": row["line_name"],
                "loadTon": load,
                "capacityTon": capacity,
                "rate": min(999, round(load / capacity * 100)) if capacity else 0,
            }
        )
    return sorted(result, key=lambda item: item["rate"], reverse=True)


@app.get("/api/stats/hourly-trend")
def stats_hourly_trend() -> dict:
    """24 小时 × 品类的货量趋势（后端聚合）。

    返回扁平行，前端按需透视；合计等于全部有效运单重量，便于对账。
    """
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT hour, category, ROUND(SUM(weight_ton), 1) AS weight
               FROM waybills WHERE deleted_at IS NULL
               GROUP BY hour, category ORDER BY hour, category"""
        ).fetchall()
    points = [
        {"hour": int(r["hour"]), "category": r["category"], "weightTon": float(r["weight"] or 0)}
        for r in rows
    ]
    with get_conn() as conn:
        months = conn.execute(
            "SELECT COUNT(DISTINCT month) AS n FROM waybills WHERE deleted_at IS NULL"
        ).fetchone()["n"]
    return {
        "points": points,
        "totalTon": round(sum(p["weightTon"] for p in points), 1),
        "hours": 24,
        "months": max(1, months),
    }


@app.get("/api/customers")
def list_customers() -> list[dict]:
    """客户主数据（50 家）：类型、信用等级、月均货量。"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT customer_id, name, kind, credit_level, monthly_ton FROM customers ORDER BY customer_id"
        ).fetchall()
    return [
        {
            "customerId": r["customer_id"],
            "name": r["name"],
            "kind": r["kind"],
            "creditLevel": r["credit_level"],
            "monthlyTon": r["monthly_ton"],
        }
        for r in rows
    ]


@app.get("/api/orders")
def list_orders(
    limit: Annotated[int, Query(ge=1, le=5000)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
    status: Annotated[str | None, Query()] = None,
    customer_id: Annotated[str | None, Query()] = None,
    response: Response = None,
) -> list[dict]:
    """订单列表（分页 + 状态/客户过滤），响应头 X-Total-Count 给总数。"""
    where = ["1=1"]
    params: list = []
    if status:
        where.append("o.status = ?")
        params.append(status)
    if customer_id:
        where.append("o.customer_id = ?")
        params.append(customer_id)
    clause = " AND ".join(where)
    sql = (
        "SELECT o.order_no, o.customer_id, c.name AS customer_name, o.order_time, o.category,"
        " o.weight_ton, o.piece_count, o.origin_station, o.destination_station, o.status,"
        " o.business_date"
        " FROM orders o LEFT JOIN customers c ON c.customer_id = o.customer_id"
        f" WHERE {clause} ORDER BY o.business_date DESC, o.order_no LIMIT ? OFFSET ?"
    )
    with get_conn() as conn:
        rows = conn.execute(sql, (*params, limit, offset)).fetchall()
        total = conn.execute(f"SELECT COUNT(*) AS n FROM orders o WHERE {clause}", params).fetchone()["n"]
    if response is not None:
        response.headers["X-Total-Count"] = str(total)
        response.headers["Access-Control-Expose-Headers"] = "X-Total-Count"
    return [
        {
            "orderNo": r["order_no"],
            "customerId": r["customer_id"],
            "customerName": r["customer_name"],
            "orderTime": r["order_time"],
            "category": r["category"],
            "weightTon": r["weight_ton"],
            "pieceCount": r["piece_count"],
            "originStation": r["origin_station"],
            "destinationStation": r["destination_station"],
            "status": r["status"],
            "businessDate": r["business_date"],
        }
        for r in rows
    ]


@app.get("/api/orders/{order_no}")
def get_order(order_no: str) -> dict:
    """订单详情：订单本身 + 拆出的运单数 + 最新轨迹节点。"""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT o.*, c.name AS customer_name FROM orders o"
            " LEFT JOIN customers c ON c.customer_id = o.customer_id WHERE o.order_no = ?",
            (order_no,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="订单不存在")
        waybills = conn.execute(
            "SELECT waybill_no, line_name, station, month, status FROM waybills WHERE order_no = ? ORDER BY waybill_no",
            (order_no,),
        ).fetchall()
    return {
        "orderNo": row["order_no"],
        "customerId": row["customer_id"],
        "customerName": row["customer_name"],
        "orderTime": row["order_time"],
        "category": row["category"],
        "weightTon": row["weight_ton"],
        "pieceCount": row["piece_count"],
        "originStation": row["origin_station"],
        "destinationStation": row["destination_station"],
        "status": row["status"],
        "businessDate": row["business_date"],
        "waybills": [dict(w) for w in waybills],
    }


@app.get("/api/waybills/{waybill_no}/tracks")
def list_waybill_tracks(waybill_no: str) -> dict:
    """运单轨迹：取货 → 装车 → 到站 → 交付（只对最近 4000 单留存）。"""
    with get_conn() as conn:
        exists = conn.execute(
            "SELECT 1 FROM waybills WHERE waybill_no = ? AND deleted_at IS NULL", (waybill_no,)
        ).fetchone()
        if exists is None:
            raise HTTPException(status_code=404, detail="运单不存在")
        rows = conn.execute(
            "SELECT node, station, occurred_at, vehicle, note FROM shipment_track"
            " WHERE waybill_no = ? ORDER BY id",
            (waybill_no,),
        ).fetchall()
    return {"waybillNo": waybill_no, "tracks": [dict(r) for r in rows]}


@app.get("/api/timetable")
def list_timetable(line_name: Annotated[str | None, Query()] = None) -> list[dict]:
    """列车时刻表：16 线 × 2 方向 × 2 时段。"""
    sql = (
        "SELECT line_name, direction, period, first_train, last_train, headway_min,"
        " station_count, run_time_min FROM timetable"
    )
    params: list = []
    if line_name:
        sql += " WHERE line_name = ?"
        params.append(line_name)
    sql += " ORDER BY line_name, direction, period"
    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


@app.get("/api/fleet", response_model=FleetOut)
def get_fleet() -> FleetOut:
    """车队聚合：优先读快照当前版（数据集接收后的最新版本），老库无快照回退旧表。"""
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM v_fleet_current").fetchone()
        if row is None:
            row = conn.execute("SELECT * FROM fleet WHERE id = 1").fetchone()
    if row is None:
        raise HTTPException(status_code=500, detail="车队数据未初始化")
    return FleetOut(
        total=row["total"],
        active=row["active"],
        idle=row["idle"],
        lowBattery=row["low_battery"],
        charging=row["charging"],
        battery=json.loads(row["battery"]),
    )


@app.get("/api/fleet/vehicles", response_model=FleetVehiclesOut)
def list_fleet_vehicles(station: str | None = Query(default=None, description="按站点过滤（homeStation 精确匹配）")) -> FleetVehiclesOut:
    """车队逐车明细——真实小车数据的接入窗口。

    现阶段从 agv_pool.json 供数（与 /api/fleet 聚合同源）；
    未来接入真实车队时替换 db.load_agv_pool_agvs 的实现即可，本接口契约不变。
    """
    agvs = load_agv_pool_agvs()
    if station:
        agvs = [a for a in agvs if a.get("homeStation") == station]
    items = [
        AgvVehicleOut(
            id=str(a.get("id", "")),
            homeStation=str(a.get("homeStation", "")),
            status=str(a.get("status", "idle")),
            battery=int(a.get("battery", 0)),
            capacityKg=int(a.get("capacityKg", 0)),
        )
        for a in agvs
    ]
    return FleetVehiclesOut(count=len(items), agvs=items)


# ─────────────── 数据集接收（随时可调：外部系统推数据进库） ───────────────

_WAYBILL_REQUIRED = {"waybillNo", "lineName", "station", "month", "category", "weightTon"}
_FLEET_REQUIRED = {"total", "active", "idle", "lowBattery", "charging"}


@app.post("/api/ingest/dataset", response_model=IngestOut, status_code=201)
def ingest_dataset(payload: IngestRequest) -> IngestOut:
    """接收一份数据集，随时可调。统一动作：原始数据全量落 raw_ingest（永不改写，可审计可重放），再按类型加工：

    - waybills：运单号已存在的跳过（事实表只增不覆盖，历史天然保留）；新单写入并打 business_date / ingested_at。
    - fleet：SCD-2 快照——当前版本封版（valid_to=本次业务日期），插入新行作为当前版本；历史全保留。
    - alerts：告警事件直接追加（id 自增）。
    """
    rows = [r.model_dump() for r in payload.rows]
    received_at = datetime.now().isoformat(timespec="seconds")

    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO raw_ingest (received_at, dataset, business_date, source, row_count, payload_json) VALUES (?, ?, ?, ?, ?, ?)",
            (received_at, payload.dataset, payload.businessDate, payload.source, len(rows), json.dumps(rows, ensure_ascii=False)),
        )
        ingest_id = cur.lastrowid

        inserted = skipped = 0
        note = ""

        if payload.dataset == "waybills":
            invalid = 0
            last_reason = ""
            for r in rows:
                missing = _WAYBILL_REQUIRED - r.keys()
                if missing:
                    skipped += 1
                    continue
                dup = conn.execute(
                    "SELECT deleted_at FROM waybills WHERE waybill_no = ?", (r["waybillNo"],)
                ).fetchone()
                if dup and dup["deleted_at"] is None:
                    skipped += 1
                    continue
                if dup:
                    # 已软删的同号运单：复活（重置状态），计为 inserted
                    conn.execute(
                        """UPDATE waybills SET line_name=?, station=?, month=?, category=?, weight_ton=?,
                               piece_count=?, distance_km=?, duration_min=?, hour=?,
                               deleted_at=NULL, status='created', business_date=?, ingested_at=?
                           WHERE waybill_no=?""",
                        (r["lineName"], r["station"], r["month"], r["category"], float(r["weightTon"]),
                         int(r.get("pieceCount") or 0), float(r.get("distanceKm") or 0),
                         int(r.get("durationMin") or 0), int(r.get("hour") or 0),
                         payload.businessDate, received_at, r["waybillNo"]),
                    )
                    inserted += 1
                    continue
                try:
                    _assert_line_station(conn, r["lineName"], r["station"])
                except HTTPException as exc:
                    # 入库校验：线路/站点不在主数据里 → 不进库，计入跳过并记原因
                    skipped += 1
                    invalid += 1
                    last_reason = str(exc.detail)
                    continue
                conn.execute(
                    """INSERT INTO waybills
                       (id, waybill_no, line_name, station, month, category,
                        weight_ton, piece_count, distance_km, duration_min, hour,
                        business_date, ingested_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (r.get("id") or r["waybillNo"], r["waybillNo"], r["lineName"], r["station"],
                     r["month"], r["category"], float(r["weightTon"]),
                     int(r.get("pieceCount") or 0), float(r.get("distanceKm") or 0),
                     int(r.get("durationMin") or 0), int(r.get("hour") or 0),
                     payload.businessDate, received_at),
                )
                inserted += 1
            note = "运单只增不覆盖：新单入库，重复运单号跳过"
            if invalid:
                note += f"；校验不通过 {invalid} 行（最近原因：{last_reason}）"

        elif payload.dataset == "fleet":
            if not rows:
                raise HTTPException(status_code=422, detail="fleet 数据集至少需要一行快照")
            snap = rows[0]
            missing = _FLEET_REQUIRED - snap.keys()
            if missing:
                raise HTTPException(status_code=422, detail="fleet 快照缺字段：" + ", ".join(sorted(missing)))
            battery = snap.get("battery") or [
                {"name": "电量充足", "value": 65, "color": "#10B981", "glow": "rgba(16,185,129,.6)"},
                {"name": "中等电量", "value": 25, "color": "#3B82F6", "glow": "rgba(59,130,246,.6)"},
                {"name": "低电量", "value": 10, "color": "#EF4444", "glow": "rgba(239,68,68,.6)"},
            ]
            conn.execute(
                "UPDATE fleet_snapshots SET valid_to = ? WHERE valid_to IS NULL AND valid_from < ?",
                (payload.businessDate, payload.businessDate),
            )
            conn.execute(
                """INSERT INTO fleet_snapshots
                   (valid_from, valid_to, total, active, idle, low_battery, charging, battery, source_ingest_id)
                   VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?)""",
                (payload.businessDate, int(snap["total"]), int(snap["active"]), int(snap["idle"]),
                 int(snap["lowBattery"]), int(snap["charging"]),
                 json.dumps(battery, ensure_ascii=False), ingest_id),
            )
            inserted = 1
            note = "SCD-2 快照：旧行封版保留，新行为当前版本"

        elif payload.dataset == "alerts":
            for r in rows:
                if not r.get("message"):
                    skipped += 1
                    continue
                conn.execute(
                    "INSERT INTO alerts (time, type, message, station) VALUES (?, ?, ?, ?)",
                    (r.get("time") or received_at[11:19], r.get("type") or "info", r["message"], r.get("station")),
                )
                inserted += 1
            note = "告警事件追加（id 自增）"

    return IngestOut(
        ingestId=ingest_id, dataset=payload.dataset, businessDate=payload.businessDate,
        received=len(rows), inserted=inserted, skipped=skipped, note=note,
    )


@app.get("/api/ingest")
def list_ingests(limit: Annotated[int, Query(ge=1, le=100)] = 20) -> list[dict]:
    """摄取历史：收到过哪些数据集、何时、多少行（不含正文）。"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, received_at, dataset, business_date, source, row_count FROM raw_ingest ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [
        {
            "id": r["id"], "receivedAt": r["received_at"], "dataset": r["dataset"],
            "businessDate": r["business_date"], "source": r["source"], "rowCount": r["row_count"],
        }
        for r in rows
    ]


@app.get("/api/ingest/{ingest_id}")
def get_ingest(ingest_id: int) -> dict:
    """原始数据集回看：payload 全量返回（审计 / 重放用）。"""
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM raw_ingest WHERE id = ?", (ingest_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="摄取记录不存在")
    return {
        "id": row["id"], "receivedAt": row["received_at"], "dataset": row["dataset"],
        "businessDate": row["business_date"], "source": row["source"],
        "rowCount": row["row_count"], "rows": json.loads(row["payload_json"]),
    }


@app.get("/api/fleet/history")
def fleet_history() -> list[dict]:
    """车队快照全历史（SCD-2）：任意时点的车队状态都可回看。"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, valid_from, valid_to, total, active, idle, low_battery, charging FROM fleet_snapshots ORDER BY valid_from, id",
        ).fetchall()
    return [
        {
            "id": r["id"], "validFrom": r["valid_from"], "validTo": r["valid_to"] or "当前",
            "total": r["total"], "active": r["active"], "idle": r["idle"],
            "lowBattery": r["low_battery"], "charging": r["charging"],
        }
        for r in rows
    ]


@app.get("/api/alerts", response_model=list[AlertOut])
def list_alerts() -> list[AlertOut]:
    """告警 = 动态规则（负载率/低电量，现算）+ 静态种子事件（示例）。

    动态规则下沉到这里，是为了让"接口数字"与"页面数字"永远一致：
    此前前端自己算 10 条、接口只给 6 条，页面上 13 个异常在接口里查不到。
    """
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM alerts ORDER BY time DESC").fetchall()
        dynamic = alert_rules.build_dynamic_alerts(conn)

    return [
        *[AlertOut(**item) for item in dynamic],
        *[
            AlertOut(id=row["id"], time=row["time"], type=row["type"], message=row["message"], station=row["station"])
            for row in rows
        ],
    ]


@app.post("/api/cost/estimate", response_model=CostBreakdown)
def cost_estimate(payload: CostRequest) -> CostBreakdown:
    result = simulation.estimate(
        station_count=payload.stationCount,
        duration_min=payload.durationMin,
        transfer_count=payload.transferCount,
        cargo_weight_kg=payload.cargoWeightKg,
        cargo_count=payload.cargoCount,
        agv_node_count=payload.agvNodeCount,
    )
    return CostBreakdown(**result)


@app.post(
    "/api/simulate",
    summary="执行一次调度仿真",
    description=(
        "输入订单参数与路径方案（路径由前端百度地铁库查得），"
        "返回列车编排 / AGV 编排 / 作业行 / 经营指标 / 风险评估。"
        "输出结构与前端 src/simulation/simulationEngine.js 完全一致，"
        "每次调用落库 simulation_runs 便于审计。"
    ),
)
def run_simulation(payload: SimulateRequest) -> dict:
    request_payload = payload.model_dump()
    # 算法分流：未知算法回落 baseline（有意容错），但必须把"回退事实"透出给调用方与审计
    requested = request_payload.get("algorithm") or "baseline"
    algorithm_fallback = requested not in ALGORITHMS
    request_payload["algorithmFallback"] = algorithm_fallback
    engine = ALGORITHMS.get(requested, simulation.simulate)
    result = engine(request_payload["order"], request_payload["route"])

    if not result["success"]:
        return {**result, "runId": None, "algorithmFallback": algorithm_fallback}

    metrics = result["metrics"]
    summary = result["routeSummary"]
    with get_conn() as conn:
        cursor = conn.execute(
            """INSERT INTO simulation_runs
               (created_at, origin, destination, station_count, duration_min, transfer_count,
                revenue, total_cost, profit, request_json, result_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                datetime.now().isoformat(timespec="seconds"),
                summary["originStationName"],
                summary["destinationStationName"],
                int(metrics["totalStationCount"]),
                int(metrics["totalDurationMin"]),
                int(metrics["transferCount"]),
                float(metrics["revenue"]),
                float(metrics["totalCost"]),
                float(metrics["profit"]),
                json.dumps(request_payload, ensure_ascii=False),
                json.dumps(result, ensure_ascii=False),
            ),
        )
        run_id = cursor.lastrowid

    return {**result, "runId": run_id, "algorithmFallback": algorithm_fallback}


@app.get("/api/simulations", response_model=list[SimulationRunOut])
def list_simulations(limit: Annotated[int, Query(ge=1, le=200)] = 20) -> list[SimulationRunOut]:
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT id, created_at, origin, destination, station_count, duration_min,
                      transfer_count, revenue, total_cost, profit, request_json
               FROM simulation_runs ORDER BY id DESC LIMIT ?""",
            (limit,),
        ).fetchall()

    def _audit_flag(raw: str, key: str) -> bool:
        """request_json 里的布尔归因（早期记录没有该字段时为 False）。"""
        try:
            return bool(json.loads(raw).get(key))
        except (TypeError, ValueError):
            return False

    def _audit_field(raw: str, key: str, fallback: str) -> str:
        """从 request_json 取审计归因字段；早期记录没有该字段时回落到默认值。"""
        try:
            return str(json.loads(raw).get(key) or fallback)
        except (TypeError, ValueError):
            return fallback

    return [
        SimulationRunOut(
            id=row["id"],
            createdAt=row["created_at"],
            origin=row["origin"],
            destination=row["destination"],
            stationCount=row["station_count"],
            durationMin=row["duration_min"],
            transferCount=row["transfer_count"],
            revenue=row["revenue"],
            totalCost=row["total_cost"],
            profit=row["profit"],
            algorithm=_audit_field(row["request_json"], "algorithm", "baseline"),
            routeStrategy=_audit_field(row["request_json"], "routeStrategy", "smart"),
            algorithmFallback=_audit_flag(row["request_json"], "algorithmFallback"),
        )
        for row in rows
    ]


@app.delete(
    "/api/simulations",
    summary="清理仿真历史（保留最近 N 条）",
    description=(
        "每次演示 / E2E 都会往 simulation_runs 落一条审计记录，时间久了列表会被测试记录刷屏。"
        "按 id 倒序保留最近 keep 条，其余删除；keep=0 即清空。"
    ),
)
def clear_simulations(
    keep: Annotated[int, Query(ge=0, le=1000)] = 20,
    x_demo_token: Annotated[str | None, Header(alias="X-Demo-Token")] = None,
) -> dict:
    """清理仿真历史。

    **需要管理令牌**：设了环境变量 DEMO_ADMIN_TOKEN 时，请求必须带
    `X-Demo-Token: <同值>`；没设时按 demo 模式放行（本地演示不受影响）。
    这样一旦把服务放到局域网/公网，不会有"任何人 curl 一下清空审计库"的窗口。
    """
    _require_admin_token(x_demo_token)
    with get_conn() as conn:
        # 先归档再删：审计记录不因"清理列表"而永久丢失
        doomed = conn.execute(
            """SELECT * FROM simulation_runs
               WHERE id NOT IN (SELECT id FROM simulation_runs ORDER BY id DESC LIMIT ?)""",
            (keep,),
        ).fetchall()
        archived_at = datetime.now().isoformat(timespec="seconds")
        for row in doomed:
            conn.execute(
                "INSERT INTO simulation_runs_archive (run_id, archived_at, payload_json) VALUES (?, ?, ?)",
                (row["id"], archived_at, json.dumps(dict(row), ensure_ascii=False)),
            )
        cursor = conn.execute(
            """DELETE FROM simulation_runs
               WHERE id NOT IN (SELECT id FROM simulation_runs ORDER BY id DESC LIMIT ?)""",
            (keep,),
        )
        deleted = cursor.rowcount
    return {"deleted": deleted, "kept": keep, "archived": len(doomed)}


@app.get("/api/simulations/archive")
def list_simulation_archive(limit: Annotated[int, Query(ge=1, le=200)] = 20) -> list[dict]:
    """被清理的仿真记录归档（只读，用于事后审计）。"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, run_id, archived_at, payload_json FROM simulation_runs_archive ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [
        {
            "archiveId": r["id"],
            "runId": r["run_id"],
            "archivedAt": r["archived_at"],
            "run": json.loads(r["payload_json"]),
        }
        for r in rows
    ]


@app.get(
    "/api/simulations/{run_id}/export.xlsx",
    summary="导出某次仿真结果为 Excel",
    description=(
        "读取 simulation_runs 里存下的结果（不重新计算），生成 5 个 sheet 的 xlsx："
        "运行摘要 / 列车编排 / AGV 编排 / 作业明细 / 风险评估。"
        "在内存中生成，不落盘。"
    ),
)
def export_simulation(run_id: int) -> Response:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM simulation_runs WHERE id = ?", (run_id,)).fetchone()

    if row is None:
        raise HTTPException(status_code=404, detail="仿真记录不存在")

    content = export_excel.build_workbook(dict(row))

    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            # 纯 ASCII 文件名：中文文件名需要 RFC 5987 的 filename*= 编码，很多下载器不认
            "Content-Disposition": f'attachment; filename="simulation-{run_id}.xlsx"',
            "Content-Length": str(len(content)),
        },
    )
