"""软删除：行保留、列表默认过滤、历史可追溯、运单号可复用。"""


def _payload(**overrides):
    base = {
        "waybillNo": "YD-SOFT-01",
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


def test_soft_delete_hides_row_but_keeps_history(client):
    before = client.get("/api/health").json()["waybills"]
    client.post("/api/waybills", json=_payload())
    client.delete("/api/waybills/YD-SOFT-01")

    # 行不可见、计数回落
    assert client.get("/api/waybills/YD-SOFT-01").status_code == 404
    assert client.get("/api/health").json()["waybills"] == before
    assert all(w["waybillNo"] != "YD-SOFT-01" for w in client.get("/api/waybills", params={"limit": 5000}).json())

    # 但历史还在（create + delete）
    actions = [h["action"] for h in client.get("/api/waybills/YD-SOFT-01/history").json()]
    assert actions == ["delete", "create"]


def test_recreate_same_number_after_soft_delete(client):
    client.post("/api/waybills", json=_payload(waybillNo="YD-SOFT-02"))
    client.delete("/api/waybills/YD-SOFT-02")
    # 复用同一运单号：复活该行而不是 409
    resp = client.post("/api/waybills", json=_payload(waybillNo="YD-SOFT-02", weightTon=3.3))
    assert resp.status_code == 201
    assert client.get("/api/waybills/YD-SOFT-02").json()["weightTon"] == 3.3
