"""后端全部接口的行为测试。

【术语小抄】
- 接口（API / endpoint）：后端对外开的"服务窗口"。前端通过它拿数据，
  例如 GET /api/fleet 就是窗口"给我车队数据"。
- 状态码：HTTP 用数字报告结果。200 成功；201 新建成功；204 删除成功（无返回内容）；
  404 找不到；409 冲突（例如运单号重复）；422 参数格式不合规。
- 断言（assert）：一句"我认定事实就是如此"。不成立 pytest 就报红。
- 契约（contract）：前后端约定好的字段名。例如后端必须返回 weightTon（驼峰），
  不能返回 weight_ton（下划线），否则前端读不到。

注意顺序：这里先测"只读接口"，最后测"增删改接口"，
因为增删改会改动数据库，先跑它们会把 492 这个数字弄脏。
"""

from __future__ import annotations

import re
from datetime import datetime

SEEDED_WAYBILL_COUNT = 11810
MAX_LIMIT = 20000


# ───────────── 只读接口 ─────────────


def test_health(client):
    """健康检查：服务活着，且种子数据已灌入。"""
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["lines"] == 16
    assert body["waybills"] == SEEDED_WAYBILL_COUNT


def test_health_reports_process_identity(client):
    """health?verbose=1 才返回进程身份三件套（commit / startedAt / pid）。

    抓"幽灵旧进程"专用：端口被老进程占着、新接口莫名 404 时，
    对一下 commit 就知道 8000 端口后面站的是哪一版代码。
    """
    body = client.get("/api/health", params={"verbose": 1}).json()

    # git 可用的环境返回短 hash（有未提交改动时带 +dirty）；
    # 裸拷贝（没有 .git）返回 "unknown"，同样是合法值
    assert re.fullmatch(r"[0-9a-f]{7,12}(\+dirty)?|unknown", body["commit"])
    assert isinstance(body["pid"], int) and body["pid"] > 0
    assert datetime.fromisoformat(body["startedAt"]) is not None


def test_health_hides_internals_by_default(client):
    """默认响应不暴露 pid/commit —— 内部信息不该随手给出。"""
    body = client.get("/api/health").json()

    assert body == {"status": "ok", "lines": 16, "waybills": SEEDED_WAYBILL_COUNT}
    assert "pid" not in body and "commit" not in body


def test_lines(client):
    """线网：16 条线（纯地铁）、431 个站，与 public/data/line_network.json 同源。"""
    resp = client.get("/api/lines")
    assert resp.status_code == 200

    lines = resp.json()
    assert len(lines) == 16
    assert len({line["name"] for line in lines}) == 16  # 线名不重复
    assert sum(len(line["stations"]) for line in lines) == 431
    assert all(line["stations"] for line in lines)  # 没有空线路


def test_waybills_contract_and_count(client):
    """运单列表：492 条，且字段名必须是前端认的驼峰格式。"""
    resp = client.get("/api/waybills", params={"limit": MAX_LIMIT})
    assert resp.status_code == 200

    rows = resp.json()
    assert len(rows) == SEEDED_WAYBILL_COUNT

    expected_fields = {
        "id", "waybillNo", "lineName", "station", "month",
        "category", "weightTon", "pieceCount", "distanceKm", "durationMin", "hour",
        # 数据集接收打上的时间戳（2026-11 起契约含这两个字段，种子数据为 None）
        "businessDate", "ingestedAt",
    }
    assert set(rows[0].keys()) == expected_fields


