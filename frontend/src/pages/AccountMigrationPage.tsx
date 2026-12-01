import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRightLeft,
  CheckCircle2,
  Link2,
  Loader2,
  RefreshCw,
  Send,
  ShieldAlert,
  UserPlus,
  Users,
  X,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { apiFetch, ApiError } from '../lib/api';
import { StatusBadge } from '../components/ui/StatusBadge';
import { LoadingSkeleton } from '../components/ui/LoadingSkeleton';
import { ErrorState } from '../components/ui/ErrorState';

interface MigrationSummary {
  total_users: number;
  total_employees: number;
  linked_active_count: number;
  invitation_pending_count: number;
  invite_failed_count: number;
  invite_expired_count: number;
  legacy_count: number;
  disabled_count: number;
  eligible_for_invite_count: number;
  missing_email_count: number;
  invalid_email_count: number;
  duplicate_email_count: number;
  email_mismatch_count: number;
  existing_unlinked_auth_users_count: number;
  ineligible_count: number;
  unlinked_employees_count: number;
  orphan_auth_users_count: number;
  supabase_auth_enabled: boolean;
  supabase_admin_configured: boolean;
  supabase_admin_reachable: boolean;
  supabase_admin_error: string | null;
  smtp_configured: boolean;
  auth_migration_mode: string;
}

interface MigrationAccountItem {
  user_id: string;
  employee_id: string;
  full_name: string;
  department_name: string;
  role: string;
  username: string;
  employee_email: string | null;
  is_active: boolean;
  employment_status: string;
  auth_user_id: string | null;
  auth_status: string;
  auth_provider: string;
  auth_last_error: string | null;
  eligibility: string;
  issues: string[];
  existing_auth_user_id: string | null;
  existing_auth_email_confirmed: boolean | null;
}

interface UnlinkedEmployeeItem {
  employee_id: string;
  full_name: string;
  department_name: string;
  role: string;
  employment_status: string;
  email: string | null;
  eligible_for_account_creation: boolean;
  issues: string[];
}

interface DryRunResponse {
  dry_run: boolean;
  emails_sent: number;
  summary: MigrationSummary;
  accounts: MigrationAccountItem[];
  unlinked_employees: UnlinkedEmployeeItem[];
  orphan_auth_users: { id: string; email: string | null; email_confirmed_at: string | null }[];
}

interface BulkPreviewResponse {
  confirmed: boolean;
  emails_sent: number;
  eligible_count: number;
  skipped_count: number;
  smtp_configured: boolean;
  preview?: {
    user_id: string;
    employee_id: string;
    full_name: string;
    email: string;
    role: string;
    action: string;
  }[];
  results?: {
    user_id: string;
    email?: string;
    status: string;
    error?: string;
    reason?: string;
  }[];
  failed_count?: number;
  rate_limited_stopped?: boolean;
}

type FilterTab = 'all' | 'eligible' | 'pending_or_failed' | 'issues' | 'unlinked';

const ELIGIBILITY_LABELS: Record<string, { label: string; variant: 'approved' | 'pending' | 'rejected' | 'medium' | 'info' | 'dismissed' }> = {
  eligible: { label: 'Đủ điều kiện mời', variant: 'info' },
  already_active: { label: 'Đã kích hoạt', variant: 'approved' },
  invitation_pending: { label: 'Chờ kích hoạt', variant: 'pending' },
  conflict_existing_auth_user: { label: 'Trùng auth.users chưa liên kết', variant: 'rejected' },
  email_mismatch: { label: 'Lệch email', variant: 'medium' },
  duplicate_email: { label: 'Trùng email', variant: 'rejected' },
  invalid_email: { label: 'Email không hợp lệ', variant: 'rejected' },
  disabled_or_inactive: { label: 'Đã khóa / Ngừng HĐ', variant: 'dismissed' },
};

