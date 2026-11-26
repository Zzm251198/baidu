"""入库校验：线路/站点必须存在于主数据（外键的应用层前置）。

2026-11 背景：库里曾出现一条"线路名是旧口径、站点不存在"的运单（YD-WMS-1127-01），
因为当时没有任何校验。现在有两道防线：
  1. waybills.line_name → lines(name)、waybills.station → station(name) 外键
  2. 写接口先校验并返回 422（比 SQLite 的 "FOREIGN KEY constraint failed" 更可读）
"""


def _payload(**overrides):
    base = {
        "waybillNo": "YD-VALID-01",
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


def test_create_rejects_unknown_line(client):
    resp = client.post("/api/waybills", json=_payload(lineName="地铁11号线(机场线)", station="机场"))
    assert resp.status_code == 422
    assert "线路不存在" in resp.json()["detail"]


def test_create_rejects_station_not_on_line(client):
    # 深圳机场在 11 号线，不在 6 号线
    resp = client.post("/api/waybills", json=_payload(lineName="地铁6号线", station="深圳机场"))
    assert resp.status_code == 422
    assert "不属于线路" in resp.json()["detail"]


def test_create_accepts_valid_pair_and_persists(client):
    resp = client.post("/api/waybills", json=_payload(waybillNo="YD-VALID-02"))
    assert resp.status_code == 201
    assert client.get("/api/waybills/YD-VALID-02").json()["station"] == "松岗"


def test_patch_rejects_invalid_station(client):
    client.post("/api/waybills", json=_payload(waybillNo="YD-VALID-03"))
    resp = client.patch("/api/waybills/YD-VALID-03", json={"station": "不存在的站"})
    assert resp.status_code == 422


def test_ingest_skips_rows_failing_validation(client):
    before = client.get("/api/health").json()["waybills"]
    resp = client.post(
        "/api/ingest/dataset",
        json={
            "dataset": "waybills",
            "businessDate": "2026-11-30",
            "source": "wms",
            "rows": [
                _payload(waybillNo="YD-ING-BAD", lineName="地铁11号线(机场线)", station="机场"),
                _payload(waybillNo="YD-ING-GOOD"),
            ],
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["inserted"] == 1
    assert body["skipped"] == 1
    assert "校验不通过" in body["note"]
    assert client.get("/api/health").json()["waybills"] == before + 1
