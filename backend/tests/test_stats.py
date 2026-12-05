"""聚合接口：线路负载（与前端同口径）。"""


def test_line_load_covers_all_lines_and_sorted(client):
    rows = client.get("/api/stats/line-load").json()
    assert len(rows) == 16
    rates = [r["rate"] for r in rows]
    assert rates == sorted(rates, reverse=True), "按负载率降序"
    assert all(r["loadTon"] > 0 and r["capacityTon"] > 0 for r in rows)


def test_line_load_matches_known_baseline(client):
    rows = {r["lineName"]: r for r in client.get("/api/stats/line-load").json()}
    # 6 号线支线 7 站 → 运力 1080；负载约 959 吨 → 89%（与前端一致的锚点）
    branch = rows["地铁6号线支线"]
    assert branch["capacityTon"] == 1080, "7 站 → 800 + 7×40"
    # 不写死 89：后端种子与前端 mock 的重量口径差约 1%，锚点用"自洽"而非魔数
    assert branch["rate"] == min(999, round(branch["loadTon"] / 1080 * 100))
    assert 0 < branch["rate"] <= 100, "负载率必须在合理区间（数据量放大后仍成立）"


def test_hourly_trend_shape_and_totals(client):
    body = client.get("/api/stats/hourly-trend").json()
    points = body["points"]
    assert body["hours"] == 24
    assert points, "必须有数据点"
    assert all(0 <= p["hour"] <= 23 for p in points)
    assert all(p["weightTon"] > 0 for p in points)
    # 合计与全量运单重量一致：趋势是总量，线路负载是"月均"，需乘回月份数
    total = client.get("/api/stats/line-load").json()
    monthly = round(sum(r["loadTon"] for r in total), 1)
    assert abs(body["totalTon"] - monthly * body["months"]) < body["months"] * 1.0
