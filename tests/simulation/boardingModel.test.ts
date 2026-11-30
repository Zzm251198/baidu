// 「AGV 不上车」口径对拍（前端引擎侧；backend/tests/test_agv_boarding_model.py 同构）：
//   1. 本站派车节点的 AGV 驻站 == 作业站（枢纽池/跨站节点计数说明）
//   2. opStart/opEnd ⊆ 列车停靠窗 [arrive, depart]（含边界）；换乘出侧同验
//   3. 换乘节点出/入同一台 AGV（货不落地）
//   4. 货位/车门：一位一门，前段 1-4、后段 5-8
//   5. 文案无旧口径残留（牵引/换挂/车厢内）
import { beforeAll, describe, expect, it } from 'vitest';
import { setSimulationConfigs, simulateOrder } from '../../src/simulation/simulationEngine.js';
import agvPoolJson from '../../public/data/agv_pool.json';
import trainScheduleConfig from '../../public/data/train_schedule_config.json';
import costConfig from '../../public/data/cost_config.json';
import capacityConfig from '../../public/data/capacity_config.json';
import operationConfig from '../../public/data/operation_config.json';

const ORDER = { cargoWeightKg: 1200, cargoCount: 20, startTime: '10:00' };
const makeRoute = () => ({
    originStationName: '牛湖',
    destinationStationName: '公明广场',
    totalDurationMin: 72,
    totalStationCount: 27,
    transferStations: ['松岗'],
    segments: [
        { lineName: '地铁4号线(龙华线)', boardingStation: '牛湖', alightingStation: '松岗', stationCount: 20, durationMin: 52, direction: '福田口岸' },
        { lineName: '地铁1号线(罗宝线)', boardingStation: '松岗', alightingStation: '公明广场', stationCount: 7, durationMin: 16, direction: '罗湖' }
    ]
});

const AGV_HOME = new Map<string, string>(
    ((agvPoolJson as any).agvs as Array<{ id: string; homeStation: string }>).map((a) => [a.id, a.homeStation])
);
const toMin = (t: string) => {
    const [h = 0, m = 0] = String(t).split(':').map((x) => Number.parseInt(x, 10) || 0);
    return h * 60 + m;
};

describe('AGV 不上车：业务口径（前端引擎，与后端对拍）', () => {
    beforeAll(() => {
        setSimulationConfigs({
            agvPool: agvPoolJson,
            trainSchedule: trainScheduleConfig,
            cost: costConfig,
            capacity: capacityConfig,
            operation: operationConfig
        });
    });

    const result = simulateOrder(ORDER, makeRoute());
    const plan = result.agvPlan;

    it('本站派车节点的 AGV 驻站 == 作业站（跨站/枢纽池节点如实计数）', () => {
        let stationPool = 0;
        let remote = 0;
        for (const node of plan) {
            if (node.source === 'station-pool') {
                stationPool += 1;
                expect(AGV_HOME.get(node.agvId)).toBe(node.station);
            } else {
                remote += 1;
            }
        }
        expect(stationPool + remote).toBe(3);
    });

    it('叉入/叉出作业窗落在列车停靠窗内（含边界）；换乘出侧同验', () => {
        let checked = 0;
        for (const node of plan) {
            const win = node.stopWindow;
            expect(toMin(win.arrive)).toBeLessThanOrEqual(toMin(node.opStart));
            expect(toMin(node.opEnd)).toBeLessThanOrEqual(toMin(win.depart));
            expect(toMin(node.opStart)).toBeLessThanOrEqual(toMin(node.opEnd));
            checked += 1;
            if (node.stopWindowOut) {
                const wout = node.stopWindowOut;
                expect(toMin(wout.arrive)).toBeLessThanOrEqual(toMin(node.outOpStart));
                expect(toMin(node.outOpEnd)).toBeLessThanOrEqual(toMin(wout.depart));
                checked += 1;
            }
        }
        expect(checked).toBeGreaterThanOrEqual(4); // 3 主窗 + 换乘出侧
    });

    it('换乘节点出/入同一台 AGV（货不落地、不换车）', () => {
        const transfers = plan.filter((n: any) => n.stopWindowOut);
        expect(transfers).toHaveLength(1);
        const node = transfers[0];
        // 出/入窗衔接紧凑（≤2 分钟），货在站台不落地等待
        const gap = toMin(node.stopWindow.arrive) - toMin(node.stopWindowOut.depart);
        expect(gap).toBeLessThanOrEqual(2);
        // 作业明细行与节点同车（货不换车贯穿全程）
        const row = result.operationRows.find((r: any) => r.flightSegment.includes('换乘接驳'));
        expect(row?.agvId).toBe(node.agvId);
    });

    it('货位/车门：一位一门；前段 1-4、后段 5-8；换乘出侧属前段', () => {
        expect(plan[0].slotNo).toBeGreaterThanOrEqual(1);
        expect(plan[0].slotNo).toBeLessThanOrEqual(4);
        expect(plan[0].doorNo).toBe(plan[0].slotNo);
        for (const node of plan.slice(1)) {
            expect(node.slotNo).toBeGreaterThanOrEqual(5);
            expect(node.slotNo).toBeLessThanOrEqual(8);
            expect(node.doorNo).toBe(node.slotNo);
        }
        const transfer = plan.find((n: any) => n.slotNoOut)!;
        expect(transfer.slotNoOut).toBeGreaterThanOrEqual(1);
        expect(transfer.slotNoOut).toBeLessThanOrEqual(4);
        expect(transfer.doorNoOut).toBe(transfer.slotNoOut);
    });

    it('文案无旧口径残留（牵引/换挂/车厢内），航段名为「换乘接驳」', () => {
        for (const node of plan) {
            for (const banned of ['牵引', '换挂', '车厢内']) {
                expect(node.action).not.toContain(banned);
            }
        }
        const segs = result.operationRows.map((r: any) => r.flightSegment);
        expect(segs.some((s: string) => s.includes('换乘接驳'))).toBe(true);
        expect(segs.some((s: string) => s.includes('中转换挂'))).toBe(false);
    });
});
