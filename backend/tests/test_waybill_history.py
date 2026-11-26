"""运单历史留存：增/改/删都留全量快照，删除后仍可追溯。"""


def _payload(**overrides):
    base = {
        "waybillNo": "YD-HIST-01",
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


def test_history_records_create_update_delete(client):
    client.post("/api/waybills", json=_payload())
    client.patch("/api/waybills/YD-HIST-01", json={"weightTon": 2.5})
    client.delete("/api/waybills/YD-HIST-01")

    history = client.get("/api/waybills/YD-HIST-01/history").json()
    actions = [item["action"] for item in history]  # 倒序：delete, update, create
    assert actions == ["delete", "update", "create"]

    created = history[2]
    assert created["before"] is None and created["after"]["weight_ton"] == 1.0

    updated = history[1]
    assert updated["before"]["weight_ton"] == 1.0
    assert updated["after"]["weight_ton"] == 2.5

    deleted = history[0]
    assert deleted["after"] is None
    assert deleted["before"]["waybill_no"] == "YD-HIST-01"


def test_history_survives_row_deletion(client):
    client.post("/api/waybills", json=_payload(waybillNo="YD-HIST-02"))
    client.delete("/api/waybills/YD-HIST-02")

    # 行已删除，但历史还在
    assert client.get("/api/waybills/YD-HIST-02").status_code == 404
    assert len(client.get("/api/waybills/YD-HIST-02/history").json()) == 2


def test_history_empty_for_unknown_waybill(client):
    assert client.get("/api/waybills/YD-NOT-EXIST/history").json() == []
