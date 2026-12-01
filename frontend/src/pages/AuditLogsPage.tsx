import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Activity, Database } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { hasPermission } from '../config/navigation';
import { apiFetch, ApiError } from '../lib/api';
import { ColumnDef, DataTable } from '../components/ui/DataTable';
import { StatusBadge } from '../components/ui/StatusBadge';
import { LoadingSkeleton } from '../components/ui/LoadingSkeleton';
import { ErrorState } from '../components/ui/ErrorState';
import { FilterBar } from '../components/ui/FilterBar';
import { Modal, PageHeader, Tabs } from '../components/ui/Card';

interface ActivityRow {
  id: number;
  actor_user_id: string;
  actor_username: string | null;
  action: string;
  entity_type: string;
  entity_id: string;
  before_json: string | null;
  after_json: string | null;
  created_at: string;
}

interface QueryAuditRow {
  id: number;
  asked_at: string;
  user_id: string;
  username: string | null;
  role: string;
  query_text: string;
  query_type: string;
  tool_name: string | null;
  sql_text: string | null;
  scope: string;
  result_count: number;
  success: boolean;
  status: string;
}

export const AuditLogsPage: React.FC = () => {
  const { user } = useAuth();
  const canViewQueryAudit = hasPermission(user, 'audit.read');
  const [tab, setTab] = useState<'activity' | 'queries'>('activity');
  const [activities, setActivities] = useState<ActivityRow[]>([]);
  const [queries, setQueries] = useState<QueryAuditRow[]>([]);
  const [search, setSearch] = useState('');
  const [roleFilter, setRoleFilter] = useState('all');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedActivity, setSelectedActivity] = useState<ActivityRow | null>(null);
  const [selectedQuery, setSelectedQuery] = useState<QueryAuditRow | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      if (tab === 'activity') {
        const res = await apiFetch<{ items: ActivityRow[] }>('/audit/activity?limit=100');
        setActivities(res.items || []);
      } else {
        const qs = new URLSearchParams({ limit: '100' });
        if (roleFilter !== 'all') qs.set('role', roleFilter);
        const res = await apiFetch<{ items: QueryAuditRow[] }>(`/audit/queries?${qs.toString()}`);
        setQueries(res.items || []);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Không thể tải nhật ký kiểm toán.');
    } finally {
      setLoading(false);
    }
  }, [tab, roleFilter]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const filteredActivities = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return activities;
    return activities.filter(
      (r) =>
        (r.actor_username || r.actor_user_id).toLowerCase().includes(q) ||
        r.action.toLowerCase().includes(q) ||
        r.entity_type.toLowerCase().includes(q) ||
        String(r.entity_id).toLowerCase().includes(q)
    );
  }, [activities, search]);

  const filteredQueries = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return queries;
    return queries.filter(
      (r) =>
        (r.username || r.user_id).toLowerCase().includes(q) ||
        r.query_text.toLowerCase().includes(q) ||
        (r.tool_name || '').toLowerCase().includes(q)
    );
  }, [queries, search]);

  const actCols: ColumnDef<ActivityRow>[] = [
    {
      key: 'created_at',
      header: 'Thời gian',
      render: (r) => <span className="font-mono text-[11px] text-slate-600">{r.created_at}</span>,
    },
    {
      key: 'actor_username',
      header: 'Người thực hiện',
      render: (r) => <span className="font-medium text-slate-900">{r.actor_username || r.actor_user_id}</span>,
    },
    {
      key: 'action',
      header: 'Hành động',
      render: (r) => <StatusBadge label={r.action} variant="info" showDot={false} />,
    },
    {
      key: 'entity',
      header: 'Đối tượng & Mã',
      render: (r) => (
        <div className="flex items-center gap-1.5">
          <span className="text-slate-700 font-medium">{r.entity_type}</span>
          <span className="font-mono text-[11px] px-1.5 py-0.5 rounded bg-slate-100 text-slate-600">
            #{r.entity_id}
          </span>
        </div>
      ),
    },
    {
      key: 'detail',
      header: 'Chi tiết',
      render: (r) => (
        <button
          type="button"
          onClick={() => setSelectedActivity(r)}
          className="text-brand-blue font-semibold hover:underline"
        >
          Xem JSON
        </button>
      ),
    },
  ];

  const qCols: ColumnDef<QueryAuditRow>[] = [
    {
      key: 'asked_at',
      header: 'Thời gian',
      render: (r) => <span className="font-mono text-[11px] text-slate-600">{r.asked_at}</span>,
    },
    {
      key: 'username',
      header: 'Người dùng',
      render: (r) => (
        <div>
          <p className="font-medium text-slate-900">{r.username || r.user_id}</p>
          <p className="text-[10.5px] text-slate-500 uppercase">{r.role} · {r.scope}</p>
        </div>
      ),
    },
    {
      key: 'query_text',
      header: 'Nội dung truy vấn',
      render: (r) => <span className="block max-w-xs truncate text-slate-700">{r.query_text}</span>,
    },
    {
      key: 'tool_name',
      header: 'SQL Tool',
      render: (r) => <span className="font-mono text-[11px] text-slate-600">{r.tool_name || '—'}</span>,
    },
    { key: 'result_count', header: 'Số dòng' },
    {
      key: 'status',
      header: 'Kết quả',
      render: (r) => (
        <StatusBadge
          label={r.status}
          variant={r.status === 'success' ? 'approved' : r.status === 'blocked' ? 'rejected' : 'medium'}
        />
      ),
    },
    {
      key: 'sql',
      header: 'SQL Trace',
      render: (r) => (
        <button
          type="button"
          onClick={() => setSelectedQuery(r)}
          className="text-brand-blue font-semibold hover:underline"
        >
          Xem
        </button>
      ),
    },
  ];

  return (
    <div className="space-y-5">
      <PageHeader
        title="Nhật ký Kiểm toán (Audit Logs)"
        subtitle="Theo dõi thay đổi tài khoản, phân quyền, cấu hình hệ thống và truy vấn AI SQL Guard (không lưu mật khẩu/secret)."
        actions={
          <Tabs
            activeId={tab}
            onChange={(id) => {
              setTab(id as 'activity' | 'queries');
              setSearch('');
            }}
            tabs={[
              {
                id: 'activity',
                label: 'Nhật ký hoạt động',
                icon: <Activity className="w-3.5 h-3.5" />,
              },
              ...(canViewQueryAudit
                ? [
                    {
                      id: 'queries',
                      label: 'Truy vấn AI SQL',
                      icon: <Database className="w-3.5 h-3.5" />,
                    },
                  ]
                : []),
            ]}
          />
        }
      />

      <FilterBar
        searchPlaceholder={
          tab === 'activity'
            ? 'Tìm người thực hiện, hành động hoặc đối tượng...'
            : 'Tìm người dùng, câu hỏi AI hoặc SQL tool...'
        }
        searchValue={search}
        onSearchChange={setSearch}
        selectLabel={tab === 'queries' && canViewQueryAudit ? 'Vai trò' : undefined}
        selectValue={roleFilter}
        onSelectChange={tab === 'queries' && canViewQueryAudit ? setRoleFilter : undefined}
        selectOptions={
          tab === 'queries' && canViewQueryAudit
            ? [
                { value: 'all', label: 'Tất cả 5 vai trò' },
                { value: 'employee', label: 'Employee' },
                { value: 'manager', label: 'Manager' },
                { value: 'hr', label: 'HR' },
                { value: 'executive', label: 'Executive' },
                { value: 'admin', label: 'Admin' },
              ]
            : undefined
        }
      />

      {loading && <LoadingSkeleton rows={5} />}
      {!loading && error && <ErrorState message={error} onRetry={loadData} />}
      {!loading && !error && tab === 'activity' && (
        <DataTable
          columns={actCols}
          data={filteredActivities}
          rowKey={(r) => String(r.id)}
          emptyTitle="Chưa có nhật ký hoạt động"
          clientPageSize={20}
        />
      )}
      {!loading && !error && tab === 'queries' && (
        <DataTable
          columns={qCols}
          data={filteredQueries}
          rowKey={(r) => String(r.id)}
          emptyTitle="Chưa có nhật ký truy vấn AI"
          clientPageSize={20}
        />
      )}

      <Modal
        isOpen={Boolean(selectedActivity)}
        onClose={() => setSelectedActivity(null)}
        title={selectedActivity ? `Chi tiết Activity #${selectedActivity.id}` : ''}
        subtitle={
          selectedActivity
            ? `${selectedActivity.actor_username || selectedActivity.actor_user_id} · ${selectedActivity.action} · ${selectedActivity.created_at}`
            : undefined
        }
      >
        {selectedActivity && (
          <div className="space-y-3 text-xs">
            <div>
              <p className="font-semibold text-slate-700 mb-1">Dữ liệu trước thay đổi</p>
              <pre className="p-3 rounded-control bg-slate-50 border border-brand-border overflow-x-auto text-[11px] font-mono">
                {selectedActivity.before_json || 'null'}
              </pre>
            </div>
            <div>
              <p className="font-semibold text-slate-700 mb-1">Dữ liệu sau thay đổi</p>
              <pre className="p-3 rounded-control bg-slate-50 border border-brand-border overflow-x-auto text-[11px] font-mono">
                {selectedActivity.after_json || 'null'}
              </pre>
            </div>
          </div>
        )}
      </Modal>

      <Modal
        isOpen={Boolean(selectedQuery)}
        onClose={() => setSelectedQuery(null)}
        title={selectedQuery ? `Query Audit #${selectedQuery.id}` : ''}
        subtitle={
          selectedQuery ? `${selectedQuery.username || selectedQuery.user_id} · ${selectedQuery.asked_at}` : undefined
        }
      >
        {selectedQuery && (
          <div className="space-y-3 text-xs">
            <div>
              <p className="font-semibold text-slate-700">Câu hỏi</p>
              <p className="mt-1 p-2.5 rounded-control bg-slate-50 border border-brand-border text-slate-800">
                {selectedQuery.query_text}
              </p>
            </div>
            <p className="text-slate-600">
              <strong>Loại / Phạm vi:</strong> {selectedQuery.query_type} · {selectedQuery.scope}
            </p>
            <div>
              <p className="font-semibold text-slate-700 mb-1">SQL đã thực thi</p>
              <pre className="p-3 rounded-control bg-slate-50 border border-brand-border overflow-x-auto text-[11px] font-mono whitespace-pre-wrap">
                {selectedQuery.sql_text || '(Không chạy SQL — bị chặn hoặc yêu cầu làm rõ)'}
              </pre>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
};