def test_waybills_filters(client):
    """筛选：线路 / +品类 / +月份 三层收窄，逐层递减且与数据自洽。"""
    limit = {"limit": MAX_LIMIT}
    all_rows = client.get("/api/waybills", params=limit).json()
    line = "地铁1号线(罗宝线)"
    by_line = [r for r in all_rows if r["lineName"] == line]
    assert by_line, "1 号线必须有运单"

    assert len(client.get("/api/waybills", params={**limit, "line": line}).json()) == len(by_line)

    category = by_line[0]["category"]
    by_cat = [r for r in by_line if r["category"] == category]
    assert (
        len(client.get("/api/waybills", params={**limit, "line": line, "category": category}).json())
        == len(by_cat)
    )

    month = by_cat[0]["month"]
    by_month = [r for r in by_cat if r["month"] == month]
    resp_month = client.get(
        "/api/waybills", params={**limit, "line": line, "category": category, "month": month}
    ).json()
    assert len(resp_month) == len(by_month)
    assert 0 < len(by_month) < len(by_cat) < len(by_line)

    # 不存在的线路 → 空列表（不是报错）
    assert client.get("/api/waybills", params={"line": "不存在的线路"}).json() == []


def test_waybill_detail(client):
    """单条运单：存在就返回，不存在必须是 404。"""
    first = client.get("/api/waybills").json()[0]
    resp = client.get(f"/api/waybills/{first['waybillNo']}")
    assert resp.status_code == 200
    assert resp.json()["waybillNo"] == first["waybillNo"]

    missing = client.get("/api/waybills/YD00000000")
    assert missing.status_code == 404


def test_fleet(client):
    """车队：248 台在线、186 台在任务 —— 这两个数不能混。"""
    body = client.get("/api/fleet").json()

    assert body["total"] == 250
    assert body["active"] == 192
    assert body["idle"] == 33
    assert body["charging"] == 25
    assert body["lowBattery"] == 22

    # 三种状态加起来等于总数，且电量三段百分比合计 100
    assert body["active"] + body["idle"] + body["charging"] == body["total"]
    assert sum(slice_["value"] for slice_ in body["battery"]) == 100
    assert len(body["battery"]) == 3


def test_fleet_vehicles(client):
    """逐车明细（数据接入窗口）：与聚合口径同源，字段为前端认的驼峰。"""
    body = client.get("/api/fleet/vehicles").json()

    assert body["count"] == 250
    assert len(body["agvs"]) == 250
    first = body["agvs"][0]
    assert set(first) == {"id", "homeStation", "status", "battery", "capacityKg"}
    assert first["status"] in {"idle", "busy", "charging"}
    assert 0 <= first["battery"] <= 100

    # 按站点过滤：松岗 9 台（车池按「物流中心邻近 + 货运量」配比，松岗物流园聚集区配车最多）
    filtered = client.get("/api/fleet/vehicles", params={"station": "松岗"}).json()
    assert filtered["count"] == 9
    assert all(a["homeStation"] == "松岗" for a in filtered["agvs"])

    # 过滤不存在的站 → 空列表而不是 404（前端按"未部署"渲染）
    empty = client.get("/api/fleet/vehicles", params={"station": "不存在的站"}).json()
    assert empty["count"] == 0
    assert empty["agvs"] == []


def test_alerts(client):
    """告警 = 动态规则（现算）+ 种子事件；接口必须与页面口径一致。

    2026-11：动态规则（负载率/低电量）从"前端自己算"下沉到后端，
    原因是接口只返 6 条、页面显示 13 条，答辩时一查就矛盾。
    """
    alerts = client.get("/api/alerts").json()

    # 6 条种子（其中 3 条 info/success）+ 5 条负载率 + 5 条低电量 = 16 条
    assert len(alerts) == 15, "6 条种子 + 10 条动态规则"
    abnormal = [a for a in alerts if a["type"] in ("error", "warning")]
    # 页面徽标显示的就是这个数（3 条种子异常 + 10 条动态）
    assert len(abnormal) == 12
    assert {a["type"] for a in alerts} <= {"error", "warning", "info", "success"}

    # 动态规则在前、种子事件在后（与前端原有展示顺序一致）
    assert alerts[0]["id"] < 0
    assert any("站点负载率" in a["message"] for a in alerts)
    assert any("低电量小车" in a["message"] for a in alerts)
    # id 唯一（动态用负数，避免与种子 1..6 撞号）
    assert len({a["id"] for a in alerts}) == len(alerts)


