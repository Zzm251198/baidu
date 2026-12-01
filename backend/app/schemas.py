"""API 请求/响应模型（字段名与前端 src/data/types.ts 对齐）。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class LineOut(BaseModel):
    name: str
    stations: list[str]


class WaybillOut(BaseModel):
    id: str
    waybillNo: str
    lineName: str
    station: str
    month: str
    category: str
    weightTon: float
    pieceCount: int
    distanceKm: float
    durationMin: int
    hour: int
    # 数据集接收打上的时间戳（种子数据为 None）
    businessDate: str | None = None
    ingestedAt: str | None = None


class WaybillCreate(BaseModel):
    waybillNo: str = Field(min_length=4, max_length=32)
    lineName: str
    station: str
    month: str = Field(pattern=r"^\d{4}-\d{2}$")
    category: str
    weightTon: float = Field(gt=0, le=500)
    pieceCount: int = Field(default=1, ge=1)
    distanceKm: float = Field(default=10, ge=0, le=200)
    durationMin: int = Field(default=20, ge=1, le=600)
    hour: int = Field(default=10, ge=0, le=23)


class WaybillUpdate(BaseModel):
    station: str | None = None
    month: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}$")
    category: str | None = None
    weightTon: float | None = Field(default=None, gt=0, le=500)
    pieceCount: int | None = Field(default=None, ge=1)
    distanceKm: float | None = Field(default=None, ge=0, le=200)
    durationMin: int | None = Field(default=None, ge=1, le=600)
    hour: int | None = Field(default=None, ge=0, le=23)


class AlertOut(BaseModel):
    id: int
    time: str
    type: Literal["error", "warning", "info", "success"]
    message: str
    station: str | None = None


class BatterySlice(BaseModel):
    name: str
    value: int
    color: str
    glow: str


class FleetOut(BaseModel):
    total: int
    active: int
    idle: int
    lowBattery: int
    charging: int
    battery: list[BatterySlice]


class AgvVehicleOut(BaseModel):
    """逐车明细：监控页站点弹窗"该站小车"分区与未来真实车队数据接入共用。"""
    id: str
    homeStation: str
    status: str
    battery: int
    capacityKg: int


class IngestRow(BaseModel):
    """数据集行：字段按 dataset 类型在端点内校验（这里保持宽松以便接收异构源）。"""
    model_config = {"extra": "allow"}


class IngestRequest(BaseModel):
    """数据集接收：随时可调，按 dataset + business_date 幂等处理。"""
    dataset: str = Field(pattern="^(waybills|fleet|alerts)$")
    businessDate: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    source: str = "manual"
    rows: list[IngestRow]


class IngestOut(BaseModel):
    ingestId: int
    dataset: str
    businessDate: str
    received: int
    inserted: int
    skipped: int
    note: str


class FleetVehiclesOut(BaseModel):
    """车队逐车明细（数据接入窗口）：现阶段从 agv_pool.json 供数，
    未来接真实小车数据时保持接口不变、替换数据源即可。"""
    count: int
    agvs: list[AgvVehicleOut]


class CostRequest(BaseModel):
    """成本测算入参，供后续接优化算法时复用同一套口径。"""

    stationCount: int = Field(ge=0, le=80)
    durationMin: int = Field(ge=0, le=600)
    transferCount: int = Field(default=0, ge=0, le=10)
    cargoWeightKg: float = Field(default=0, ge=0, le=100000)
    cargoCount: int = Field(default=1, ge=1, le=10000)
    agvNodeCount: int = Field(default=1, ge=1, le=50)


class CostBreakdown(BaseModel):
    revenue: float
    totalCost: float
    profit: float
    carbonSavedKg: float
    capacityUtilization: float
    agvOperationSeconds: int


# ── 仿真下沉 ──────────────────────────────────────────────


class RouteSegmentIn(BaseModel):
    lineName: str = ""
    boardingStation: str = ""
    alightingStation: str = ""
    stationCount: int = Field(default=0, ge=0, le=80)
    durationMin: int = Field(default=0, ge=0, le=600)
    direction: str = ""


class RouteIn(BaseModel):
    originStationName: str = ""
    destinationStationName: str = ""
    totalDurationMin: int = Field(default=0, ge=0, le=1440)
    totalStationCount: int = Field(default=0, ge=0, le=200)
    transferStations: list[str] = Field(default_factory=list)
    segments: list[RouteSegmentIn] = Field(default_factory=list)


class OrderIn(BaseModel):
    startStationName: str = ""
    endStationName: str = ""
    startLineName: str = ""
    endLineName: str = ""
    cargoWeightKg: float = Field(default=0, ge=0, le=100000)
    cargoCount: int = Field(default=1, ge=1, le=10000)
    startTime: str = Field(default="10:00", pattern=r"^\d{1,2}:\d{2}$")


class SimulateRequest(BaseModel):
    order: OrderIn
    route: RouteIn
    # 调度算法开关（算法插点）：baseline=就近匹配（默认），capacity-first=大运力优先。
    # 未知值回落 baseline——开关写错不能让仿真挂掉。
    algorithm: str = "baseline"
    # 路径策略（插点 A）：smart=百度实时路径；balanced/fewer/faster=本地引擎三种倾向。
    # 只是记录用（路由结果由调用方给定），但审计要能归因"这条是怎么跑出来的"。
    routeStrategy: str = "smart"


class SimulationRunOut(BaseModel):
    algorithmFallback: bool = False
    id: int
    createdAt: str
    origin: str
    destination: str
    stationCount: int
    durationMin: int
    transferCount: int
    revenue: float
    totalCost: float
    profit: float
    # 审计归因：这一条是哪种派车算法 + 哪条路径策略跑出来的
    algorithm: str = "baseline"
    routeStrategy: str = "smart"
