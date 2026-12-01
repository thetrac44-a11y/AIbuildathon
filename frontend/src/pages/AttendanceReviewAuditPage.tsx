import React, { useCallback, useEffect, useState } from 'react';
import { RefreshCw, ScrollText, ShieldCheck, Trash2 } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { hasAnyPermission } from '../config/navigation';
import { apiFetch, ApiError } from '../lib/api';
import { AttendanceReviewTabs } from '../components/attendance/AttendanceReviewTabs';
import { ColumnDef, DataTable } from '../components/ui/DataTable';
import { StatusBadge, BadgeVariant } from '../components/ui/StatusBadge';
import { LoadingSkeleton } from '../components/ui/LoadingSkeleton';
import { ErrorState } from '../components/ui/ErrorState';
import { Alert, PageHeader } from '../components/ui/Card';
import { Button } from '../components/ui/Button';

interface ReviewAuditItem {
  audit_id: number;
  actor_user_id: string;
  actor_username: string | null;
  actor_name: string;
  actor_role: string;
  action: string;
  anomaly_id: number | null;
  rule_code: string | null;
  attendance_id: number | null;
  work_date: string | null;
  target_employee_id: string | null;
  target_employee_name: string | null;
  evidence_id: number | null;
  previous_status: string | null;
  new_status: string | null;
  note: string | null;
  created_at: string;
}

const ACTION_LABELS: Record<string, { label: string; variant: BadgeVariant }> = {
  review_status_updated: { label: 'Cập nhật xem xét', variant: 'info' },
  explanation_requested: { label: 'Yêu cầu giải trình', variant: 'pending' },
  explanation_submitted: { label: 'NV gửi giải trình', variant: 'approved' },
  evidence_viewed: { label: 'Xem bằng chứng', variant: 'open' },
  evidence_signed_url_issued: { label: 'Cấp Signed URL', variant: 'open' },
  evidence_retention_purged: { label: 'Xóa ảnh hết hạn', variant: 'dismissed' },
  attendance_edit_blocked: { label: 'Chặn sửa công gốc', variant: 'high' },
};

const WORKFLOW_LABELS: Record<string, string> = {
  PENDING_REVIEW: 'Chờ xem xét',
  IN_REVIEW: 'Đang kiểm tra',
  WAITING_EMPLOYEE: 'Chờ giải trình',
  RESOLVED_VALID: 'Hợp lệ',
  RESOLVED_INVALID: 'Không hợp lệ',
  NEEDS_FOLLOW_UP: 'Cần bổ sung',
};

