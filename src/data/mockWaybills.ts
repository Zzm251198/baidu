// 演示用运单数据集（确定性生成）
//
// 设计原则：
// 1. 数据完全由「线网 + 固定种子」推导，同一份线网永远得到同一份数据 —— 演示可复现；
// 2. 不写死任何线路/站点，线路与站点来自百度地铁库返回的真实深圳线网；
// 3. 领域模型统一放在 ./types，这里只负责生成，接后端时整块替换为接口实现。

import type { DataFilters, LineInfo, Waybill } from './types';

export type { DataFilters, LineInfo, Waybill };

// 与后端 db.py 的 MONTHS 保持同源（12 个月 × 每格 8 单 ≈ 1.18 万单）
export const MONTHS = [
  '2025-12', '2025-11', '2025-10', '2025-09', '2025-08', '2025-07',
  '2025-06', '2025-05', '2025-04', '2025-03', '2025-02', '2025-01'
] as const;

export const CATEGORIES = ['电子产品', '生鲜食品', '日用百货', '工业配件', '医疗物资'] as const;

// 品类五色：白主题导视系（绿/青/蓝/黄/红，相邻可辨）。
// 旧版双青色（#06b6d4/#22d3ee）在白底上几乎无法区分，已弃用。
// 语义呼应：医疗物资=红（应急）、工业配件=安全黄。
export const CATEGORY_COLORS: Record<string, string> = {
  电子产品: '#00A862',
  生鲜食品: '#14B8A6',
  日用百货: '#2563EB',
  工业配件: '#F0A500',
  医疗物资: '#E11D48'
};

/** 每条线路最多取样的站数 */
const STATIONS_PER_LINE = 8;
/** 每个（线路, 站, 月）的运单数：与后端 WAYBILLS_PER_CELL 一致 */
const WAYBILLS_PER_CELL = 8;

function hashString(value: string): number {
  let hash = 2166136261;
  for (let i = 0; i < value.length; i += 1) {
    hash ^= value.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  return hash >>> 0;
}

/** mulberry32：小而稳定的可复现伪随机 */
function createRandom(seed: number): () => number {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = state;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export function buildWaybills(lines: LineInfo[]): Waybill[] {
  const waybills: Waybill[] = [];

  lines.forEach((line, lineIndex) => {
    const stations = line.stations.slice(0, STATIONS_PER_LINE);
    if (stations.length === 0) return;

    stations.forEach((station, stationIndex) => {
      MONTHS.forEach((month, monthIndex) => {
        for (let seq = 0; seq < WAYBILLS_PER_CELL; seq += 1) {
        const seed = hashString(`${line.name}|${station}|${month}|${seq}`);
        const random = createRandom(seed);

        const category = CATEGORIES[(lineIndex + stationIndex + seq) % CATEGORIES.length];
        const weightTon = Number((2 + random() * 10).toFixed(1));
        const distanceKm = Number((4 + random() * 26).toFixed(1));
        // 平均旅速 28~42 km/h，叠加站停时间
        const avgSpeed = 28 + random() * 14;
        const durationMin = Math.max(6, Math.round((distanceKm / avgSpeed) * 60 + 4 + random() * 6));
        // 早高峰 7-9 点、晚高峰 17-19 点权重更高
        const hourPool = [7, 8, 9, 10, 11, 12, 14, 15, 16, 17, 18, 19, 20, 21, 6, 13, 22, 23];
        const hour = hourPool[Math.floor(random() * hourPool.length)];

        waybills.push({
          id: `${line.name}-${station}-${month}-${seq}`,
          waybillNo: `YD${month.replace('-', '')}${String(lineIndex + 1).padStart(2, '0')}${String(
            stationIndex + 1
          ).padStart(2, '0')}${String(seq + 1).padStart(2, '0')}`,
          lineName: line.name,
          station,
          month,
          category,
          weightTon,
          pieceCount: Math.max(1, Math.round((weightTon * 1000) / 60)),
          distanceKm,
          durationMin,
          hour
        });
        }
      });
    });
  });

  return waybills;
}

/** 线路设计运力（吨/月）：由站数推导，保证同一线网下稳定 */
export function lineCapacityTon(line: LineInfo): number {
  return 800 + line.stations.length * 40;
}

export const EMPTY_FILTERS: DataFilters = {
  line: 'all',
  station: 'all',
  month: 'all',
  category: 'all',
  waybillNo: 'all'
};

export function filterWaybills(waybills: Waybill[], filters: DataFilters): Waybill[] {
  return waybills.filter((item) => {
    if (filters.line !== 'all' && item.lineName !== filters.line) return false;
    if (filters.station !== 'all' && item.station !== filters.station) return false;
    if (filters.month !== 'all' && item.month !== filters.month) return false;
    if (filters.category !== 'all' && item.category !== filters.category) return false;
    if (filters.waybillNo !== 'all' && item.waybillNo !== filters.waybillNo) return false;
    return true;
  });
}
