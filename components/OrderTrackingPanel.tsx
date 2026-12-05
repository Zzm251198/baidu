// 订单追踪面板（2026-12 参赛版）
//
// 一单货运的完整链路：订单 → 拆出的运单 → 轨迹节点（取货/装车/到站/交付）。
// 数据来自 orderSource（http 走后端 /api/orders，mock 用确定性生成）。
import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ORDER_STATUS_COLOR,
  ORDER_STATUS_LABEL,
  TRACK_NODE_LABEL,
  loadOrderDetail,
  loadOrders,
  loadTracks,
  type OrderDetail,
  type OrderRow,
  type OrderStatus,
  type TrackNode
} from '../src/data/orderSource';

const STATUS_TABS: Array<{ key: OrderStatus | 'all'; label: string }> = [
  { key: 'all', label: '全部' },
  { key: 'pending', label: '待分配' },
  { key: 'allocated', label: '已分配' },
  { key: 'in_transit', label: '在途' },
  { key: 'delivered', label: '已交付' },
  { key: 'cancelled', label: '已取消' }
];

const PAGE_SIZE = 12;

export function OrderTrackingPanel() {
  const [status, setStatus] = useState<OrderStatus | 'all'>('all');
  const [page, setPage] = useState(0);
  const [rows, setRows] = useState<OrderRow[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<OrderDetail | null>(null);
  const [tracks, setTracks] = useState<TrackNode[]>([]);
  const [detailLoading, setDetailLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    loadOrders({ status, offset: page * PAGE_SIZE, limit: PAGE_SIZE })
      .then((result) => {
        if (cancelled) return;
        setRows(result.rows);
        setTotal(result.total);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [status, page]);

  const openOrder = useCallback(async (orderNo: string) => {
    setDetailLoading(true);
    try {
      const detail = await loadOrderDetail(orderNo);
      setSelected(detail);
      // 轨迹只对一部分运单留存：依次尝试，取第一条有轨迹的
      let found: TrackNode[] = [];
      for (const waybill of detail.waybills) {
        const nodes = await loadTracks(waybill.waybill_no);
        if (nodes.length > 0) {
          found = nodes;
          break;
        }
      }
      setTracks(found);
    } catch (err) {
      setTracks([]);
      console.warn('[orders] 详情加载失败', err);
    } finally {
      setDetailLoading(false);
    }
  }, []);

  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const rangeText = useMemo(() => {
    if (total === 0) return '0 单';
    const from = page * PAGE_SIZE + 1;
    const to = Math.min(total, (page + 1) * PAGE_SIZE);
    return `${from}–${to} / 共 ${total} 单`;
  }, [page, total]);

  return (
    <div className="flex-1 min-h-0 grid grid-cols-1 xl:grid-cols-[1.4fr_1fr] gap-4 p-4">
      <section className="rounded-xl border border-gray-700/40 bg-dark-light/60 flex flex-col min-h-0">
        <header className="flex items-center justify-between px-4 py-3 border-b border-gray-700/40">
          <div className="flex items-center gap-2">
            <i className="fa fa-clipboard text-primary"></i>
            <h2 className="text-sm font-bold text-gray-100">订单列表</h2>
            <span className="text-[11px] text-gray-500">{rangeText}</span>
          </div>
          <div className="flex flex-wrap gap-1">
            {STATUS_TABS.map((tab) => (
              <button
                key={tab.key}
                type="button"
                onClick={() => {
                  setStatus(tab.key);
                  setPage(0);
                }}
                className={`px-2.5 py-1 rounded-md text-[11px] font-medium transition-colors ${
                  status === tab.key
                    ? 'bg-primary text-white'
                    : 'text-gray-400 hover:text-gray-100 hover:bg-black/10'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </header>

        <div className="flex-1 min-h-0 overflow-auto">
          {loading && <div className="p-6 text-sm text-gray-500">订单加载中…</div>}
          {error && !loading && (
            <div className="p-6 text-sm text-red-400">订单加载失败：{error}</div>
          )}
          {!loading && !error && rows.length === 0 && (
            <div className="p-6 text-sm text-gray-500">当前筛选下没有订单。</div>
          )}
          {!loading && !error && rows.length > 0 && (
            <table className="w-full text-[12.5px]">
              <thead className="sticky top-0 bg-dark-light/95 text-gray-400">
                <tr className="text-left">
                  <th className="px-3 py-2 font-medium">订单号</th>
                  <th className="px-3 py-2 font-medium">客户</th>
                  <th className="px-3 py-2 font-medium">起止</th>
                  <th className="px-3 py-2 font-medium text-right">重量</th>
                  <th className="px-3 py-2 font-medium">状态</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr
                    key={row.orderNo}
                    onClick={() => void openOrder(row.orderNo)}
                    className={`cursor-pointer border-t border-gray-700/25 hover:bg-black/20 ${
                      selected?.orderNo === row.orderNo ? 'bg-primary/10' : ''
                    }`}
                  >
                    <td className="px-3 py-2 font-mono text-gray-100">{row.orderNo}</td>
                    <td className="px-3 py-2 text-gray-300">{row.customerName}</td>
                    <td className="px-3 py-2 text-gray-400">
                      {row.originStation} → {row.destinationStation}
                    </td>
                    <td className="px-3 py-2 text-right text-gray-300">{row.weightTon} 吨</td>
                    <td className={`px-3 py-2 font-medium ${ORDER_STATUS_COLOR[row.status]}`}>
                      {ORDER_STATUS_LABEL[row.status]}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        <footer className="flex items-center justify-between px-4 py-2 border-t border-gray-700/40 text-[11px] text-gray-500">
          <span>{status === 'all' ? '全部状态' : ORDER_STATUS_LABEL[status]}</span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={page === 0}
              onClick={() => setPage((p) => Math.max(0, p - 1))}
              className="px-2 py-1 rounded border border-gray-700/50 disabled:opacity-40 hover:text-gray-100"
            >
              上一页
            </button>
            <span>
              {page + 1} / {pageCount}
            </span>
            <button
              type="button"
              disabled={page + 1 >= pageCount}
              onClick={() => setPage((p) => Math.min(pageCount - 1, p + 1))}
              className="px-2 py-1 rounded border border-gray-700/50 disabled:opacity-40 hover:text-gray-100"
            >
              下一页
            </button>
          </div>
        </footer>
      </section>

      <section className="rounded-xl border border-gray-700/40 bg-dark-light/60 flex flex-col min-h-0">
        <header className="flex items-center justify-between px-4 py-3 border-b border-gray-700/40">
          <div className="flex items-center gap-2">
            <i className="fa fa-map-signs text-accent"></i>
            <h2 className="text-sm font-bold text-gray-100">订单详情与轨迹</h2>
          </div>
        </header>

        <div className="flex-1 min-h-0 overflow-auto p-4">
          {!selected && (
            <div className="text-sm text-gray-500">点击左侧任意订单，查看它拆出的运单与轨迹节点。</div>
          )}
          {selected && (
            <div className="space-y-4">
              <div className="rounded-lg border border-gray-700/40 bg-black/20 p-3 space-y-1">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-sm text-gray-100">{selected.orderNo}</span>
                  <span className={`text-xs font-medium ${ORDER_STATUS_COLOR[selected.status]}`}>
                    {ORDER_STATUS_LABEL[selected.status]}
                  </span>
                </div>
                <div className="text-[12px] text-gray-400">
                  {selected.customerName} · {selected.category} · {selected.weightTon} 吨 /{' '}
                  {selected.pieceCount} 件
                </div>
                <div className="text-[12px] text-gray-500">
                  {selected.originStation} → {selected.destinationStation} · 下单 {selected.orderTime}
                </div>
              </div>

              <div>
                <h3 className="text-[12px] font-semibold text-gray-300 mb-2">
                  拆出运单（{selected.waybills.length}）
                </h3>
                <div className="space-y-1">
                  {selected.waybills.map((waybill) => (
                    <div
                      key={waybill.waybill_no}
                      className="flex items-center justify-between rounded border border-gray-700/30 px-2 py-1.5 text-[11.5px]"
                    >
                      <span className="font-mono text-gray-300">{waybill.waybill_no}</span>
                      <span className="text-gray-500">
                        {waybill.line_name} · {waybill.station} · {waybill.month}
                      </span>
                    </div>
                  ))}
                </div>
              </div>

              <div>
                <h3 className="text-[12px] font-semibold text-gray-300 mb-2">轨迹节点</h3>
                {detailLoading && <div className="text-[12px] text-gray-500">轨迹加载中…</div>}
                {!detailLoading && tracks.length === 0 && (
                  <div className="text-[12px] text-gray-500">
                    该单为历史单，轨迹按保留策略未留存（仅最近 4000 单留存）。
                  </div>
                )}
                {!detailLoading && tracks.length > 0 && (
                  <ol className="relative border-l border-gray-700/50 ml-2 space-y-3">
                    {tracks.map((track) => (
                      <li key={`${track.node}-${track.occurred_at}`} className="ml-4">
                        <span className="absolute -left-[5px] mt-1.5 h-2 w-2 rounded-full bg-primary"></span>
                        <div className="flex items-center gap-2">
                          <span className="text-[12.5px] font-medium text-gray-100">
                            {TRACK_NODE_LABEL[track.node]}
                          </span>
                          <span className="text-[11.5px] text-gray-400">{track.station}</span>
                        </div>
                        <div className="text-[11px] text-gray-500">
                          {track.occurred_at.replace('T', ' ')} · {track.vehicle ?? '—'}
                          {track.note ? ` · ${track.note}` : ''}
                        </div>
                      </li>
                    ))}
                  </ol>
                )}
              </div>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
