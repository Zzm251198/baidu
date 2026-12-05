"""三个缺陷的回归测试（2026-11 修复）：

1. 复活运单后状态必须重置为 created（否则被旧终态卡死）
2. ingest 能复活已软删的同号运单（与 POST 行为一致）
3. v_fleet_current 用本地时间判定生效日（否则 UTC+8 每天 0-8 点差一天）
"""

import sqlite3

from app import db


def _payload(**overrides):
    base = {
        "waybillNo": "YD-FIX-01",
        "lineName": "地铁6号线",
        "station": "松岗",
        "month": "2026-11",
        "category": "电子产品",
        "weightTon": 1.0,
        "pieceCount": 1,
        "distanceKm": 1.0,
        "durationMin": 1,
        "hour": 9,
    }
    base.update(overrides)
    return base


def test_revive_resets_status_to_created(client):
    client.post("/api/waybills", json=_payload())
    assert client.post("/api/waybills/YD-FIX-01/transition", json={"to": "allocated"}).status_code == 200
    client.delete("/api/waybills/YD-FIX-01")

    # 同号重建 = 新的一单，必须回到 created
    client.post("/api/waybills", json=_payload(weightTon=2.0))
    body = client.get("/api/waybills/YD-FIX-01/transitions").json()
    assert body["status"] == "created"


def test_ingest_revives_soft_deleted_waybill(client):
    client.post("/api/waybills", json=_payload(waybillNo="YD-FIX-02"))
    client.delete("/api/waybills/YD-FIX-02")
    assert client.get("/api/waybills/YD-FIX-02").status_code == 404

    resp = client.post(
        "/api/ingest/dataset",
        json={
            "dataset": "waybills",
            "businessDate": "2026-11-30",
            "source": "wms",
            "rows": [_payload(waybillNo="YD-FIX-02", weightTon=3.3)],
        },
    )
    assert resp.status_code == 201
    assert resp.json()["inserted"] == 1 and resp.json()["skipped"] == 0

    revived = client.get("/api/waybills/YD-FIX-02").json()
    assert revived["weightTon"] == 3.3
    assert client.get("/api/waybills/YD-FIX-02/transitions").json()["status"] == "created"


def test_fleet_view_uses_local_time():
    with db.get_conn() as conn:
        sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='view' AND name='v_fleet_current'"
        ).fetchone()["sql"]
    assert "localtime" in sql, "快照生效判定必须用本地日期，避免 UTC 差一天"


def test_force_reseed_works_and_keeps_baseline(tmp_path, monkeypatch):
    """回归：init_db(force=True) 曾因"先删父表"触发外键失败——必须能正常重灌。"""
    from app import db as db_module

    monkeypatch.setattr(db_module, "DB_PATH", tmp_path / "reseed.db")
    db_module.init_db()
    first = db_module.get_conn_count() if hasattr(db_module, "get_conn_count") else None
    with db_module.get_conn() as conn:
        before = conn.execute("SELECT COUNT(*) AS n FROM waybills").fetchone()["n"]

    db_module.init_db(force=True)  # 修复前这里抛 IntegrityError: FOREIGN KEY constraint failed
    with db_module.get_conn() as conn:
        after = conn.execute("SELECT COUNT(*) AS n FROM waybills").fetchone()["n"]
    assert before == after == 11810


def test_chinese_fleet_view_is_valid(client):
    """回归：中文视图曾指向不存在的表（no such table），现在必须指向 fleet_snapshots。"""
    with db.get_conn() as conn:
        row = conn.execute('SELECT * FROM "车队当前视图"').fetchone()
    assert row["在线总数"] == 250
    assert row["在运台数"] == 192
    assert row["待命台数"] == 33
