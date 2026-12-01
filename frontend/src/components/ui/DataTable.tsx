import React, { useEffect, useState } from 'react';
import { EmptyState } from './EmptyState';

export interface ColumnDef<T> {
  key: string;
  header: string;
  render?: (row: T) => React.ReactNode;
  className?: string;
}

export interface DataTablePagination {
  page: number;
  pageSize: number;
  totalCount: number;
  onPageChange: (nextPage: number) => void;
}

export interface DataTableProps<T> {
  columns: ColumnDef<T>[];
  data: T[];
  rowKey: (row: T, index: number) => string;
  emptyTitle?: string;
  emptyDescription?: string;
  onRowClick?: (row: T) => void;
  pagination?: DataTablePagination;
  /** Optional automatic client-side pagination for large unpaginated arrays (eliminates nested vertical scrollbars) */
  clientPageSize?: number;
}

export function DataTable<T>({
  columns,
  data,
  rowKey,
  emptyTitle = 'Không có dữ liệu phù hợp',
  emptyDescription = 'Hãy thử thay đổi bộ lọc thời gian hoặc từ khóa tìm kiếm.',
  onRowClick,
  pagination,
  clientPageSize,
}: DataTableProps<T>) {
  const [clientPage, setClientPage] = useState(1);

  useEffect(() => {
    setClientPage(1);
  }, [data.length, clientPageSize]);

  if (data.length === 0) {
    return <EmptyState title={emptyTitle} description={emptyDescription} />;
  }

  const useClientPagination = Boolean(!pagination && clientPageSize && data.length > clientPageSize);
  const effectivePagination: DataTablePagination | undefined = pagination
    ? pagination
    : useClientPagination && clientPageSize
      ? {
          page: clientPage,
          pageSize: clientPageSize,
          totalCount: data.length,
          onPageChange: setClientPage,
        }
      : undefined;

  const visibleData =
    useClientPagination && clientPageSize
      ? data.slice((clientPage - 1) * clientPageSize, clientPage * clientPageSize)
      : data;

  const totalCount = effectivePagination ? effectivePagination.totalCount : data.length;
  const totalPages = effectivePagination
    ? Math.max(1, Math.ceil(effectivePagination.totalCount / Math.max(1, effectivePagination.pageSize)))
    : 1;
  const showPagination = Boolean(effectivePagination && totalPages > 1);

  return (
    <div className="rounded-card border border-brand-border bg-white overflow-hidden shadow-card">
      <div className="overflow-x-auto">
        <table className="w-full text-left border-collapse">
          <thead className="bg-slate-50/90 border-b border-brand-border">
            <tr>
              {columns.map((col) => (
                <th
                  key={col.key}
                  className={`px-4 py-3 text-[11px] font-semibold uppercase tracking-wider text-slate-500 whitespace-nowrap ${
                    col.className || ''
                  }`}
                >
                  {col.header}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 text-xs text-slate-700">
            {visibleData.map((row, idx) => (
              <tr
                key={rowKey(row, idx)}
                onClick={() => onRowClick?.(row)}
                className={`transition-colors ${
                  onRowClick
                    ? 'cursor-pointer hover:bg-blue-50/45'
                    : 'hover:bg-slate-50/80'
                }`}
              >
                {columns.map((col) => (
                  <td
                    key={col.key}
                    className={`px-4 py-3 whitespace-nowrap tabular-nums ${col.className || ''}`}
                  >
                    {col.render ? col.render(row) : String((row as Record<string, unknown>)[col.key] ?? '')}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="px-4 py-3 bg-slate-50/70 border-t border-brand-border flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
        <span className="tabular-nums">
          {showPagination && effectivePagination
            ? `Hiển thị ${visibleData.length} / ${totalCount} bản ghi`
            : `Tổng số dòng: ${totalCount}`}
        </span>
        {showPagination && effectivePagination && (
          <div className="flex items-center gap-2">
            <span className="font-medium text-slate-700 tabular-nums">
              Trang {effectivePagination.page} / {totalPages}
            </span>
            <button
              type="button"
              disabled={effectivePagination.page <= 1}
              onClick={() => effectivePagination.onPageChange(effectivePagination.page - 1)}
              className="h-8 px-3 rounded-lg border border-brand-border bg-white text-xs font-medium text-slate-700 hover:bg-slate-50 hover:border-slate-300 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
            >
              ← Trang trước
            </button>
            <button
              type="button"
              disabled={effectivePagination.page >= totalPages}
              onClick={() => effectivePagination.onPageChange(effectivePagination.page + 1)}
              className="h-8 px-3 rounded-lg border border-brand-border bg-white text-xs font-medium text-slate-700 hover:bg-slate-50 hover:border-slate-300 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
            >
              Trang sau →
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