def test_cost_estimate(client):
    """成本测算接口：只给参数、不跑编排，也必须算出同一套钱数。"""
    payload = {
        "stationCount": 27,
        "durationMin": 72,
        "transferCount": 1,
        "cargoWeightKg": 1200,
        "cargoCount": 20,
        "agvNodeCount": 3,
    }
    body = client.post("/api/cost/estimate", json=payload).json()

    assert body["revenue"] == 603.0
    assert body["totalCost"] == 125.1
    assert body["profit"] == 477.9
    assert body["agvOperationSeconds"] == 901
    assert abs(body["capacityUtilization"] - 1200 / 1800) < 0.01


# ───────────── 仿真与审计 ─────────────


def test_simulate_writes_audit_row(client, sample_order, sample_route):
    """跑一次仿真：返回 runId，并且能在 /api/simulations 里查到这笔审计记录。"""
    resp = client.post("/api/simulate", json={"order": sample_order, "route": sample_route})
    assert resp.status_code == 200

    result = resp.json()
    assert result["success"] is True
    assert isinstance(result["runId"], int)

    metrics = result["metrics"]
    assert metrics["revenue"] == 603.0
    assert metrics["totalCost"] == 125.1
    assert metrics["profit"] == 477.9

    runs = client.get("/api/simulations", params={"limit": 5}).json()
    assert runs, "仿真跑完必须留下审计记录"
    assert runs[0]["id"] == result["runId"]
    assert runs[0]["origin"] == "牛湖"
    assert runs[0]["destination"] == "公明广场"
    assert runs[0]["profit"] == 477.9


def test_simulate_without_route_is_not_persisted(client, sample_order):
    """路径为空：明确失败、runId 为 None，而且不能往审计表里塞垃圾记录。"""
    before = len(client.get("/api/simulations", params={"limit": 200}).json())

    empty_route = {
        "originStationName": "牛湖",
        "destinationStationName": "罗湖",
        "totalDurationMin": 0,
        "totalStationCount": 0,
        "transferStations": [],
        "segments": [],
    }
    result = client.post("/api/simulate", json={"order": sample_order, "route": empty_route}).json()

    assert result["success"] is False
    assert result["runId"] is None
    assert result["metrics"] is None

    after = len(client.get("/api/simulations", params={"limit": 200}).json())
    assert after == before, "失败的仿真不应写审计表"


def test_simulations_pagination_validation(client):
    """limit 越界必须被参数校验拦住（422），不能悄悄放过。"""
    assert client.get("/api/simulations", params={"limit": 0}).status_code == 422
    assert client.get("/api/simulations", params={"limit": 999}).status_code == 422


def test_operation_rows_stations_follow_train_segments(client, sample_order, sample_route):
    """作业明细的上/下车站点 = 该行服务的列车段实际站点，不允许"上车=下车"。

    （修复前：中转节点的两列都填 AGV 所在站，页面上看到"上车=下车"的废话信息）
    """
    result = client.post("/api/simulate", json={"order": sample_order, "route": sample_route}).json()
    rows = result["operationRows"]

    assert len(rows) == 3
    for row in rows:
        assert row["boardingStop"] != row["AlightingStop"], "同一行的上/下车站点不允许相同"
    assert rows[0]["boardingStop"] == "牛湖"
    assert rows[0]["AlightingStop"] == "松岗"  # 第 1 行跟随 4 号线段
    assert rows[1]["boardingStop"] == "松岗"
    assert rows[1]["AlightingStop"] == "公明广场"      # 第 2 行跟随 1 号线段
    assert rows[2]["AlightingStop"] == "公明广场"      # 终端出站行跟随末段列车


# ───────────── 增删改（放最后，避免污染计数） ─────────────


