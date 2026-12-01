# 算法回退标记：未知算法回落 baseline（有意容错），但必须通过 algorithmFallback 透出，
# 让调用方/审计能区分"指定算法"与"兜底"。这是 P2 评审发现的两全处置。
from app.services import simulation

ROUTE = {
    "originStationName": "牛湖", "destinationStationName": "公明广场",
    "totalDurationMin": 72, "totalStationCount": 27, "transferStations": ["松岗"],
    "segments": [
        {"lineName": "地铁4号线(龙华线)", "boardingStation": "牛湖", "alightingStation": "松岗",
         "stationCount": 20, "durationMin": 52, "direction": "福田口岸"},
        {"lineName": "地铁1号线(罗宝线)", "boardingStation": "松岗", "alightingStation": "公明广场",
         "stationCount": 7, "durationMin": 16, "direction": "罗湖"},
    ],
}
ORDER = {"cargoWeightKg": 1200, "cargoCount": 20, "startTime": "10:00"}


def test_unknown_algorithm_marks_fallback(client):
    """未知算法：仍成功（容错），但 algorithmFallback=True；审计 request_json 同步留痕。"""
    r = client.post("/api/simulate", json={"order": ORDER, "route": ROUTE, "algorithm": "no-such"})
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True
    assert body["algorithmFallback"] is True
    assert body["metrics"]["profit"] == 477.9  # 与基线逐位一致（回落实为 baseline）

    # 审计可溯源：回退事实写进了 request_json
    run = client.get("/api/simulations", params={"limit": 1}).json()[0]
    assert run["algorithmFallback"] is True


def test_known_algorithm_no_fallback_flag(client):
    """正常算法：algorithmFallback=False。"""
    for algo in ("baseline", "capacity-first"):
        r = client.post("/api/simulate", json={"order": ORDER, "route": ROUTE, "algorithm": algo})
        assert r.json()["algorithmFallback"] is False
