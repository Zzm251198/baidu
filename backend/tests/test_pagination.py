"""运单列表分页：offset + X-Total-Count（保持数组契约不变）。"""


def test_total_header_and_offset(client):
    total = client.get("/api/health").json()["waybills"]
    first = client.get("/api/waybills", params={"limit": 10})
    assert first.status_code == 200
    assert first.headers["x-total-count"] == str(total)
    assert len(first.json()) == 10

    second = client.get("/api/waybills", params={"limit": 10, "offset": 10})
    assert len(second.json()) == 10
    ids1 = {w["waybillNo"] for w in first.json()}
    ids2 = {w["waybillNo"] for w in second.json()}
    assert ids1.isdisjoint(ids2), "分页不能重复返回同一条"


def test_offset_beyond_end_returns_empty(client):
    resp = client.get("/api/waybills", params={"limit": 10, "offset": 999999})
    assert resp.status_code == 200 and resp.json() == []
