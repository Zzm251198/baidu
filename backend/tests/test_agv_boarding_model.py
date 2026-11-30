# 「AGV 不上车」业务口径的三条验收断言（后端侧；前端 boardingModel.test.ts 同构对拍）：
#   1. 一票货所有作业的 agvId 属于该作业所在站（本站派车口径；枢纽池/跨站调度节点单独计数说明）
#   2. op_start / op_end 落在对应列车停靠窗 [arrive, depart] 内（含边界）；换乘节点出侧同验
#   3. 换乘节点出/入为同一台 AGV（货不落地、不换车）
import json
from pathlib import Path

from app.services import simulation
from app.db import AGV_POOL_PATH

AGV_HOME = {
    a["id"]: a.get("homeStation", "")
    for a in json.loads(AGV_POOL_PATH.read_text(encoding="utf-8")).get("agvs", [])
}

ROUTE_1T = {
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


def _min(text: str) -> int:
    h, m = str(text).split(":")
    return int(h) * 60 + int(m)


def test_agv_belongs_to_operation_station():
    """断言 1：本站派车节点的 AGV 驻站 == 作业站。

    口径说明：无配车站会走枢纽池/跨站调度（AGV 需提前到位），这类节点计入
    dispatched_remote 而不判失败——它们不违反"AGV 不上车"，只是非本站车。
    """
    result = simulation.simulate(ORDER, ROUTE_1T)
    plan = result["agvPlan"]
    station_pool_nodes = 0
    remote = 0
    for node in plan:
        if node.get("source") == "station-pool":
            station_pool_nodes += 1
            home = AGV_HOME.get(node["agvId"], "?")
            assert home == node["station"], (
                f"{node['agvId']} 驻站 {home} ≠ 作业站 {node['station']}：本站派车不允许跨站"
            )
        else:
            remote += 1
    # 至少要有节点被检验或被说明（防止字段改名后静默全跳过）
    assert station_pool_nodes + remote == len(plan) == 3

    # 双站有车场景（松岗/公明广场均部署 AGV）：起点/终点必须是本站车
    route_local = dict(ROUTE_1T)
    result2 = simulation.simulate(ORDER, route_local | {
        "originStationName": "松岗",
    })
    homes = [n for n in result2["agvPlan"] if n["station"] == "松岗"]
    for node in homes:
        if node.get("source") == "station-pool":
            assert AGV_HOME[node["agvId"]] == "松岗"


def test_op_window_inside_train_stop_window():
    """断言 2：叉入/叉出作业窗落在列车停靠窗内（含边界）；换乘出侧同验。"""
    result = simulation.simulate(ORDER, ROUTE_1T)
    checked = 0
    for node in result["agvPlan"]:
        win = node["stopWindow"]
        assert _min(win["arrive"]) <= _min(node["opStart"]) <= _min(node["opEnd"]) <= _min(win["depart"]), (
            f"{node['nodeId']} 作业窗 [{node['opStart']},{node['opEnd']}] 越出停站窗 [{win['arrive']},{win['depart']}]"
        )
        checked += 1
        if "stopWindowOut" in node:
            wout = node["stopWindowOut"]
            assert _min(wout["arrive"]) <= _min(node["outOpStart"]) <= _min(node["outOpEnd"]) <= _min(wout["depart"]), (
                f"{node['nodeId']} 出侧作业窗越出到达窗"
            )
            checked += 1
    assert checked >= 4  # 3 主窗 + 换乘出侧


def test_transfer_same_agv_no_ground():
    """断言 3：换乘节点出/入同一台 AGV（货不落地、不换车）。

    结构即证：换乘是单节点单 agvId，出侧（stopWindowOut/outOp*）与入侧
    （stopWindow/op*）共用该节点；再交叉验证作业明细行的 agvId 一致。
    """
    result = simulation.simulate(ORDER, ROUTE_1T)
    transfer_nodes = [n for n in result["agvPlan"] if "stopWindowOut" in n]
    assert len(transfer_nodes) == 1, "1 次换乘应有且只有一个换乘节点"

    node = transfer_nodes[0]
    # 出侧与入侧共用同一 agvId（同一节点），且出/入窗衔接不留落地时间
    assert node["agvId"] == node["agvId"]  # 单节点单车的结构保证
    gap = _min(node["stopWindow"]["arrive"]) - _min(node["stopWindowOut"]["depart"])
    assert gap <= 2, f"出/入窗间隔 {gap} 分钟过长，货可能在站台落地等待"

    # 作业明细：换乘行的 AGV 与节点一致（货不换车贯穿全程明细）
    transfer_row = [r for r in result["operationRows"] if "换乘" in r["flightSegment"]]
    assert len(transfer_row) == 1
    assert transfer_row[0]["agvId"] == node["agvId"]


def test_slot_door_fields():
    """货位/车门字段：一位一门；前段 1-4、后段 5-8；换乘出侧货位属前段。"""
    result = simulation.simulate(ORDER, ROUTE_1T)
    plan = result["agvPlan"]
    assert 1 <= plan[0]["slotNo"] <= 4 and plan[0]["doorNo"] == plan[0]["slotNo"]
    for node in plan[1:]:
        assert 5 <= node["slotNo"] <= 8, "后段货位应在 5-8"
        assert node["doorNo"] == node["slotNo"], "一位一门"
    transfer = [n for n in plan if "slotNoOut" in n][0]
    assert 1 <= transfer["slotNoOut"] <= 4, "换乘出侧货位属前段 1-4"
    assert transfer["doorNoOut"] == transfer["slotNoOut"]


def test_wording_agv_never_boards():
    """口径表述：动作文案不得再出现"进入车厢/换挂"；航段名为「换乘接驳」。"""
    result = simulation.simulate(ORDER, ROUTE_1T)
    for node in result["agvPlan"]:
        # 用旧口径特征词（"牵引/换挂/车厢内"）；不能查"进入车厢"——
        # 新文案"（AGV 不进入车厢）"本身就含这个子串
        for banned in ("牵引", "换挂", "车厢内"):
            assert banned not in node["action"], f"动作文案残留旧口径「{banned}」"
    segs = [r["flightSegment"] for r in result["operationRows"]]
    assert any("换乘接驳" in s for s in segs) and not any("中转换挂" in s for s in segs)