export const AttendanceReviewAuditPage: React.FC = () => {
  const { user, showToast } = useAuth();
  const canPurgeRetention = hasAnyPermission(user, ['face.manage', 'system.manage']);
  const [category, setCategory] = useState<'all' | 'review' | 'evidence'>('all');
  const [items, setItems] = useState<ReviewAuditItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [purging, setPurging] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadAudit = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiFetch<{ total: number; items: ReviewAuditItem[] }>(
        `/attendance-review/audit-history?category=${category}&limit=150`
      );
      setItems(res.items ?? []);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Không thể tải lịch sử kiểm toán.');
    } finally {
      setLoading(false);
    }
  }, [category]);

  useEffect(() => {
    void loadAudit();
  }, [loadAudit]);

  const handleRetentionPurge = async () => {
    setPurging(true);
    try {
      const res = await apiFetch<{ purged_count: number; failed_count: number }>(
        '/attendance-evidence/retention/purge',
        { method: 'POST' }
      );
      showToast(
        `Đã quét chính sách lưu trữ: xóa an toàn ${res.purged_count} ảnh hết hạn.`,
        'success'
      );
      void loadAudit();
    } catch (err) {
      showToast(
        err instanceof ApiError ? err.message : 'Không thể chạy dọn dẹp ảnh bằng chứng hết hạn.',
        'error'
      );
    } finally {
      setPurging(false);
    }
  };

  const columns: ColumnDef<ReviewAuditItem>[] = [
    {
      key: 'created_at',
      header: 'Thời gian',
      render: (r) => <span className="font-mono text-[11px]">{r.created_at}</span>,
    },
    {
      key: 'actor',
      header: 'Người thực hiện',
      render: (r) => (
        <div>
          <span className="font-semibold text-slate-800 block">{r.actor_name}</span>
          <span className="text-[10.5px] text-slate-500 uppercase">{r.actor_role}</span>
        </div>
      ),
    },
    {
      key: 'action',
      header: 'Hành động',
      render: (r) => {
        const cfg = ACTION_LABELS[r.action] ?? { label: r.action, variant: 'info' as BadgeVariant };
        return <StatusBadge label={cfg.label} variant={cfg.variant} />;
      },
    },
    {
      key: 'target',
      header: 'Đối tượng liên quan',
      render: (r) => (
        <div className="text-xs space-y-0.5">
          {r.target_employee_id && (
            <div className="font-medium text-slate-800">
              {r.target_employee_id}
              {r.target_employee_name ? ` · ${r.target_employee_name}` : ''}
            </div>
          )}
          <div className="flex flex-wrap gap-1.5 text-[11px] text-slate-500 font-mono">
            {r.anomaly_id && (
              <span>
                Cảnh báo #{r.anomaly_id}
                {r.rule_code ? ` (${r.rule_code})` : ''}
              </span>
            )}
            {r.attendance_id && (
              <span>
                Công #{r.attendance_id}
                {r.work_date ? ` · ${r.work_date}` : ''}
              </span>
            )}
            {r.evidence_id && <span>Bằng chứng #{r.evidence_id}</span>}
          </div>
        </div>
      ),
    },
    {
      key: 'transition',
      header: 'Trạng thái',
      render: (r) =>
        r.previous_status || r.new_status ? (
          <span className="text-[11px] text-slate-700">
            {r.previous_status ? WORKFLOW_LABELS[r.previous_status] ?? r.previous_status : '—'} →{' '}
            <strong>{r.new_status ? WORKFLOW_LABELS[r.new_status] ?? r.new_status : '—'}</strong>
          </span>
        ) : (
          <span className="text-slate-400">—</span>
        ),
    },
    {
      key: 'note',
      header: 'Ghi chú / Lý do',
      render: (r) => (
        <span className="text-xs text-slate-600 block max-w-xs break-words">{r.note || '—'}</span>
      ),
    },
  ];

  return (
    <div className="space-y-5">
      <AttendanceReviewTabs activeTab="audit" />

      <PageHeader
        title="Lịch sử kiểm toán xem xét & truy cập bằng chứng"
        subtitle="Ghi nhận bất biến mọi thao tác duyệt cảnh báo R1–R8, giải trình nhân viên và lượt xem ảnh bằng chứng nhạy cảm."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex rounded-control border border-brand-border bg-slate-100 p-0.5 text-xs">
              {(
                [
                  ['all', 'Tất cả'],
                  ['review', 'Xem xét & Giải trình'],
                  ['evidence', 'Truy cập bằng chứng'],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setCategory(key)}
                  className={`px-2.5 py-1.5 rounded-lg font-medium transition-colors ${
                    category === key
                      ? 'bg-white text-slate-900 shadow-xs font-semibold'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>

            {canPurgeRetention && (
              <Button
                variant="secondary"
                size="md"
                isLoading={purging}
                onClick={() => void handleRetentionPurge()}
                leftIcon={<Trash2 className="w-3.5 h-3.5 text-slate-500" />}
              >
                {purging ? 'Đang dọn ảnh hết hạn...' : 'Dọn bằng chứng hết hạn'}
              </Button>
            )}

            <Button
              variant="secondary"
              size="md"
              onClick={() => void loadAudit()}
              leftIcon={<RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />}
            >
              Làm mới
            </Button>
          </div>
        }
      />

      <Alert variant="success">
        Bản ghi kiểm toán chỉ ghi nối tiếp (append-only), không thể ghi đè âm thầm; mọi bản ghi chấm
        công gốc đều bất biến.
      </Alert>

      {error && <ErrorState message={error} onRetry={loadAudit} />}
      {loading ? (
        <LoadingSkeleton rows={6} />
      ) : items.length === 0 ? (
        <div className="rounded-card border border-dashed border-slate-300 bg-white p-10 text-center text-xs text-slate-500 shadow-card">
          Chưa có bản ghi kiểm toán nào trong nhóm lọc hiện tại.
        </div>
      ) : (
        <DataTable columns={columns} data={items} rowKey={(r) => String(r.audit_id)} clientPageSize={20} />
      )}
    </div>
  );
};
