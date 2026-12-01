import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  ArrowRightLeft,
  Ban,
  History,
  KeyRound,
  Lock,
  Mail,
  Plus,
  RefreshCw,
  Send,
  ShieldAlert,
  Unlock,
  UserCog,
  X,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { apiFetch, ApiError } from '../lib/api';
import { FilterBar } from '../components/ui/FilterBar';
import { ColumnDef, DataTable } from '../components/ui/DataTable';
import { StatusBadge } from '../components/ui/StatusBadge';
import { ConfirmModal } from '../components/ui/ConfirmModal';
import { LoadingSkeleton } from '../components/ui/LoadingSkeleton';
import { ErrorState } from '../components/ui/ErrorState';
import { UserRole } from '../types/navigation';

interface LatestInvitation {
  invitation_id: number;
  invitation_status: string;
  sent_at: string | null;
  expires_at: string | null;
  accepted_at: string | null;
  revoked_at: string | null;
  resend_count: number;
  last_error: string | null;
}

interface AccountRow {
  user_id: string;
  username: string;
  employee_id: string;
  full_name: string;
  department_id: string;
  department_name: string;
  role: UserRole;
  employee_email?: string | null;
  email_mismatch?: boolean;
  is_active: number;
  employment_status: string;
  must_change_password: number;
  auth_user_id?: string | null;
  auth_status?: string;
  auth_provider?: 'supabase' | 'legacy' | string;
  invited_at?: string | null;
  invite_expires_at?: string | null;
  activated_at?: string | null;
  auth_last_error?: string | null;
  last_login_at: string | null;
  created_at: string;
  latest_invitation?: LatestInvitation | null;
}

interface InvitationHistoryRow {
  invitation_id: number;
  email: string;
  invitation_status: string;
  invited_by_username: string | null;
  sent_at: string | null;
  expires_at: string | null;
  accepted_at: string | null;
  revoked_at: string | null;
  resend_count: number;
  last_error: string | null;
  created_at: string;
}

interface EmployeeLite {
  employee_id: string;
  full_name: string;
  email?: string | null;
  department_name: string;
  role: string;
}

