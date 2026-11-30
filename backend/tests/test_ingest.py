# 数据集接收接口测试：随时接收 / 幂等 / 历史保留（SCD-2）三条主线。
# client 用 conftest 的 session 级隔离版（临时库）——千万别在文件里再定义本地 client，
# 那会覆盖隔离夹具、把测试数据写进真实 cargo.db（踩过：车队快照被封版成测试值）。
from fastapi.testclient import TestClient


def test_ingest_waybills_append_only(client):
    """运单数据集：新单入库并打时间戳；重复运单号跳过（只增不覆盖）。"""
    rows = [
        {"waybillNo": "YD-INGEST-01", "lineName": "地铁1号线(罗宝线)", "station": "机场东",
         "month": "2024-06", "category": "医疗物资", "weightTon": 20.5, "pieceCount": 300,
         "distanceKm": 8.8, "durationMin": 19, "hour": 10},
        {"waybillNo": "YD-INGEST-02", "lineName": "地铁5号线(环中线)", "station": "布吉",
         "month": "2024-06", "category": "生鲜食品", "weightTon": 15.0},
    ]
    r = client.post("/api/ingest/dataset", json={
        "dataset": "waybills", "businessDate": "2026-11-27", "source": "wms", "rows": rows})
    assert r.status_code == 201
    body = r.json()
    assert body["inserted"] == 2 and body["skipped"] == 0

    # 原始层已留存
    # 不硬编码 id：库里可能已有其它用例的 ingest 记录，取最近一条（即本次批次）
    ingest_id = client.get("/api/ingest").json()[0]["id"]
    raw = client.get(f"/api/ingest/{ingest_id}").json()
    assert raw["dataset"] == "waybills" and raw["rowCount"] == 2
    assert raw["rows"][0]["waybillNo"] == "YD-INGEST-01"

    # 新单可查，且带 business_date
    detail = client.get("/api/waybills/YD-INGEST-01").json()
    assert detail["businessDate"] == "2026-11-27"

    # 幂等：同数据再推一遍 → 全部跳过
    r2 = client.post("/api/ingest/dataset", json={
        "dataset": "waybills", "businessDate": "2026-11-27", "source": "wms", "rows": rows})
    assert r2.json()["inserted"] == 0 and r2.json()["skipped"] == 2


def test_ingest_fleet_scd2_history_preserved(client):
    """车队数据集：SCD-2 快照——旧行封版、新行为当前、历史全保留。

    日期用"今天"相对推算（昨天/今天/明天），否则测试会随日历漂移：
    2026-11-30 就因此挂过一次（断言写死 11-27/28 的"当天"语义）。
    """
    from datetime import date, timedelta

    today = date.today()
    yesterday = (today - timedelta(days=1)).isoformat()
    tomorrow = (today + timedelta(days=1)).isoformat()

    snap1 = {"total": 248, "active": 190, "idle": 33, "lowBattery": 20, "charging": 25}
    snap2 = {"total": 252, "active": 200, "idle": 27, "lowBattery": 18, "charging": 25}
    snap3_future = {"total": 260, "active": 210, "idle": 25, "lowBattery": 15, "charging": 25}

    r1 = client.post("/api/ingest/dataset", json={
        "dataset": "fleet", "businessDate": yesterday, "rows": [snap1]})
    assert r1.status_code == 201
    r2 = client.post("/api/ingest/dataset", json={
        "dataset": "fleet", "businessDate": today.isoformat(), "rows": [snap2]})
    assert r2.status_code == 201
    # 未来生效的快照不改变"当前"（v_fleet_current 要求 valid_from <= 今天）
    r3 = client.post("/api/ingest/dataset", json={
        "dataset": "fleet", "businessDate": tomorrow, "rows": [snap3_future]})
    assert r3.status_code == 201

    fleet = client.get("/api/fleet").json()
    assert fleet["total"] == 252 and fleet["active"] == 200, "当前 = 今天的快照；明天的不得篡改当前"

    # 历史保留：昨天的旧快照封版在库，未来快照也在库但不是当前
    history = client.get("/api/fleet/history").json()
    sealed = [h for h in history if h["validTo"] != "当前"]
    assert any(h["total"] == 248 and h["active"] == 190 for h in sealed), "旧快照必须还在"
    assert any(h["total"] == 260 for h in history), "未来快照已入库待生效"


def test_ingest_alerts_append(client):
    """告警数据集：事件追加，缺 message 的行跳过。"""
    r = client.post("/api/ingest/dataset", json={
        "dataset": "alerts", "businessDate": "2026-11-27",
        "rows": [
            {"time": "14:00:01", "type": "warning", "message": "外部系统：3号线延误 5 分钟", "station": "布吉"},
            {"type": "info"},  # 缺 message → 跳过
        ]})
    body = r.json()
    assert body["inserted"] == 1 and body["skipped"] == 1
    alerts = client.get("/api/alerts").json()
    assert any("外部系统：3号线延误" in a["message"] for a in alerts)


def test_ingest_validation(client):
    """非法 dataset / 日期格式 → 422；fleet 缺字段 → 422。"""
    assert client.post("/api/ingest/dataset", json={
        "dataset": "unknown", "businessDate": "2026-11-27", "rows": []}).status_code == 422
    assert client.post("/api/ingest/dataset", json={
        "dataset": "waybills", "businessDate": "not-a-date", "rows": []}).status_code == 422
    assert client.post("/api/ingest/dataset", json={
        "dataset": "fleet", "businessDate": "2026-11-27",
        "rows": [{"total": 1}]}).status_code == 422


def test_ingest_history_endpoint(client):
    """摄取历史列表：按时间倒序、含元信息。"""
    r = client.get("/api/ingest?limit=10")
    assert r.status_code == 200
    items = r.json()
    assert len(items) >= 1
    assert {"id", "receivedAt", "dataset", "businessDate", "source", "rowCount"} <= set(items[0].keys())
