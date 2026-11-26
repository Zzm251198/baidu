"""运单状态机：受控流转 + append-only 流转表。"""


def _payload(**overrides):
    base = {
        "waybillNo": "YD-SM-01",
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


def test_new_waybill_starts_created(client):
    client.post("/api/waybills", json=_payload())
    body = client.get("/api/waybills/YD-SM-01/transitions").json()
    assert body["status"] == "created"
    assert body["transitions"] == []


def test_legal_chain_and_records(client):
    client.post("/api/waybills", json=_payload(waybillNo="YD-SM-02"))
    for nxt in ("allocated", "in_transit", "delivered"):
        assert client.post("/api/waybills/YD-SM-02/transition", json={"to": nxt}).status_code == 200
    body = client.get("/api/waybills/YD-SM-02/transitions").json()
    assert body["status"] == "delivered"
    assert [t["to"] for t in body["transitions"]] == ["delivered", "in_transit", "allocated"]


def test_illegal_transition_rejected(client):
    client.post("/api/waybills", json=_payload(waybillNo="YD-SM-03"))
    # 跳过 allocated 直接 in_transit
    resp = client.post("/api/waybills/YD-SM-03/transition", json={"to": "in_transit"})
    assert resp.status_code == 409
    assert "非法流转" in resp.json()["detail"]


def test_terminal_state_rejects_further_transitions(client):
    client.post("/api/waybills", json=_payload(waybillNo="YD-SM-04"))
    client.post("/api/waybills/YD-SM-04/transition", json={"to": "cancelled"})
    assert client.post("/api/waybills/YD-SM-04/transition", json={"to": "allocated"}).status_code == 409