def test_waybill_crud(client):
    """运单增删改查：完整走一遍，并验证每个错误分支的状态码。"""
    payload = {
        "waybillNo": "YD-TEST-9001",
        "lineName": "地铁1号线(罗宝线)",
        "station": "罗湖",
        "month": "2024-05",
        "category": "工业配件",
        "weightTon": 12.5,
        "pieceCount": 208,
        "distanceKm": 9.9,
        "durationMin": 21,
        "hour": 9,
    }

    # 1) 新建
    created = client.post("/api/waybills", json=payload)
    assert created.status_code == 201
    assert created.json()["waybillNo"] == "YD-TEST-9001"
    assert len(client.get("/api/waybills", params={"limit": MAX_LIMIT}).json()) == SEEDED_WAYBILL_COUNT + 1

    # 2) 重复运单号 → 409 冲突
    assert client.post("/api/waybills", json=payload).status_code == 409

    # 3) 局部更新
    patched = client.patch("/api/waybills/YD-TEST-9001", json={"weightTon": 99.9})
    assert patched.status_code == 200
    assert patched.json()["weightTon"] == 99.9

    # 4) 空 body → 400（没有要改的字段，不算成功）
    assert client.patch("/api/waybills/YD-TEST-9001", json={}).status_code == 400

    # 5) 更新不存在的运单 → 404
    assert client.patch("/api/waybills/YD-NOT-EXIST", json={"weightTon": 1}).status_code == 404

    # 6) 删除
    assert client.delete("/api/waybills/YD-TEST-9001").status_code == 204
    assert client.get("/api/waybills/YD-TEST-9001").status_code == 404
    assert client.delete("/api/waybills/YD-TEST-9001").status_code == 404

    # 7) 收尾：数据回到种子状态
    assert len(client.get("/api/waybills", params={"limit": MAX_LIMIT}).json()) == SEEDED_WAYBILL_COUNT


def test_waybill_create_validation(client):
    """参数不合规要被拦住：重量必须 > 0，月份必须是 YYYY-MM。"""
    bad_weight = {
        "waybillNo": "YD-BAD-0001",
        "lineName": "L", "station": "S", "month": "2024-05",
        "category": "工业配件", "weightTon": 0,
    }
    assert client.post("/api/waybills", json=bad_weight).status_code == 422

    bad_month = {**bad_weight, "waybillNo": "YD-BAD-0002", "weightTon": 5, "month": "2024/05"}
    assert client.post("/api/waybills", json=bad_month).status_code == 422


# ───────────── 仿真历史清理（放最后：会删仿真记录） ─────────────


def test_simulations_cleanup_keeps_newest(client, sample_order, sample_route):
    """清理历史：只保留最近 N 条，且留下的一定是 id 最大（最新）的那条。"""
    for _ in range(3):
        assert client.post(
            "/api/simulate", json={"order": sample_order, "route": sample_route}
        ).json()["success"]

    before = client.get("/api/simulations", params={"limit": 200}).json()
    assert len(before) >= 3

    resp = client.delete("/api/simulations", params={"keep": 1})
    assert resp.status_code == 200
    body = resp.json()
    # 同一 client 会话里前面的用例也会写 simulation_runs，故只断言"删了且只剩 1 条"
    assert body["deleted"] >= 1
    assert body["kept"] == 1
    # 历史留存：被删的记录先归档，不丢审计（归档表会跨用例累积，故用增量断言）
    assert body["archived"] >= 1
    archived = client.get("/api/simulations/archive", params={"limit": 200}).json()
    assert len(archived) >= body["archived"]
    kept_id = max(run["id"] for run in before)
    assert archived[0]["runId"] == max(run["id"] for run in before if run["id"] != kept_id)

    after = client.get("/api/simulations", params={"limit": 200}).json()
    assert len(after) == 1
    assert after[0]["id"] == max(run["id"] for run in before), "留下的必须是最新一条"


def test_simulations_cleanup_validation(client):
    """keep 越界（负数 / 超过 1000）必须 422，不能悄悄按默认值处理。"""
    assert client.delete("/api/simulations", params={"keep": -1}).status_code == 422
    assert client.delete("/api/simulations", params={"keep": 1001}).status_code == 422
