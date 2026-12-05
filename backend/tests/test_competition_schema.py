"""参赛版结构：客户 / 订单 / 轨迹 / 时刻表 / 版本 / 业务视图。"""

EXPECTED = {
    "waybills": 11810,
    "orders": 4000,
    "customers": 50,
    "tracks": 16000,
    "timetable": 64,
}


def test_customers(client):
    rows = client.get("/api/customers").json()
    assert len(rows) == EXPECTED["customers"]
    assert {r["kind"] for r in rows} <= {"电商", "制造", "冷链", "快递", "商超"}
    assert {r["creditLevel"] for r in rows} <= {"A", "B", "C"}
    assert all(r["monthlyTon"] >= 0 for r in rows)


def test_orders_pagination_and_filter(client):
    first = client.get("/api/orders", params={"limit": 10})
    assert first.status_code == 200
    assert first.headers["x-total-count"] == str(EXPECTED["orders"])
    assert len(first.json()) == 10

    second = client.get("/api/orders", params={"limit": 10, "offset": 10}).json()
    assert {o["orderNo"] for o in first.json()}.isdisjoint({o["orderNo"] for o in second})

    delivered = client.get("/api/orders", params={"status": "delivered", "limit": 5}).json()
    assert delivered and all(o["status"] == "delivered" for o in delivered)


def test_order_detail_has_waybills(client):
    order = client.get("/api/orders", params={"limit": 1}).json()[0]
    detail = client.get(f"/api/orders/{order['orderNo']}").json()
    assert detail["orderNo"] == order["orderNo"]
    assert detail["customerName"]
    assert len(detail["waybills"]) >= 1, "一单至少拆出一张运单"
    assert client.get("/api/orders/ORD-NOT-EXIST").status_code == 404


def test_waybill_tracks(client):
    from app import db

    # 轨迹只给"最近 4000 单"，直接从轨迹表取一张有轨迹的运单（不依赖订单顺序）
    with db.get_conn() as conn:
        waybill_no = conn.execute(
            "SELECT waybill_no FROM shipment_track ORDER BY id LIMIT 1"
        ).fetchone()["waybill_no"]
    body = client.get(f"/api/waybills/{waybill_no}/tracks").json()
    nodes = [t["node"] for t in body["tracks"]]
    assert nodes == ["pickup", "load", "arrive", "deliver"]
    assert len(body["tracks"]) == 4
    assert body["tracks"][0]["occurred_at"] <= body["tracks"][-1]["occurred_at"]
    assert client.get("/api/waybills/YD-NOT-EXIST/tracks").status_code == 404


def test_timetable(client):
    rows = client.get("/api/timetable").json()
    assert len(rows) == EXPECTED["timetable"]
    assert {r["direction"] for r in rows} == {"up", "down"}
    assert {r["period"] for r in rows} == {"peak", "offpeak"}
    assert all(r["headway_min"] > 0 and r["run_time_min"] > 0 for r in rows)


def test_views_and_version(client):
    from app import db

    with db.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) AS n FROM v_line_load").fetchone()["n"] == 16
        assert conn.execute("SELECT COUNT(*) AS n FROM v_hourly_trend").fetchone()["n"] > 0
        ver = conn.execute("SELECT version FROM schema_version").fetchone()["version"]
    assert ver == "2026-12-competition"


def test_month_check_and_status_check(client):
    """约束回归：非法月份 / 非法状态必须被 CHECK 拒绝。"""
    import sqlite3

    from app import db

    with db.get_conn() as conn:
        for sql in (
            "INSERT INTO waybills (id, waybill_no, line_name, station, month, category, weight_ton,"
            " piece_count, distance_km, duration_min, hour) VALUES ('x1','x1','地铁1号线(罗宝线)',"
            "'机场东','2026-13','电子产品',1,1,1,1,9)",
            "UPDATE waybills SET status='flying' WHERE waybill_no=(SELECT waybill_no FROM waybills LIMIT 1)",
        ):
            try:
                conn.execute(sql)
            except sqlite3.IntegrityError:
                continue
            raise AssertionError(f"约束未生效：{sql[:40]}")