export const AccountMigrationPage: React.FC = () => {
  const { showToast } = useAuth();
  const [data, setData] = useState<DryRunResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [tab, setTab] = useState<FilterTab>('eligible');
  const [search, setSearch] = useState('');
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [busyId, setBusyId] = useState<string | null>(null);

  // Bulk preview & confirm modal
  const [bulkPreview, setBulkPreview] = useState<BulkPreviewResponse | null>(null);
  const [loadingBulkPreview, setLoadingBulkPreview] = useState(false);
  const [executingBulk, setExecutingBulk] = useState(false);
  const [bulkResult, setBulkResult] = useState<BulkPreviewResponse | null>(null);

  // Manual safe link modal for existing unlinked auth.users
  const [linkTarget, setLinkTarget] = useState<MigrationAccountItem | null>(null);
  const [confirmIdentity, setConfirmIdentity] = useState(false);
  const [linking, setLinking] = useState(false);

  const loadDryRun = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiFetch<DryRunResponse>('/accounts/migration/dry-run');
      setData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Không thể tải báo cáo dry-run di chuyển tài khoản.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadDryRun();
  }, [loadDryRun]);

  const filteredAccounts = useMemo(() => {
    if (!data) return [];
    const q = search.trim().toLowerCase();
    return data.accounts.filter((a) => {
      if (tab === 'eligible' && a.eligibility !== 'eligible') return false;
      if (
        tab === 'pending_or_failed' &&
        !['invitation_pending', 'invite_failed', 'invite_expired'].includes(a.auth_status)
      ) {
        return false;
      }
      if (
        tab === 'issues' &&
        !['conflict_existing_auth_user', 'email_mismatch', 'duplicate_email', 'invalid_email'].includes(
          a.eligibility
        )
      ) {
        return false;
      }
      if (!q) return true;
      return (
        a.employee_id.toLowerCase().includes(q) ||
        a.full_name.toLowerCase().includes(q) ||
        a.username.toLowerCase().includes(q)
      );
    });
  }, [data, search, tab]);

  const selectableVisible = useMemo(
    () => filteredAccounts.filter((a) => a.eligibility === 'eligible' || a.eligibility === 'invitation_pending'),
    [filteredAccounts]
  );

  const toggleSelect = (userId: string) => {
    setSelectedIds((prev) =>
      prev.includes(userId) ? prev.filter((id) => id !== userId) : [...prev, userId]
    );
  };

  const toggleSelectAllVisible = () => {
    const visibleIds = selectableVisible.slice(0, 25).map((a) => a.user_id);
    const allPicked = visibleIds.length > 0 && visibleIds.every((id) => selectedIds.includes(id));
    if (allPicked) {
      setSelectedIds((prev) => prev.filter((id) => !visibleIds.includes(id)));
    } else {
      setSelectedIds(visibleIds);
    }
  };

  const handleSingleInvite = async (acc: MigrationAccountItem) => {
    setBusyId(acc.user_id);
    try {
      const res = await apiFetch<{ sent?: boolean; error?: string }>('/accounts/migration/invite', {
        method: 'POST',
        body: JSON.stringify({ user_id: acc.user_id }),
      });
      if (res.sent) {
        showToast(`Đã gửi lời mời Supabase Auth tới ${acc.username}.`, 'success');
      } else {
        showToast(`Gửi lời mời thất bại (${acc.username}): ${res.error || 'Lỗi gửi email'}`, 'error');
      }
      loadDryRun();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Gửi lời mời thất bại.', 'error');
    } finally {
      setBusyId(null);
    }
  };

  const handleCreateAndInviteUnlinked = async (emp: UnlinkedEmployeeItem) => {
    setBusyId(emp.employee_id);
    try {
      const res = await apiFetch<{
        account_created?: boolean;
        invitation?: { sent?: boolean; error?: string } | null;
      }>(`/employees/${emp.employee_id}/create-and-invite-account`, {
        method: 'POST',
      });
      if (res.invitation?.sent) {
        showToast(`Đã tạo tài khoản và gửi lời mời cho ${emp.employee_id} (${emp.email}).`, 'success');
      } else {
        showToast(
          `Đã tạo tài khoản cho ${emp.employee_id}, nhưng gửi email mời thất bại: ${res.invitation?.error || 'Chưa gửi được email.'}`,
          'error'
        );
      }
      loadDryRun();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Không thể tạo tài khoản và gửi lời mời.', 'error');
    } finally {
      setBusyId(null);
    }
  };

  const handleOpenBulkPreview = async () => {
    if (selectedIds.length === 0) return;
    setLoadingBulkPreview(true);
    setBulkResult(null);
    try {
      const preview = await apiFetch<BulkPreviewResponse>('/accounts/migration/bulk-invite', {
        method: 'POST',
        body: JSON.stringify({ user_ids: selectedIds.slice(0, 25), confirm: false }),
      });
      setBulkPreview(preview);
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Không thể tạo bản xem trước gửi hàng loạt.', 'error');
    } finally {
      setLoadingBulkPreview(false);
    }
  };

  const handleConfirmBulkSend = async () => {
    if (!bulkPreview) return;
    setExecutingBulk(true);
    try {
      const res = await apiFetch<BulkPreviewResponse>('/accounts/migration/bulk-invite', {
        method: 'POST',
        body: JSON.stringify({
          user_ids: selectedIds.slice(0, 25),
          confirm: true,
          max_batch_size: 25,
          delay_ms: 150,
        }),
      });
      setBulkResult(res);
      setSelectedIds([]);
      showToast(
        `Hoàn tất đợt gửi: ${res.emails_sent} thành công, ${res.failed_count || 0} thất bại, ${res.skipped_count} bỏ qua.`,
        res.failed_count ? 'info' : 'success'
      );
      loadDryRun();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Gửi lời mời hàng loạt thất bại.', 'error');
    } finally {
      setExecutingBulk(false);
    }
  };

  const handleConfirmManualLink = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!linkTarget || !linkTarget.existing_auth_user_id) return;
    setLinking(true);
    try {
      await apiFetch(`/accounts/${linkTarget.user_id}/link-auth-user`, {
        method: 'POST',
        body: JSON.stringify({
          auth_user_id: linkTarget.existing_auth_user_id,
          confirm_identity_verified: confirmIdentity,
        }),
      });
      showToast(`Đã liên kết thủ công ${linkTarget.username} với Supabase Auth thành công.`, 'success');
      setLinkTarget(null);
      setConfirmIdentity(false);
      loadDryRun();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Liên kết thủ công thất bại.', 'error');
    } finally {
      setLinking(false);
    }
  };

  if (loading && !data) return <LoadingSkeleton rows={6} />;
  if (error || !data) return <ErrorState message={error || 'Không có dữ liệu di chuyển.'} onRetry={loadDryRun} />;

  const { summary } = data;

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="rounded-card border border-brand-border bg-white p-5 shadow-sm flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-blue-600/10 text-brand-blue flex items-center justify-center">
            <ArrowRightLeft className="w-5 h-5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-lg font-bold text-slate-900">Di chuyển tài khoản sang Supabase Auth</h2>
              <StatusBadge label={`Mode: ${summary.auth_migration_mode}`} variant="info" />
            </div>
            <p className="text-xs text-slate-500 mt-0.5">
              Chế độ Dry-Run kiểm tra toàn bộ tài khoản nội bộ (không tự ý gửi email hàng loạt). Quản trị viên kiểm duyệt trước khi gửi từng đợt an toàn.
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <Link
            to="/admin/accounts"
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-brand-border text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            Quay lại Tài khoản
          </Link>
          <button
            type="button"
            onClick={loadDryRun}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-brand-navy text-white text-xs font-semibold hover:bg-slate-800 disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            Chạy lại Dry-Run
          </button>
        </div>
      </div>

      {/* Environment & SMTP Safety Warnings */}
      {(!summary.smtp_configured || !summary.supabase_admin_reachable) && (
        <div className="rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 space-y-1.5 text-xs text-amber-900">
          <div className="flex items-center gap-2 font-semibold">
            <ShieldAlert className="w-4 h-4 text-brand-amber" />
            <span>Cảnh báo cấu hình gửi email trước khi di chuyển hàng loạt</span>
          </div>
          {!summary.smtp_configured && (
            <p>
              • <strong>Custom SMTP chưa được bật (SUPABASE_SMTP_CONFIGURED=false):</strong> Dịch vụ email mặc định của Supabase có giới hạn rất thấp. Hãy cấu hình Custom SMTP trên Supabase Dashboard trước khi mời hàng loạt.
            </p>
          )}
          {!summary.supabase_admin_reachable && (
            <p>
              • <strong>Supabase Auth Admin API:</strong>{' '}
              {summary.supabase_admin_error || 'Chưa kết nối được hoặc thiếu SUPABASE_SECRET_KEY trên Backend.'}
            </p>
          )}
        </div>
      )}

      {/* Dry-Run KPI Summary Cards */}
      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3">
        <div className="rounded-card border border-brand-border bg-white p-4">
          <p className="text-[11px] text-slate-500">Tổng tài khoản / NV</p>
          <p className="mt-1 text-xl font-bold text-slate-900">
            {summary.total_users} <span className="text-xs font-normal text-slate-400">/ {summary.total_employees}</span>
          </p>
        </div>
        <div className="rounded-card border border-emerald-200 bg-emerald-50/40 p-4">
          <p className="text-[11px] text-emerald-800">Đã kích hoạt Supabase</p>
          <p className="mt-1 text-xl font-bold text-brand-green">{summary.linked_active_count}</p>
        </div>
        <div className="rounded-card border border-blue-200 bg-blue-50/40 p-4">
          <p className="text-[11px] text-brand-navy">Legacy đủ điều kiện mời</p>
          <p className="mt-1 text-xl font-bold text-brand-blue">{summary.eligible_for_invite_count}</p>
        </div>
        <div className="rounded-card border border-amber-200 bg-amber-50/40 p-4">
          <p className="text-[11px] text-amber-800">Đang chờ kích hoạt</p>
          <p className="mt-1 text-xl font-bold text-brand-amber">{summary.invitation_pending_count}</p>
        </div>
        <div className="rounded-card border border-red-200 bg-red-50/40 p-4">
          <p className="text-[11px] text-brand-red">Lỗi / Lệch / Trùng Auth</p>
          <p className="mt-1 text-xl font-bold text-brand-red">
            {summary.invite_failed_count + summary.ineligible_count}
          </p>
        </div>
        <div className="rounded-card border border-slate-200 bg-slate-50 p-4">
          <p className="text-[11px] text-slate-600">NV chưa có tài khoản</p>
          <p className="mt-1 text-xl font-bold text-slate-900">{summary.unlinked_employees_count}</p>
        </div>
      </div>

      {/* Tabs + Search + Bulk Action Bar */}
      <div className="rounded-card border border-brand-border bg-white p-4 shadow-sm space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-1.5">
            {(
              [
                { id: 'eligible', label: `Đủ điều kiện (${summary.eligible_for_invite_count})` },
                {
                  id: 'pending_or_failed',
                  label: `Chờ / Lỗi / Hết hạn (${summary.invitation_pending_count + summary.invite_failed_count + summary.invite_expired_count})`,
                },
                { id: 'issues', label: `Cần xử lý (${summary.email_mismatch_count + summary.existing_unlinked_auth_users_count + summary.invalid_email_count + summary.duplicate_email_count})` },
                { id: 'unlinked', label: `NV chưa có TK (${summary.unlinked_employees_count})` },
                { id: 'all', label: `Tất cả (${summary.total_users})` },
              ] as { id: FilterTab; label: string }[]
            ).map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => setTab(t.id)}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors ${
                  tab === t.id ? 'bg-brand-navy text-white' : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>

          {tab !== 'unlinked' && (
            <div className="flex items-center gap-2">
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Tìm mã NV, tên, email..."
                className="px-3 py-1.5 text-xs rounded-lg border border-brand-border w-52"
              />
              <button
                type="button"
                disabled={selectedIds.length === 0 || loadingBulkPreview}
                onClick={handleOpenBulkPreview}
                className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-brand-blue text-white text-xs font-semibold hover:bg-blue-700 disabled:opacity-50"
              >
                {loadingBulkPreview ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <Send className="w-3.5 h-3.5" />
                )}
                Xem trước & Gửi hàng loạt ({selectedIds.length})
              </button>
            </div>
          )}
        </div>

        {/* Table Content */}
        {tab === 'unlinked' ? (
          <div className="overflow-x-auto">
            {data.unlinked_employees.length === 0 ? (
              <p className="py-8 text-center text-xs text-slate-500">
                Tất cả nhân viên đều đã được liên kết tài khoản.
              </p>
            ) : (
              <table className="w-full text-left text-xs border-collapse">
                <thead>
                  <tr className="border-b border-brand-border bg-slate-50 text-slate-600">
                    <th className="py-2.5 px-3">Mã NV</th>
                    <th className="py-2.5 px-3">Họ tên</th>
                    <th className="py-2.5 px-3">Phòng ban</th>
                    <th className="py-2.5 px-3">Email hồ sơ</th>
                    <th className="py-2.5 px-3">Vai trò</th>
                    <th className="py-2.5 px-3">Trạng thái</th>
                    <th className="py-2.5 px-3 text-right">Thao tác</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-brand-border">
                  {data.unlinked_employees.map((emp) => (
                    <tr key={emp.employee_id} className="hover:bg-slate-50/70">
                      <td className="py-2.5 px-3 font-mono font-semibold text-brand-navy">{emp.employee_id}</td>
                      <td className="py-2.5 px-3 font-medium text-slate-900">{emp.full_name}</td>
                      <td className="py-2.5 px-3 text-slate-600">{emp.department_name}</td>
                      <td className="py-2.5 px-3 font-mono text-slate-800">{emp.email || '—'}</td>
                      <td className="py-2.5 px-3">{emp.role}</td>
                      <td className="py-2.5 px-3">
                        <StatusBadge
                          label={emp.eligible_for_account_creation ? 'Sẵn sàng tạo & mời' : emp.issues.join(', ')}
                          variant={emp.eligible_for_account_creation ? 'info' : 'rejected'}
                        />
                      </td>
                      <td className="py-2.5 px-3 text-right">
                        <button
                          type="button"
                          disabled={!emp.eligible_for_account_creation || busyId === emp.employee_id}
                          onClick={() => handleCreateAndInviteUnlinked(emp)}
                          className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-brand-blue text-white font-semibold hover:bg-blue-700 disabled:opacity-50"
                        >
                          <UserPlus className="w-3.5 h-3.5" />
                          {busyId === emp.employee_id ? 'Đang xử lý...' : 'Tạo TK & Gửi lời mời'}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs border-collapse">
              <thead>
                <tr className="border-b border-brand-border bg-slate-50 text-slate-600">
                  <th className="py-2.5 px-3 w-8">
                    <input
                      type="checkbox"
                      aria-label="Chọn tối đa 25 tài khoản đủ điều kiện"
                      checked={
                        selectableVisible.length > 0 &&
                        selectableVisible.slice(0, 25).every((a) => selectedIds.includes(a.user_id))
                      }
                      onChange={toggleSelectAllVisible}
                    />
                  </th>
                  <th className="py-2.5 px-3">Mã NV</th>
                  <th className="py-2.5 px-3">Họ tên / Phòng ban</th>
                  <th className="py-2.5 px-3">Email đăng nhập</th>
                  <th className="py-2.5 px-3">Vai trò</th>
                  <th className="py-2.5 px-3">Trạng thái Auth</th>
                  <th className="py-2.5 px-3">Đánh giá Dry-Run</th>
                  <th className="py-2.5 px-3 text-right">Thao tác</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-brand-border">
                {filteredAccounts.length === 0 ? (
                  <tr>
                    <td colSpan={8} className="py-8 text-center text-slate-500">
                      Không có tài khoản nào thuộc nhóm lọc này.
                    </td>
                  </tr>
                ) : (
                  filteredAccounts.map((acc) => {
                    const canPick = acc.eligibility === 'eligible' || acc.eligibility === 'invitation_pending';
                    const eligMeta = ELIGIBILITY_LABELS[acc.eligibility] || {
                      label: acc.eligibility,
                      variant: 'info' as const,
                    };
                    return (
                      <tr key={acc.user_id} className="hover:bg-slate-50/70">
                        <td className="py-2.5 px-3">
                          <input
                            type="checkbox"
                            disabled={!canPick}
                            checked={selectedIds.includes(acc.user_id)}
                            onChange={() => toggleSelect(acc.user_id)}
                          />
                        </td>
                        <td className="py-2.5 px-3 font-mono font-semibold text-brand-navy">{acc.employee_id}</td>
                        <td className="py-2.5 px-3">
                          <p className="font-medium text-slate-900">{acc.full_name}</p>
                          <p className="text-[11px] text-slate-500">{acc.department_name}</p>
                        </td>
                        <td className="py-2.5 px-3">
                          <p className="font-mono text-slate-900">{acc.username}</p>
                          {acc.issues.includes('email_mismatch') && (
                            <p className="text-[10px] text-amber-800">Hồ sơ NV: {acc.employee_email}</p>
                          )}
                        </td>
                        <td className="py-2.5 px-3">{acc.role}</td>
                        <td className="py-2.5 px-3">
                          <span className="font-mono text-[11px] text-slate-700">{acc.auth_status}</span>
                          {acc.auth_last_error && (
                            <p className="text-[10px] text-brand-red max-w-[180px] truncate" title={acc.auth_last_error}>
                              {acc.auth_last_error}
                            </p>
                          )}
                        </td>
                        <td className="py-2.5 px-3">
                          <StatusBadge label={eligMeta.label} variant={eligMeta.variant} />
                        </td>
                        <td className="py-2.5 px-3 text-right">
                          {canPick && (
                            <button
                              type="button"
                              disabled={busyId === acc.user_id}
                              onClick={() => handleSingleInvite(acc)}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-blue-200 bg-blue-50 text-brand-blue font-semibold hover:bg-blue-100 disabled:opacity-50"
                            >
                              <Send className="w-3 h-3" />
                              {busyId === acc.user_id ? 'Đang gửi...' : 'Gửi lời mời'}
                            </button>
                          )}
                          {acc.eligibility === 'conflict_existing_auth_user' && acc.existing_auth_user_id && (
                            <button
                              type="button"
                              onClick={() => {
                                setLinkTarget(acc);
                                setConfirmIdentity(false);
                              }}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-amber-300 bg-amber-50 text-amber-900 font-semibold hover:bg-amber-100"
                            >
                              <Link2 className="w-3 h-3" />
                              Liên kết thủ công
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Bulk Preview & Explicit Confirmation Modal */}
      {bulkPreview && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="w-full max-w-2xl rounded-card border border-brand-border bg-white p-6 shadow-xl max-h-[85vh] overflow-y-auto space-y-4">
            <div className="flex items-center justify-between pb-3 border-b border-brand-border">
              <div className="flex items-center gap-2">
                <Users className="w-5 h-5 text-brand-blue" />
                <h3 className="text-base font-bold text-slate-900">
                  {bulkResult ? 'Kết quả đợt gửi lời mời hàng loạt' : 'Xác nhận gửi lời mời Supabase Auth hàng loạt'}
                </h3>
              </div>
              <button
                type="button"
                onClick={() => {
                  setBulkPreview(null);
                  setBulkResult(null);
                }}
                className="text-slate-400 hover:text-slate-700"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {bulkResult ? (
              <div className="space-y-3 text-xs">
                <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 flex items-center gap-2 text-emerald-900">
                  <CheckCircle2 className="w-4 h-4 text-brand-green" />
                  <span>
                    Đã gửi: <strong>{bulkResult.emails_sent}</strong> • Thất bại:{' '}
                    <strong>{bulkResult.failed_count || 0}</strong> • Bỏ qua: <strong>{bulkResult.skipped_count}</strong>
                  </span>
                </div>
                {bulkResult.rate_limited_stopped && (
                  <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-amber-900">
                    Đợt gửi đã tự động tạm dừng do Supabase Auth báo giới hạn tốc độ (429 Rate Limit).
                  </div>
                )}
                <div className="max-h-64 overflow-y-auto divide-y divide-brand-border border border-brand-border rounded-lg">
                  {(bulkResult.results || []).map((r, i) => (
                    <div key={`${r.user_id}-${i}`} className="px-3 py-2 flex items-center justify-between gap-2">
                      <span className="font-mono">{r.email || r.user_id}</span>
                      <span className={r.status === 'sent' ? 'text-brand-green font-semibold' : 'text-brand-red'}>
                        {r.status} {r.error || r.reason ? `— ${r.error || r.reason}` : ''}
                      </span>
                    </div>
                  ))}
                </div>
                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={() => {
                      setBulkPreview(null);
                      setBulkResult(null);
                    }}
                    className="px-4 py-2 rounded-lg bg-brand-navy text-white font-semibold"
                  >
                    Đóng
                  </button>
                </div>
              </div>
            ) : (
              <div className="space-y-3.5 text-xs">
                {!bulkPreview.smtp_configured && (
                  <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 flex items-start gap-2 text-amber-900">
                    <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5 text-brand-amber" />
                    <span>
                      Custom SMTP chưa được xác nhận. Nếu gửi nhiều email bằng Supabase mặc định có thể bị chặn rate-limit.
                    </span>
                  </div>
                )}
                <p className="text-slate-700">
                  Sẽ gửi email lời mời kích hoạt tới <strong>{bulkPreview.eligible_count}</strong> tài khoản (bỏ qua{' '}
                  <strong>{bulkPreview.skipped_count}</strong> tài khoản không đủ điều kiện). Không xóa mật khẩu legacy của người dùng trước khi họ tự kích hoạt.
                </p>
                <div className="max-h-56 overflow-y-auto divide-y divide-brand-border border border-brand-border rounded-lg">
                  {(bulkPreview.preview || []).map((p) => (
                    <div key={p.user_id} className="px-3 py-2 flex items-center justify-between gap-2">
                      <div>
                        <span className="font-mono font-semibold text-brand-navy">{p.employee_id}</span>{' '}
                        <span className="text-slate-800">{p.full_name}</span>
                      </div>
                      <span className="font-mono text-slate-600">{p.email}</span>
                    </div>
                  ))}
                </div>
                <div className="pt-2 flex justify-end gap-2 border-t border-brand-border">
                  <button
                    type="button"
                    onClick={() => setBulkPreview(null)}
                    className="px-4 py-2 rounded-lg border border-brand-border text-slate-700"
                  >
                    Hủy
                  </button>
                  <button
                    type="button"
                    disabled={executingBulk || bulkPreview.eligible_count === 0}
                    onClick={handleConfirmBulkSend}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-brand-blue text-white font-semibold hover:bg-blue-700 disabled:opacity-50"
                  >
                    {executingBulk ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
                    {executingBulk ? 'Đang gửi theo đợt...' : `Xác nhận gửi ${bulkPreview.eligible_count} lời mời`}
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Manual Safe Link Modal for Existing Unlinked auth.users */}
      {linkTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="w-full max-w-md rounded-card border border-brand-border bg-white p-6 shadow-xl">
            <div className="flex items-center justify-between pb-3 border-b border-brand-border">
              <h3 className="text-base font-bold text-slate-900">Liên kết thủ công tài khoản Supabase Auth</h3>
              <button type="button" onClick={() => setLinkTarget(null)} className="text-slate-400 hover:text-slate-700">
                <X className="w-5 h-5" />
              </button>
            </div>
            <form onSubmit={handleConfirmManualLink} className="mt-4 space-y-3.5 text-xs">
              <p className="text-slate-600 leading-relaxed">
                Phát hiện tài khoản Supabase Auth đã tồn tại trùng email <strong>{linkTarget.username}</strong> nhưng chưa liên kết với <strong>{linkTarget.employee_id}</strong>. Hệ thống không tự gộp để chống chiếm tài khoản.
              </p>
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 font-mono text-[11px] space-y-1">
                <p>user_id: {linkTarget.user_id}</p>
                <p>auth_user_id: {linkTarget.existing_auth_user_id}</p>
                <p>email_confirmed: {linkTarget.existing_auth_email_confirmed ? 'true' : 'false'}</p>
              </div>
              <label className="flex items-start gap-2 text-slate-800 cursor-pointer">
                <input
                  type="checkbox"
                  checked={confirmIdentity}
                  onChange={(e) => setConfirmIdentity(e.target.checked)}
                  className="mt-0.5"
                />
                <span>
                  Tôi xác nhận đã kiểm tra danh tính nhân viên khớp chính xác với tài khoản Supabase Auth trên.
                </span>
              </label>
              <div className="pt-3 flex justify-end gap-2 border-t border-brand-border">
                <button
                  type="button"
                  onClick={() => setLinkTarget(null)}
                  className="px-4 py-2 rounded-lg border border-brand-border text-slate-700"
                >
                  Hủy
                </button>
                <button
                  type="submit"
                  disabled={!confirmIdentity || linking}
                  className="px-4 py-2 rounded-lg bg-brand-navy text-white font-semibold disabled:opacity-50"
                >
                  {linking ? 'Đang liên kết...' : 'Xác nhận liên kết'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
