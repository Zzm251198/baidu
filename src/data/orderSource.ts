// 订单 / 轨迹数据源（2026-12 参赛版新增）
//
// http：走后端 /api/orders、/api/orders/{no}、/api/waybills/{no}/tracks
// mock：确定性生成（离线可用，数字不依赖后端）
//
// 设计要点：契约与后端字段一一对应（camelCase），页面只消费这里导出的类型。
import { API_BASE } from './apiBase';
import { fetchWithTimeout, describeHttpError, READ_TIMEOUT_MS } from './fetchWithTimeout';
import { dataSource } from './source';

export type OrderStatus = 'pending' | 'allocated' | 'in_transit' | 'delivered' | 'cancelled';

export const ORDER_STATUS_LABEL: Record<OrderStatus, string> = {
  pending: '待分配',
  allocated: '已分配',
  in_transit: '在途',
  delivered: '已交付',
  cancelled: '已取消'
};

export const ORDER_STATUS_COLOR: Record<OrderStatus, string> = {
  pending: 'text-amber-500',
  allocated: 'text-sky-500',
  in_transit: 'text-violet-500',
  delivered: 'text-emerald-500',
  cancelled: 'text-gray-400'
};

export interface OrderRow {
  orderNo: string;
  customerId: string;
  customerName: string;
  orderTime: string;
  category: string;
  weightTon: number;
  pieceCount: number;
  originStation: string;
  destinationStation: string;
  status: OrderStatus;
  businessDate: string;
}

export interface OrderWaybill {
  waybill_no: string;
  line_name: string;
  station: string;
  month: string;
  status: string;
}

export interface OrderDetail extends OrderRow {
  waybills: OrderWaybill[];
}

export interface TrackNode {
  node: 'pickup' | 'load' | 'transfer' | 'arrive' | 'deliver';
  station: string;
  occurred_at: string;
  vehicle: string | null;
  note: string | null;
}

export const TRACK_NODE_LABEL: Record<TrackNode['node'], string> = {
  pickup: '取货',
  load: '装车',
  transfer: '换乘',
  arrive: '到站',
  deliver: '交付'
};

async function getJson<T>(path: string): Promise<{ data: T; total: number | null }> {
  const response = await fetchWithTimeout(
    `${API_BASE}${path}`,
    { headers: { Accept: 'application/json' } },
    READ_TIMEOUT_MS
  );
  if (!response.ok) {
    throw new Error(`${path} 请求失败（${await describeHttpError(response)}）`);
  }
  const totalHeader = response.headers.get('X-Total-Count');
  return { data: (await response.json()) as T, total: totalHeader ? Number(totalHeader) : null };
}

export interface LoadOrdersOptions {
  status?: OrderStatus | 'all';
  offset?: number;
  limit?: number;
}

export interface OrdersPage {
  rows: OrderRow[];
  total: number;
}

/** 确定性 mock：120 张订单，页面离线也能演示 */
function buildMockOrders(): OrderRow[] {
  const stations = ['机场东', '松岗', '福田', '会展中心', '赤湾', '布吉', '前海湾', '大运'];
  const customers = Array.from({ length: 12 }, (_, i) => `货运客户${String(i + 1).padStart(2, '0')}号`);
  const categories = ['电子产品', '生鲜食品', '日用百货', '工业配件', '医疗物资'];
  const statuses: OrderStatus[] = ['delivered', 'delivered', 'delivered', 'in_transit', 'allocated', 'pending'];
  const rows: OrderRow[] = [];
  for (let i = 0; i < 120; i += 1) {
    const day = 1 + (i % 28);
    const month = 12 - (i % 12);
    rows.push({
      orderNo: `ORD-DEMO${String(i + 1).padStart(5, '0')}`,
      customerId: `CUST-${String((i % 12) + 1).padStart(3, '0')}`,
      customerName: customers[i % customers.length],
      orderTime: `2025-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}T${String(
        8 + (i % 10)
      ).padStart(2, '0')}:00:00`,
      category: categories[i % categories.length],
      weightTon: Number((2 + (i % 9) * 1.1).toFixed(1)),
      pieceCount: 10 + (i % 40),
      originStation: stations[i % stations.length],
      destinationStation: stations[(i * 3 + 1) % stations.length],
      status: statuses[i % statuses.length],
      businessDate: `2025-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`
    });
  }
  return rows;
}

const MOCK_ORDERS = buildMockOrders();

export async function loadOrders(options: LoadOrdersOptions = {}): Promise<OrdersPage> {
  const limit = options.limit ?? 20;
  const offset = options.offset ?? 0;
  const status = options.status ?? 'all';

  if (dataSource.kind === 'http') {
    const query = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    if (status !== 'all') query.set('status', status);
    const { data, total } = await getJson<OrderRow[]>(`/orders?${query.toString()}`);
    return { rows: data, total: total ?? data.length };
  }

  const filtered = status === 'all' ? MOCK_ORDERS : MOCK_ORDERS.filter((o) => o.status === status);
  return { rows: filtered.slice(offset, offset + limit), total: filtered.length };
}

export async function loadOrderDetail(orderNo: string): Promise<OrderDetail> {
  if (dataSource.kind === 'http') {
    const { data } = await getJson<OrderDetail>(`/orders/${encodeURIComponent(orderNo)}`);
    return data;
  }
  const row = MOCK_ORDERS.find((o) => o.orderNo === orderNo) ?? MOCK_ORDERS[0];
  return {
    ...row,
    waybills: [
      { waybill_no: `YD${row.businessDate.replace(/-/g, '')}0101`, line_name: '地铁1号线(罗宝线)', station: row.originStation, month: row.businessDate.slice(0, 7), status: 'delivered' }
    ]
  };
}

export async function loadTracks(waybillNo: string): Promise<TrackNode[]> {
  if (dataSource.kind === 'http') {
    const { data } = await getJson<{ tracks: TrackNode[] }>(`/waybills/${encodeURIComponent(waybillNo)}/tracks`);
    return data.tracks ?? [];
  }
  const base = Date.parse(`${MOCK_ORDERS[0].businessDate}T09:00:00`);
  return [
    { node: 'pickup', station: MOCK_ORDERS[0].originStation, occurred_at: new Date(base).toISOString(), vehicle: 'AGV-BASE-01', note: '货主处取货' },
    { node: 'load', station: MOCK_ORDERS[0].originStation, occurred_at: new Date(base + 12 * 60000).toISOString(), vehicle: 'AGV-BASE-01', note: '站台装车' },
    { node: 'arrive', station: MOCK_ORDERS[0].destinationStation, occurred_at: new Date(base + 35 * 60000).toISOString(), vehicle: 'SZM-地铁1号线', note: '列车到站' },
    { node: 'deliver', station: MOCK_ORDERS[0].destinationStation, occurred_at: new Date(base + 70 * 60000).toISOString(), vehicle: 'AGV-BASE-02', note: '交付收货人' }
  ];
}