interface AuditLogRow {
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

const ROLE_LABELS: Record<string, string> = {
  employee: 'Nhân viên',
  manager: 'Trưởng phòng',
  hr: 'Nhân sự (HR)',
  executive: 'Cấp lãnh đạo',
  admin: 'Quản trị hệ thống',
};

const AUTH_STATUS_META: Record<string, { label: string; variant: 'approved' | 'pending' | 'rejected' | 'medium' | 'info' | 'dismissed' }> = {
  active: { label: 'Đã kích hoạt', variant: 'approved' },
  invitation_pending: { label: 'Chờ kích hoạt', variant: 'pending' },
  invite_failed: { label: 'Gửi mời lỗi', variant: 'rejected' },
  invite_expired: { label: 'Lời mời hết hạn', variant: 'medium' },
  legacy: { label: 'Legacy nội bộ', variant: 'info' },
  disabled: { label: 'Đã vô hiệu hóa', variant: 'dismissed' },
};

const INV_STATUS_LABELS: Record<string, string> = {
  pending: 'Đang chờ',
  accepted: 'Đã chấp nhận',
  expired: 'Hết hạn',
  failed: 'Thất bại',
  revoked: 'Đã thu hồi',
};

export const AccountsPage: React.FC = () => {
  const { showToast } = useAuth();
  const [section, setSection] = useState<'accounts' | 'audit'>('accounts');

  // Accounts state
  const [accounts, setAccounts] = useState<AccountRow[]>([]);
  const [assignableRoles, setAssignableRoles] = useState<UserRole[]>(['employee', 'manager', 'hr']);
  const [canManageAllRoles, setCanManageAllRoles] = useState<boolean>(false);
  const [authMigrationMode, setAuthMigrationMode] = useState<string>('hybrid');
  const [smtpConfigured, setSmtpConfigured] = useState<boolean>(false);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState<string>('');
  const [roleFilter, setRoleFilter] = useState<string>('all');
  const [authStatusFilter, setAuthStatusFilter] = useState<string>('all');

  // Invitation action busy state
  const [busyUserId, setBusyUserId] = useState<string | null>(null);

  // Invitation history modal
  const [historyTarget, setHistoryTarget] = useState<AccountRow | null>(null);
  const [historyItems, setHistoryItems] = useState<InvitationHistoryRow[]>([]);
  const [loadingHistory, setLoadingHistory] = useState<boolean>(false);

  // Revoke invitation modal
  const [revokeTarget, setRevokeTarget] = useState<AccountRow | null>(null);
  const [revoking, setRevoking] = useState<boolean>(false);

  // Change Email modal
  const [emailTarget, setEmailTarget] = useState<AccountRow | null>(null);
  const [newEmail, setNewEmail] = useState<string>('');
  const [savingEmail, setSavingEmail] = useState<boolean>(false);

  // Audit logs state
  const [auditLogs, setAuditLogs] = useState<AuditLogRow[]>([]);
  const [loadingAudit, setLoadingAudit] = useState<boolean>(false);
  const [selectedAudit, setSelectedAudit] = useState<AuditLogRow | null>(null);

  // Create account modal
  const [createOpen, setCreateOpen] = useState<boolean>(false);
  const [employees, setEmployees] = useState<EmployeeLite[]>([]);
  const [createForm, setCreateForm] = useState({
    employee_id: '',
    username: '',
    password: '',
    auth_mode: 'supabase_invite' as 'supabase_invite' | 'legacy',
    role: 'employee' as UserRole,
    must_change_password: true,
  });
  const [creating, setCreating] = useState<boolean>(false);

  // Edit role / reset password modal
  const [editTarget, setEditTarget] = useState<AccountRow | null>(null);
  const [editRole, setEditRole] = useState<UserRole>('employee');
  const [resetPassword, setResetPassword] = useState<string>('');
  const [forceChange, setForceChange] = useState<boolean>(true);
  const [savingEdit, setSavingEdit] = useState<boolean>(false);

  // Lock / Unlock confirm modal
  const [lockTarget, setLockTarget] = useState<AccountRow | null>(null);
  const [togglingLock, setTogglingLock] = useState<boolean>(false);

  const loadAccounts = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (search.trim()) qs.set('search', search.trim());
      if (roleFilter !== 'all') qs.set('role', roleFilter);
      if (authStatusFilter !== 'all') qs.set('auth_status', authStatusFilter);
      const res = await apiFetch<{
        items: AccountRow[];
        can_manage_all_roles?: boolean;
        auth_migration_mode?: string;
        smtp_configured?: boolean;
        assignable_roles?: UserRole[];
      }>(`/accounts?${qs.toString()}`);
      setAccounts(res.items || []);
      setCanManageAllRoles(Boolean(res.can_manage_all_roles));
      if (res.auth_migration_mode) setAuthMigrationMode(res.auth_migration_mode);
      setSmtpConfigured(Boolean(res.smtp_configured));
      if (res.assignable_roles && res.assignable_roles.length > 0) {
        setAssignableRoles(res.assignable_roles);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Không thể tải danh sách tài khoản.');
    } finally {
      setLoading(false);
    }
  }, [search, roleFilter, authStatusFilter]);

  const loadAuditLogs = useCallback(async () => {
    setLoadingAudit(true);
    try {
      const res = await apiFetch<{ items: AuditLogRow[] }>('/audit/activity?limit=80');
      setAuditLogs(res.items || []);
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Không thể tải nhật ký hoạt động.', 'error');
    } finally {
      setLoadingAudit(false);
    }
  }, [showToast]);

  useEffect(() => {
    const timer = setTimeout(() => {
      loadAccounts();
    }, 200);
    return () => clearTimeout(timer);
  }, [loadAccounts]);

  useEffect(() => {
    if (section === 'audit') {
      loadAuditLogs();
    }
  }, [section, loadAuditLogs]);

  const openCreateModal = async () => {
    setCreateOpen(true);
    try {
      const res = await apiFetch<{ items: EmployeeLite[] }>('/accounts/unlinked-employees');
      const available = res.items || [];
      setEmployees(available);
      if (available.length > 0) {
        const first = available[0];
        setCreateForm({
          employee_id: first.employee_id,
          username: first.email || `${first.employee_id.toLowerCase()}@company.vn`,
          password: '',
          auth_mode: 'supabase_invite',
          role: (first.role as UserRole) || 'employee',
          must_change_password: true,
        });
      } else {
        setCreateForm({
          employee_id: '',
          username: '',
          password: '',
          auth_mode: 'supabase_invite',
          role: 'employee',
          must_change_password: true,
        });
      }
    } catch {
      setEmployees([]);
    }
  };

  const handleCreateAccount = async (e: React.FormEvent) => {
    e.preventDefault();
    setCreating(true);
    try {
      const payload: Record<string, unknown> = {
        employee_id: createForm.employee_id.trim().toUpperCase(),
        username: createForm.username.trim().toLowerCase(),
        role: createForm.role,
        auth_mode: createForm.auth_mode,
      };
      if (createForm.auth_mode === 'legacy') {
        payload.password = createForm.password;
        payload.must_change_password = createForm.must_change_password;
      }
      const res = await apiFetch<{
        username: string;
        auth_status?: string;
        invitation?: { sent?: boolean; error?: string } | null;
      }>('/accounts', {
        method: 'POST',
        body: JSON.stringify(payload),
      });

      if (createForm.auth_mode === 'supabase_invite') {
        if (res.invitation?.sent) {
          showToast(`Đã tạo tài khoản ${res.username} và gửi email mời kích hoạt Supabase Auth.`, 'success');
        } else {
          showToast(
            `Đã tạo tài khoản ${res.username}, nhưng gửi email mời thất bại (${res.invitation?.error || 'invite_failed'}).`,
            'error'
          );
        }
      } else {
        showToast(`Đã tạo tài khoản legacy ${res.username} thành công.`, 'success');
      }
      setCreateOpen(false);
      loadAccounts();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Tạo tài khoản thất bại.', 'error');
    } finally {
      setCreating(false);
    }
  };

  const handleSendOrResendInvite = async (acc: AccountRow, isResend: boolean) => {
    setBusyUserId(acc.user_id);
    try {
      const endpoint = isResend
        ? `/accounts/${acc.user_id}/resend-invitation`
        : `/accounts/${acc.user_id}/invite`;
      const res = await apiFetch<{
        sent?: boolean;
        error?: string;
        message?: string;
      }>(endpoint, { method: 'POST' });

      if (res.sent) {
        showToast(
          isResend
            ? `Đã gửi lại email lời mời kích hoạt tới ${acc.username}.`
            : `Đã gửi email lời mời kích hoạt Supabase Auth tới ${acc.username}.`,
          'success'
        );
      } else {
        showToast(
          `Không thể gửi email mời tới ${acc.username}: ${res.error || res.message || 'Lỗi cấu hình Supabase/SMTP.'}`,
          'error'
        );
      }
      loadAccounts();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Gửi lời mời thất bại.', 'error');
    } finally {
      setBusyUserId(null);
    }
  };

  const handleConfirmRevoke = async () => {
    if (!revokeTarget) return;
    setRevoking(true);
    try {
      await apiFetch(`/accounts/${revokeTarget.user_id}/revoke-invitation`, {
        method: 'POST',
        body: JSON.stringify({ delete_pending_auth_user: true }),
      });
      showToast(`Đã thu hồi lời mời kích hoạt của ${revokeTarget.username}.`, 'success');
      setRevokeTarget(null);
      loadAccounts();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Thu hồi lời mời thất bại.', 'error');
    } finally {
      setRevoking(false);
    }
  };

  const openHistoryModal = async (acc: AccountRow) => {
    setHistoryTarget(acc);
    setLoadingHistory(true);
    try {
      const res = await apiFetch<{ items: InvitationHistoryRow[] }>(`/accounts/${acc.user_id}/invitations`);
      setHistoryItems(res.items || []);
    } catch (err) {
      setHistoryItems([]);
      showToast(err instanceof ApiError ? err.message : 'Không thể tải lịch sử lời mời.', 'error');
    } finally {
      setLoadingHistory(false);
    }
  };

  const openEmailChangeModal = (acc: AccountRow) => {
    setEmailTarget(acc);
    setNewEmail(acc.employee_email || acc.username);
  };

  const handleChangeEmail = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!emailTarget) return;
    setSavingEmail(true);
    try {
      const res = await apiFetch<{ message?: string }>(`/accounts/${emailTarget.user_id}/change-email`, {
        method: 'POST',
        body: JSON.stringify({ new_email: newEmail.trim().toLowerCase(), sync_supabase_auth: true }),
      });
      showToast(res.message || `Đã cập nhật email cho ${emailTarget.employee_id}.`, 'success');
      setEmailTarget(null);
      loadAccounts();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Đổi email thất bại.', 'error');
    } finally {
      setSavingEmail(false);
    }
  };

  const openEditModal = (acc: AccountRow) => {
    setEditTarget(acc);
    setEditRole(acc.role);
    setResetPassword('');
    setForceChange(true);
  };

  const handleSaveEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editTarget) return;
    setSavingEdit(true);
    try {
      const body: Record<string, unknown> = { role: editRole };
      if (resetPassword.trim() && editTarget.auth_status !== 'active') {
        body.reset_password = resetPassword.trim();
        body.must_change_password = forceChange;
      }
      await apiFetch(`/accounts/${editTarget.user_id}`, {
        method: 'PATCH',
        body: JSON.stringify(body),
      });
      showToast(`Đã cập nhật tài khoản ${editTarget.username}.`, 'success');
      setEditTarget(null);
      loadAccounts();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Không thể cập nhật tài khoản.', 'error');
    } finally {
      setSavingEdit(false);
    }
  };

  const handleConfirmToggleLock = async () => {
    if (!lockTarget) return;
    const nextActive = lockTarget.is_active !== 1;
    setTogglingLock(true);
    try {
      await apiFetch(`/accounts/${lockTarget.user_id}`, {
        method: 'PATCH',
        body: JSON.stringify({ is_active: nextActive }),
      });
      showToast(
        nextActive
          ? `Đã mở khóa tài khoản ${lockTarget.username}.`
          : `Đã khóa tài khoản ${lockTarget.username}.`,
        'success'
      );
      setLockTarget(null);
      loadAccounts();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Thao tác khóa/mở khóa thất bại.', 'error');
    } finally {
      setTogglingLock(false);
    }
  };

  const accountColumns: ColumnDef<AccountRow>[] = [
    {
      key: 'employee_id',
      header: 'Mã NV',
      render: (r) => (
        <div>
          <span className="font-mono font-semibold text-brand-navy">{r.employee_id}</span>
          <p className="text-[10px] text-slate-400">{r.user_id}</p>
        </div>
      ),
    },
    {
      key: 'full_name',
      header: 'Họ tên',
      render: (r) => (
        <div>
          <p className="font-medium text-slate-900">{r.full_name}</p>
          <p className="text-[11px] text-slate-500">{r.department_name}</p>
        </div>
      ),
    },
    {
      key: 'email',
      header: 'Email',
      render: (r) => (
        <div>
          <p className="font-mono text-xs text-slate-900">{r.username}</p>
          {r.email_mismatch && (
            <span className="inline-flex items-center gap-1 mt-0.5 px-1.5 py-0.5 rounded bg-amber-50 border border-amber-200 text-[10px] font-medium text-amber-800">
              <AlertTriangle className="w-3 h-3" /> Lệch hồ sơ: {r.employee_email}
            </span>
          )}
        </div>
      ),
    },
    {
      key: 'role',
      header: 'Vai trò',
      render: (r) => (
        <StatusBadge
          label={ROLE_LABELS[r.role] || r.role}
          variant={
            r.role === 'admin'
              ? 'high'
              : r.role === 'executive'
                ? 'medium'
                : r.role === 'hr'
                  ? 'approved'
                  : r.role === 'manager'
                    ? 'info'
                    : 'dismissed'
          }
        />
      ),
    },
    {
      key: 'auth_provider',
      header: 'Auth Provider',
      render: (r) => {
        const isSb = r.auth_provider === 'supabase' || Boolean(r.auth_user_id);
        return (
          <StatusBadge
            label={isSb ? 'Supabase Auth' : 'Legacy'}
            variant={isSb ? 'approved' : 'info'}
          />
        );
      },
    },
    {
      key: 'auth_status',
      header: 'Trạng thái TK',
      render: (r) => {
        const statusKey = r.is_active !== 1 ? 'disabled' : r.auth_status || 'legacy';
        const meta = AUTH_STATUS_META[statusKey] || { label: statusKey, variant: 'info' as const };
        return (
          <div className="space-y-0.5">
            <StatusBadge label={meta.label} variant={meta.variant} />
            {r.is_active !== 1 && (
              <p className="text-[10px] text-brand-red font-medium">Đang bị khóa</p>
            )}
          </div>
        );
      },
    },
    {
      key: 'invitation',
      header: 'Lời mời',
      render: (r) => {
        const inv = r.latest_invitation;
        if (!inv && !r.invited_at) {
          return <span className="text-[11px] text-slate-400">Chưa gửi</span>;
        }
        const stLabel = inv ? INV_STATUS_LABELS[inv.invitation_status] || inv.invitation_status : 'Đã mời';
        return (
          <div className="text-[11px] space-y-0.5">
            <p className="font-medium text-slate-700">
              {stLabel}
              {inv && inv.resend_count > 0 ? ` (gửi lại ${inv.resend_count}x)` : ''}
            </p>
            {(inv?.sent_at || r.invited_at) && (
              <p className="text-[10px] text-slate-500">Gửi: {inv?.sent_at || r.invited_at}</p>
            )}
            {(inv?.last_error || r.auth_last_error) && (
              <p className="text-[10px] text-brand-red max-w-[180px] truncate" title={inv?.last_error || r.auth_last_error || ''}>
                {inv?.last_error || r.auth_last_error}
              </p>
            )}
          </div>
        );
      },
    },
    {
      key: 'last_login_at',
      header: 'Đăng nhập gần nhất',
      render: (r) => <span className="text-[11px] text-slate-600">{r.last_login_at || 'Chưa đăng nhập'}</span>,
    },
    {
      key: 'actions',
      header: 'Thao tác',
      render: (r) => {
        const isBusy = busyUserId === r.user_id;
        const st = r.auth_status || 'legacy';
        const canInvite = r.is_active === 1 && st !== 'active';
        const isPending = st === 'invitation_pending';
        return (
          <div className="flex flex-wrap items-center gap-1">
            {canInvite && (
              <button
                type="button"
                disabled={isBusy}
                onClick={() => handleSendOrResendInvite(r, isPending)}
                className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-blue-200 bg-blue-50 text-[11px] font-medium text-brand-blue hover:bg-blue-100 disabled:opacity-50"
              >
                {isPending ? <RefreshCw className="w-3 h-3" /> : <Send className="w-3 h-3" />}
                {isBusy ? 'Đang gửi...' : isPending ? 'Gửi lại' : 'Gửi lời mời'}
              </button>
            )}
            {isPending && (
              <button
                type="button"
                onClick={() => setRevokeTarget(r)}
                className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-amber-200 bg-amber-50 text-[11px] font-medium text-amber-800 hover:bg-amber-100"
              >
                <Ban className="w-3 h-3" /> Thu hồi
              </button>
            )}
            <button
              type="button"
              onClick={() => openHistoryModal(r)}
              title="Xem lịch sử lời mời"
              className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-brand-border bg-white text-[11px] font-medium text-slate-600 hover:bg-slate-50"
            >
              <History className="w-3 h-3" /> Lịch sử
            </button>
            <button
              type="button"
              onClick={() => openEmailChangeModal(r)}
              title="Đổi / Đồng bộ email"
              className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-brand-border bg-white text-[11px] font-medium text-slate-600 hover:bg-slate-50"
            >
              <Mail className="w-3 h-3" /> Email
            </button>
            <button
              type="button"
              onClick={() => openEditModal(r)}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-brand-border bg-white text-[11px] font-medium text-slate-700 hover:bg-slate-50"
            >
              <KeyRound className="w-3 h-3" /> Quyền
            </button>
            <button
              type="button"
              onClick={() => setLockTarget(r)}
              className={`inline-flex items-center gap-1 px-2 py-1 rounded-md border text-[11px] font-medium ${
                r.is_active === 1
                  ? 'border-red-200 bg-red-50 text-brand-red hover:bg-red-100'
                  : 'border-emerald-200 bg-emerald-50 text-brand-green hover:bg-emerald-100'
              }`}
            >
              {r.is_active === 1 ? (
                <>
                  <Lock className="w-3 h-3" /> Khóa
                </>
              ) : (
                <>
                  <Unlock className="w-3 h-3" /> Mở khóa
                </>
              )}
            </button>
          </div>
        );
      },
    },
  ];

  const auditColumns: ColumnDef<AuditLogRow>[] = [
    { key: 'created_at', header: 'Thời gian' },
    { key: 'actor_username', header: 'Người thực hiện', render: (r) => r.actor_username || r.actor_user_id },
    { key: 'action', header: 'Hành động', render: (r) => <StatusBadge label={r.action} variant="info" /> },
    { key: 'entity_type', header: 'Loại đối tượng' },
    { key: 'entity_id', header: 'Mã đối tượng', render: (r) => <span className="font-mono text-[11px]">{r.entity_id}</span> },
    {
      key: 'detail',
      header: 'Chi tiết thay đổi',
      render: (r) => (
        <button
          type="button"
          onClick={() => setSelectedAudit(r)}
          className="text-brand-blue hover:underline font-medium"
        >
          Xem JSON
        </button>
      ),
    },
  ];

  return (
    <div className="space-y-5">
      {/* Header & Section Switcher */}
      <div className="rounded-card border border-brand-border bg-white p-5 shadow-sm flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-brand-navy/10 text-brand-navy flex items-center justify-center">
            <UserCog className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-lg font-bold text-slate-900">Quản lý tài khoản & Supabase Auth RBAC</h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Cấp tài khoản nhân viên, gửi/thu hồi lời mời kích hoạt Supabase Auth, phân quyền vai trò và tra cứu nhật ký audit.
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setSection('accounts')}
            className={`px-3.5 py-2 rounded-lg text-xs font-semibold transition-colors ${
              section === 'accounts' ? 'bg-brand-navy text-white' : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
            }`}
          >
            Tài khoản ({accounts.length})
          </button>
          <button
            type="button"
            onClick={() => setSection('audit')}
            className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-semibold transition-colors ${
              section === 'audit' ? 'bg-brand-navy text-white' : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
            }`}
          >
            <Activity className="w-3.5 h-3.5" />
            Nhật ký hoạt động
          </button>
          {canManageAllRoles && (
            <Link
              to="/admin/accounts/migration"
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-brand-blue bg-blue-50 text-brand-blue text-xs font-semibold hover:bg-blue-100"
            >
              <ArrowRightLeft className="w-3.5 h-3.5" />
              Di chuyển Supabase Auth
            </Link>
          )}
          {section === 'accounts' && (
            <button
              type="button"
              onClick={openCreateModal}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-brand-blue text-white text-xs font-semibold hover:bg-blue-700"
            >
              <Plus className="w-4 h-4" />
              Tạo tài khoản
            </button>
          )}
        </div>
      </div>

      {/* Security & Migration Mode Banner */}
      <div className="rounded-lg border border-amber-200 bg-amber-50/60 px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs text-amber-900">
        <div className="flex items-center gap-2.5">
          <ShieldAlert className="w-4 h-4 text-brand-amber shrink-0" />
          <span>
            Chế độ xác thực: <strong>{authMigrationMode}</strong> •{' '}
            {smtpConfigured
              ? 'Custom SMTP đã cấu hình.'
              : 'Chưa đánh dấu Custom SMTP (Supabase built-in email có giới hạn tốc độ gửi).'}
          </span>
        </div>
      </div>

      {section === 'accounts' ? (
        <>
          <FilterBar
            searchPlaceholder="Tìm theo email, mã NV hoặc họ tên..."
            searchValue={search}
            onSearchChange={setSearch}
            selectLabel="Vai trò"
            selectValue={roleFilter}
            onSelectChange={setRoleFilter}
            selectOptions={[
              { value: 'all', label: 'Tất cả vai trò' },
              ...(canManageAllRoles
                ? [
                    { value: 'admin', label: 'Quản trị hệ thống (Admin)' },
                    { value: 'executive', label: 'Cấp lãnh đạo (Executive)' },
                  ]
                : []),
              { value: 'hr', label: 'Nhân sự (HR)' },
              { value: 'manager', label: 'Trưởng phòng' },
              { value: 'employee', label: 'Nhân viên' },
            ]}
            actions={
              <select
                aria-label="Lọc theo trạng thái Auth"
                value={authStatusFilter}
                onChange={(e) => setAuthStatusFilter(e.target.value)}
                className="px-3 py-2 text-xs rounded-lg border border-brand-border bg-brand-bg/60 text-slate-700"
              >
                <option value="all">Tất cả trạng thái Auth</option>
                <option value="active">Đã kích hoạt (Supabase)</option>
                <option value="invitation_pending">Đang chờ kích hoạt</option>
                <option value="invite_failed">Gửi lời mời lỗi</option>
                <option value="invite_expired">Lời mời hết hạn</option>
                <option value="legacy">Legacy nội bộ</option>
                <option value="disabled">Đã vô hiệu hóa</option>
              </select>
            }
          />

          {loading && <LoadingSkeleton rows={5} />}
          {!loading && error && <ErrorState message={error} onRetry={loadAccounts} />}
          {!loading && !error && (
            <DataTable
              columns={accountColumns}
              data={accounts}
              rowKey={(r) => r.user_id}
              emptyTitle="Không tìm thấy tài khoản phù hợp"
            />
          )}
        </>
      ) : (
        <>
          {loadingAudit ? (
            <LoadingSkeleton rows={5} />
          ) : (
            <DataTable
              columns={auditColumns}
              data={auditLogs}
              rowKey={(r) => String(r.id)}
              emptyTitle="Chưa có nhật ký hoạt động nào"
            />
          )}
        </>
      )}

      {/* Create Account Modal */}
      {createOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="w-full max-w-md rounded-card border border-brand-border bg-white p-6 shadow-xl">
            <div className="flex items-center justify-between pb-3 border-b border-brand-border">
              <h3 className="text-base font-bold text-slate-900">Tạo tài khoản đăng nhập mới</h3>
              <button type="button" onClick={() => setCreateOpen(false)} className="text-slate-400 hover:text-slate-700">
                <X className="w-5 h-5" />
              </button>
            </div>
            <form onSubmit={handleCreateAccount} className="mt-4 space-y-3.5 text-xs">
              <div>
                <label className="block font-medium text-slate-700 mb-1">Nhân viên liên kết *</label>
                {employees.length > 0 ? (
                  <select
                    required
                    value={createForm.employee_id}
                    onChange={(e) => {
                      const empId = e.target.value;
                      const picked = employees.find((item) => item.employee_id === empId);
                      const pickedRole = (picked?.role as UserRole) || 'employee';
                      setCreateForm({
                        ...createForm,
                        employee_id: empId,
                        username: picked?.email || `${empId.toLowerCase()}@company.vn`,
                        role: assignableRoles.includes(pickedRole) ? pickedRole : assignableRoles[0] || 'employee',
                      });
                    }}
                    className="w-full px-3 py-2 rounded-lg border border-brand-border bg-white"
                  >
                    {employees.map((e) => (
                      <option key={e.employee_id} value={e.employee_id}>
                        {e.employee_id} – {e.full_name} ({e.department_name})
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    type="text"
                    required
                    value={createForm.employee_id}
                    onChange={(e) => setCreateForm({ ...createForm, employee_id: e.target.value })}
                    placeholder="Nhập mã NV chưa có tài khoản (VD: NV081)"
                    className="w-full px-3 py-2 rounded-lg border border-brand-border"
                  />
                )}
              </div>

              <div>
                <label className="block font-medium text-slate-700 mb-1">Email đăng nhập *</label>
                <input
                  type="email"
                  required
                  value={createForm.username}
                  onChange={(e) => setCreateForm({ ...createForm, username: e.target.value })}
                  placeholder="nv081@company.vn"
                  className="w-full px-3 py-2 rounded-lg border border-brand-border"
                />
              </div>

              <div>
                <label className="block font-medium text-slate-700 mb-1">Vai trò truy cập (RBAC) *</label>
                <select
                  value={createForm.role}
                  onChange={(e) => setCreateForm({ ...createForm, role: e.target.value as UserRole })}
                  className="w-full px-3 py-2 rounded-lg border border-brand-border bg-white"
                >
                  {assignableRoles.map((rCode) => (
                    <option key={rCode} value={rCode}>
                      {ROLE_LABELS[rCode] || rCode} ({rCode})
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block font-medium text-slate-700 mb-1">Phương thức cấp tài khoản</label>
                <select
                  value={createForm.auth_mode}
                  onChange={(e) =>
                    setCreateForm({
                      ...createForm,
                      auth_mode: e.target.value as 'supabase_invite' | 'legacy',
                    })
                  }
                  className="w-full px-3 py-2 rounded-lg border border-brand-border bg-white"
                >
                  <option value="supabase_invite">Supabase Auth — Gửi email mời tự đặt mật khẩu (Khuyến nghị)</option>
                  {authMigrationMode === 'hybrid' && (
                    <option value="legacy">Legacy nội bộ (Tạm thời trong chế độ hybrid)</option>
                  )}
                </select>
              </div>

              {createForm.auth_mode === 'legacy' ? (
                <>
                  <div>
                    <label className="block font-medium text-slate-700 mb-1">Mật khẩu tạm thời (≥ 6 ký tự) *</label>
                    <input
                      type="password"
                      required
                      minLength={6}
                      value={createForm.password}
                      onChange={(e) => setCreateForm({ ...createForm, password: e.target.value })}
                      placeholder="Nhập mật khẩu khởi tạo"
                      className="w-full px-3 py-2 rounded-lg border border-brand-border"
                    />
                  </div>
                  <label className="flex items-center gap-2 text-slate-700">
                    <input
                      type="checkbox"
                      checked={createForm.must_change_password}
                      onChange={(e) => setCreateForm({ ...createForm, must_change_password: e.target.checked })}
                    />
                    <span>Yêu cầu đổi mật khẩu ở lần đăng nhập đầu tiên</span>
                  </label>
                </>
              ) : (
                <div className="rounded-lg border border-blue-200 bg-blue-50/70 px-3 py-2 text-[11px] text-brand-navy">
                  Không lưu mật khẩu tạm thời trong database. Nhân viên sẽ nhận email kích hoạt từ Supabase Auth và tự đặt mật khẩu bảo mật.
                </div>
              )}

              <div className="pt-3 flex justify-end gap-2 border-t border-brand-border">
                <button
                  type="button"
                  onClick={() => setCreateOpen(false)}
                  className="px-4 py-2 rounded-lg border border-brand-border text-slate-700"
                >
                  Hủy
                </button>
                <button
                  type="submit"
                  disabled={creating}
                  className="px-4 py-2 rounded-lg bg-brand-blue text-white font-semibold hover:bg-blue-700 disabled:opacity-50"
                >
                  {creating ? 'Đang xử lý...' : createForm.auth_mode === 'supabase_invite' ? 'Tạo & Gửi lời mời' : 'Tạo tài khoản'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Invitation History Modal */}
      {historyTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="w-full max-w-2xl rounded-card border border-brand-border bg-white p-6 shadow-xl max-h-[85vh] overflow-y-auto">
            <div className="flex items-center justify-between pb-3 border-b border-brand-border">
              <div>
                <h3 className="text-base font-bold text-slate-900">
                  Lịch sử lời mời kích hoạt — {historyTarget.employee_id}
                </h3>
                <p className="text-xs text-slate-500">
                  {historyTarget.full_name} ({historyTarget.username})
                </p>
              </div>
              <button type="button" onClick={() => setHistoryTarget(null)} className="text-slate-400 hover:text-slate-700">
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="mt-4">
              {loadingHistory ? (
                <LoadingSkeleton rows={3} />
              ) : historyItems.length === 0 ? (
                <p className="text-xs text-slate-500 py-6 text-center">
                  Tài khoản này chưa có lịch sử gửi email lời mời kích hoạt nào.
                </p>
              ) : (
                <div className="space-y-2.5 text-xs">
                  {historyItems.map((inv) => (
                    <div
                      key={inv.invitation_id}
                      className="rounded-lg border border-brand-border bg-slate-50/70 p-3 space-y-1"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono font-semibold text-slate-900">
                          #{inv.invitation_id} • {inv.email}
                        </span>
                        <StatusBadge
                          label={INV_STATUS_LABELS[inv.invitation_status] || inv.invitation_status}
                          variant={
                            inv.invitation_status === 'accepted'
                              ? 'approved'
                              : inv.invitation_status === 'failed'
                                ? 'rejected'
                                : inv.invitation_status === 'pending'
                                  ? 'pending'
                                  : 'dismissed'
                          }
                        />
                      </div>
                      <p className="text-[11px] text-slate-600">
                        Người gửi: <strong>{inv.invited_by_username || 'Hệ thống'}</strong> • Gửi lúc:{' '}
                        {inv.sent_at || '—'} • Hết hạn: {inv.expires_at || '—'} • Số lần gửi lại: {inv.resend_count}
                      </p>
                      {inv.accepted_at && (
                        <p className="text-[11px] text-brand-green">Đã kích hoạt lúc: {inv.accepted_at}</p>
                      )}
                      {inv.revoked_at && (
                        <p className="text-[11px] text-amber-800">Đã thu hồi lúc: {inv.revoked_at}</p>
                      )}
                      {inv.last_error && (
                        <p className="text-[11px] text-brand-red">Lỗi: {inv.last_error}</p>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Explicit Change Email Modal */}
      {emailTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="w-full max-w-md rounded-card border border-brand-border bg-white p-6 shadow-xl">
            <div className="flex items-center justify-between pb-3 border-b border-brand-border">
              <h3 className="text-base font-bold text-slate-900">Đổi & Đồng bộ email tài khoản</h3>
              <button type="button" onClick={() => setEmailTarget(null)} className="text-slate-400 hover:text-slate-700">
                <X className="w-5 h-5" />
              </button>
            </div>
            <form onSubmit={handleChangeEmail} className="mt-4 space-y-3.5 text-xs">
              <p className="text-slate-600 leading-relaxed">
                Thao tác này đồng bộ email giữa <code>employees.email</code>, <code>users.username</code> và{' '}
                <code>Supabase Auth</code> (yêu cầu xác minh email mới nếu đã liên kết).
              </p>
              <div>
                <label className="block font-medium text-slate-700 mb-1">Email mới *</label>
                <input
                  type="email"
                  required
                  value={newEmail}
                  onChange={(e) => setNewEmail(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg border border-brand-border"
                />
              </div>
              <div className="pt-3 flex justify-end gap-2 border-t border-brand-border">
                <button
                  type="button"
                  onClick={() => setEmailTarget(null)}
                  className="px-4 py-2 rounded-lg border border-brand-border text-slate-700"
                >
                  Hủy
                </button>
                <button
                  type="submit"
                  disabled={savingEmail}
                  className="px-4 py-2 rounded-lg bg-brand-blue text-white font-semibold hover:bg-blue-700 disabled:opacity-50"
                >
                  {savingEmail ? 'Đang đồng bộ...' : 'Lưu & Đồng bộ email'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Edit Role / Reset Password Modal */}
      {editTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="w-full max-w-md rounded-card border border-brand-border bg-white p-6 shadow-xl">
            <div className="flex items-center justify-between pb-3 border-b border-brand-border">
              <h3 className="text-base font-bold text-slate-900">Phân quyền & Bảo mật tài khoản</h3>
              <button type="button" onClick={() => setEditTarget(null)} className="text-slate-400 hover:text-slate-700">
                <X className="w-5 h-5" />
              </button>
            </div>
            <p className="mt-2 text-xs text-slate-600">
              Tài khoản: <strong className="font-mono text-slate-900">{editTarget.username}</strong> ({editTarget.full_name})
            </p>
            <form onSubmit={handleSaveEdit} className="mt-4 space-y-3.5 text-xs">
              <div>
                <label className="block font-medium text-slate-700 mb-1">Vai trò truy cập (RBAC)</label>
                <select
                  value={editRole}
                  onChange={(e) => setEditRole(e.target.value as UserRole)}
                  className="w-full px-3 py-2 rounded-lg border border-brand-border bg-white"
                >
                  {assignableRoles.map((rCode) => (
                    <option key={rCode} value={rCode}>
                      {ROLE_LABELS[rCode] || rCode} ({rCode})
                    </option>
                  ))}
                </select>
              </div>

              {editTarget.auth_status === 'active' ? (
                <div className="rounded-lg border border-blue-200 bg-blue-50/70 px-3 py-2.5 text-[11px] text-brand-navy">
                  Tài khoản này đã chuyển sang <strong>Supabase Auth</strong>. Mật khẩu không được lưu hay đặt lại cục bộ — nhân viên có thể tự đặt lại qua trang <strong>Quên mật khẩu</strong>.
                </div>
              ) : (
                <>
                  <div>
                    <label className="block font-medium text-slate-700 mb-1">
                      Đặt lại mật khẩu legacy (bỏ trống nếu không đổi)
                    </label>
                    <input
                      type="password"
                      minLength={6}
                      value={resetPassword}
                      onChange={(e) => setResetPassword(e.target.value)}
                      placeholder="Nhập mật khẩu mới ≥ 6 ký tự"
                      className="w-full px-3 py-2 rounded-lg border border-brand-border"
                    />
                  </div>
                  {resetPassword.trim().length > 0 && (
                    <label className="flex items-center gap-2 text-slate-700">
                      <input
                        type="checkbox"
                        checked={forceChange}
                        onChange={(e) => setForceChange(e.target.checked)}
                      />
                      <span>Yêu cầu người dùng đổi lại mật khẩu sau khi đăng nhập</span>
                    </label>
                  )}
                </>
              )}

              <div className="pt-3 flex justify-end gap-2 border-t border-brand-border">
                <button
                  type="button"
                  onClick={() => setEditTarget(null)}
                  className="px-4 py-2 rounded-lg border border-brand-border text-slate-700"
                >
                  Hủy
                </button>
                <button
                  type="submit"
                  disabled={savingEdit}
                  className="px-4 py-2 rounded-lg bg-brand-navy text-white font-semibold hover:bg-slate-800 disabled:opacity-50"
                >
                  {savingEdit ? 'Đang lưu...' : 'Lưu cập nhật'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Audit Detail JSON Modal */}
      {selectedAudit && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="w-full max-w-lg rounded-card border border-brand-border bg-white p-6 shadow-xl space-y-3">
            <div className="flex items-center justify-between pb-2 border-b border-brand-border">
              <h3 className="text-sm font-bold text-slate-900">
                Chi tiết nhật ký #{selectedAudit.id} ({selectedAudit.action})
              </h3>
              <button type="button" onClick={() => setSelectedAudit(null)} className="text-slate-400 hover:text-slate-700">
                <X className="w-5 h-5" />
              </button>
            </div>
            <div className="text-xs space-y-2">
              <p>
                <strong>Người thực hiện:</strong> {selectedAudit.actor_username || selectedAudit.actor_user_id} •{' '}
                <strong>Thời gian:</strong> {selectedAudit.created_at}
              </p>
              <div>
                <p className="font-semibold text-slate-700 mb-1">Trước thay đổi (before_json):</p>
                <pre className="p-2.5 rounded-lg bg-slate-50 border border-brand-border overflow-x-auto text-[11px]">
                  {selectedAudit.before_json || 'null'}
                </pre>
              </div>
              <div>
                <p className="font-semibold text-slate-700 mb-1">Sau thay đổi (after_json):</p>
                <pre className="p-2.5 rounded-lg bg-slate-50 border border-brand-border overflow-x-auto text-[11px]">
                  {selectedAudit.after_json || 'null'}
                </pre>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Revoke Pending Invitation Confirm Modal */}
      <ConfirmModal
        isOpen={Boolean(revokeTarget)}
        title={`Thu hồi lời mời của ${revokeTarget?.username}?`}
        description="Lời mời đang chờ sẽ bị vô hiệu hóa và tài khoản Supabase Auth chưa xác nhận (nếu có) sẽ được dọn sạch an toàn. Hồ sơ nhân viên và tài khoản nội bộ vẫn được bảo toàn."
        confirmLabel="Xác nhận thu hồi"
        isDanger
        isLoading={revoking}
        onConfirm={handleConfirmRevoke}
        onCancel={() => setRevokeTarget(null)}
      />

      {/* Lock / Unlock Confirm Modal */}
      <ConfirmModal
        isOpen={Boolean(lockTarget)}
        title={
          lockTarget?.is_active === 1
            ? `Khóa tài khoản ${lockTarget.username}?`
            : `Mở khóa tài khoản ${lockTarget?.username}?`
        }
        description={
          lockTarget?.is_active === 1
            ? `Tài khoản ${lockTarget.username} sẽ lập tức không thể đăng nhập hoặc gọi API (đồng thời khóa trên Supabase Auth nếu đã liên kết). Hệ thống từ chối nếu đây là tài khoản Admin hoặc HR hoạt động cuối cùng.`
            : `Khôi phục quyền đăng nhập cho tài khoản ${lockTarget?.username}.`
        }
        confirmLabel={lockTarget?.is_active === 1 ? 'Xác nhận khóa' : 'Xác nhận mở khóa'}
        isDanger={lockTarget?.is_active === 1}
        isLoading={togglingLock}
        onConfirm={handleConfirmToggleLock}
        onCancel={() => setLockTarget(null)}
      />
    </div>
  );
};
