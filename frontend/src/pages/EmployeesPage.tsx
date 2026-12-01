import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Eye,
  Info,
  Lock,
  Pencil,
  Plus,
  Power,
  ShieldCheck,
  Sparkles,
  UserPlus,
  Users,
  X,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { hasAnyPermission, hasPermission } from '../config/navigation';
import { apiFetch, ApiError } from '../lib/api';
import { PermissionGuard } from '../components/layout/PermissionGuard';
import { FilterBar } from '../components/ui/FilterBar';
import { ColumnDef, DataTable } from '../components/ui/DataTable';
import { StatusBadge } from '../components/ui/StatusBadge';
import { ConfirmModal } from '../components/ui/ConfirmModal';
import { LoadingSkeleton } from '../components/ui/LoadingSkeleton';
import { ErrorState } from '../components/ui/ErrorState';
import { PageHeader } from '../components/ui/Card';
import { Button } from '../components/ui/Button';
import { UserRole } from '../types/navigation';
import {
  ALL_POSITION_SUGGESTIONS,
  AssignableBusinessRole,
  findRecommendedManager,
  formatManagerOptionLabel,
  HR_ASSIGNABLE_ROLES,
  ManagerOption,
  POSITION_SUGGESTIONS_BY_DEPT,
  ROLE_METADATA,
  suggestRoleFromPosition,
} from '../utils/employeeFormHelpers';

interface DepartmentItem {
  department_id: string;
  name: string;
}

interface EmployeeRow {
  employee_id: string;
  full_name: string;
  department_id: string;
  department_name: string;
  position: string;
  manager_id: string | null;
  manager_name: string | null;
  start_date: string;
  annual_leave_balance: number;
  used_annual_leave: number;
  remaining_annual_leave: number;
  role: UserRole;
  employment_status: 'active' | 'inactive' | 'terminated';
  email: string | null;
  phone: string | null;
}

interface EmployeeFormState {
  employee_id: string;
  full_name: string;
  department_id: string;
  position: string;
  manager_id: string;
  start_date: string;
  annual_leave_balance: number;
  role: UserRole;
  email: string;
  phone: string;
  create_account_and_invite: boolean;
}

const INITIAL_FORM: EmployeeFormState = {
  employee_id: '',
  full_name: '',
  department_id: 'DEPT_TECH',
  position: '',
  manager_id: '',
  start_date: '2026-11-01',
  annual_leave_balance: 12,
  role: 'employee',
  email: '',
  phone: '',
  create_account_and_invite: true,
};

export const EmployeesPage: React.FC = () => {
  const { user, showToast } = useAuth();
  const canFilterAllDepts = hasAnyPermission(user, ['employee.read.all', 'employee.manage']);
  const canManageSystemRoles = hasPermission(user, 'role.manage');

  const [departments, setDepartments] = useState<DepartmentItem[]>([]);
  const [items, setItems] = useState<EmployeeRow[]>([]);
  const [canEdit, setCanEdit] = useState<boolean>(false);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const [search, setSearch] = useState<string>('');
  const [deptFilter, setDeptFilter] = useState<string>('');
  const [statusFilter, setStatusFilter] = useState<string>('all');

  // Create / Edit Modal
  const [modalOpen, setModalOpen] = useState<boolean>(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [form, setForm] = useState<EmployeeFormState>(INITIAL_FORM);
  const [submitting, setSubmitting] = useState<boolean>(false);

  // Sprint 2: Auto-ID & Direct Managers state
  const [loadingNextId, setLoadingNextId] = useState<boolean>(false);
  const [managers, setManagers] = useState<ManagerOption[]>([]);
  const [loadingManagers, setLoadingManagers] = useState<boolean>(false);
  const [managerManuallyChanged, setManagerManuallyChanged] = useState<boolean>(false);

  // Deactivate / Reactivate Confirm Modal
  const [toggleTarget, setToggleTarget] = useState<EmployeeRow | null>(null);
  const [toggling, setToggling] = useState<boolean>(false);

  useEffect(() => {
    apiFetch<{ items: DepartmentItem[] }>('/departments')
      .then((res) => setDepartments(res.items || []))
      .catch(() => {
        // ignore
      });
  }, []);

  const loadEmployees = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (search.trim()) qs.set('search', search.trim());
      if (canFilterAllDepts && deptFilter) qs.set('department_id', deptFilter);
      if (statusFilter !== 'all') qs.set('employment_status', statusFilter);

      const res = await apiFetch<{ total: number; can_edit: boolean; items: EmployeeRow[] }>(
        `/employees?${qs.toString()}`
      );
      setItems(res.items || []);
      setCanEdit(Boolean(res.can_edit) && hasPermission(user, 'employee.manage'));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Không thể tải danh sách nhân viên.');
    } finally {
      setLoading(false);
    }
  }, [search, canFilterAllDepts, deptFilter, statusFilter, user]);

  useEffect(() => {
    const timer = setTimeout(() => {
      loadEmployees();
    }, 200);
    return () => clearTimeout(timer);
  }, [loadEmployees]);

  const fetchEligibleManagers = useCallback(async (excludeEmpId?: string | null): Promise<ManagerOption[]> => {
    setLoadingManagers(true);
    try {
      const qs = new URLSearchParams();
      if (excludeEmpId) qs.set('exclude_employee_id', excludeEmpId);
      const queryStr = qs.toString() ? `?${qs.toString()}` : '';
      const res = await apiFetch<{ items: ManagerOption[] }>(`/employees/managers${queryStr}`);
      const list = res.items || [];
      setManagers(list);
      return list;
    } catch {
      setManagers([]);
      return [];
    } finally {
      setLoadingManagers(false);
    }
  }, []);

  const openCreateModal = async () => {
    const defaultDept = departments[0]?.department_id || 'DEPT_TECH';
    setEditingId(null);
    setManagerManuallyChanged(false);
    setForm({
      ...INITIAL_FORM,
      department_id: defaultDept,
    });
    setModalOpen(true);

    setLoadingNextId(true);
    const [nextRes, mgrList] = await Promise.all([
      apiFetch<{ next_employee_id: string }>('/employees/next-id').catch(() => null),
      fetchEligibleManagers(null),
    ]);
    setLoadingNextId(false);

    const recommendedMgr = findRecommendedManager(mgrList, defaultDept, 'employee', nextRes?.next_employee_id);
    setForm((prev) => ({
      ...prev,
      employee_id: nextRes?.next_employee_id || prev.employee_id,
      manager_id: recommendedMgr ? recommendedMgr.employee_id : prev.manager_id,
    }));
  };

  const openEditModal = async (emp: EmployeeRow) => {
    setEditingId(emp.employee_id);
    setManagerManuallyChanged(true);
    setForm({
      employee_id: emp.employee_id,
      full_name: emp.full_name,
      department_id: emp.department_id,
      position: emp.position,
      manager_id: emp.manager_id || '',
      start_date: emp.start_date,
      annual_leave_balance: emp.annual_leave_balance,
      role: emp.role,
      email: emp.email || '',
      phone: emp.phone || '',
      create_account_and_invite: false,
    });
    setModalOpen(true);
    await fetchEligibleManagers(emp.employee_id);
  };

  // Eligible managers excluding self (defense-in-depth on frontend)
  const selfExcludedId = (editingId || form.employee_id || '').trim().toUpperCase();
  const selectableManagers = useMemo(
    () => managers.filter((m) => m.employee_id.toUpperCase() !== selfExcludedId),
    [managers, selfExcludedId]
  );

  const recommendedManager = useMemo(
    () => findRecommendedManager(selectableManagers, form.department_id, form.role, selfExcludedId),
    [selectableManagers, form.department_id, form.role, selfExcludedId]
  );

  const otherManagers = useMemo(
    () =>
      selectableManagers.filter(
        (m) => !recommendedManager || m.employee_id !== recommendedManager.employee_id
      ),
    [selectableManagers, recommendedManager]
  );

  // Position suggestions prioritized by selected department
  const departmentPositionSuggestions = useMemo(() => {
    const deptList = POSITION_SUGGESTIONS_BY_DEPT[form.department_id] || [];
    const rest = ALL_POSITION_SUGGESTIONS.filter((p) => !deptList.includes(p));
    return [...deptList, ...rest];
  }, [form.department_id]);

  // Role suggestion based on job title (NEVER auto-mutates form.role!)
  const roleSuggestion = useMemo(() => suggestRoleFromPosition(form.position), [form.position]);

  const handleDepartmentChange = (nextDeptId: string) => {
    setForm((prev) => {
      const next: EmployeeFormState = { ...prev, department_id: nextDeptId };
      if (!editingId && !managerManuallyChanged) {
        const rec = findRecommendedManager(selectableManagers, nextDeptId, prev.role, selfExcludedId);
        next.manager_id = rec ? rec.employee_id : '';
      }
      return next;
    });
  };

  const handleRoleChange = (nextRole: AssignableBusinessRole) => {
    setForm((prev) => {
      const next: EmployeeFormState = { ...prev, role: nextRole };
      if (!editingId && !managerManuallyChanged) {
        const rec = findRecommendedManager(selectableManagers, prev.department_id, nextRole, selfExcludedId);
        next.manager_id = rec ? rec.employee_id : '';
      }
      return next;
    });
  };

  const handleSaveEmployee = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      if (editingId) {
        // Sprint 1 & 2 security rule: role is NEVER sent/changed via employee profile PATCH
        const updated = await apiFetch<{
          status: string;
          email_mismatch?: boolean;
          email_mismatch_warning?: string | null;
        }>(`/employees/${editingId}`, {
          method: 'PATCH',
          body: JSON.stringify({
            full_name: form.full_name.trim(),
            department_id: form.department_id,
            position: form.position.trim(),
            manager_id: form.manager_id.trim() || null,
            annual_leave_balance: Number(form.annual_leave_balance),
            email: form.email.trim() || null,
            phone: form.phone.trim() || null,
          }),
        });
        if (updated?.email_mismatch && updated.email_mismatch_warning) {
          showToast(updated.email_mismatch_warning, 'info');
        } else {
          showToast(`Đã cập nhật hồ sơ nhân viên ${editingId}.`, 'success');
        }
      } else {
        // Omit employee_id so backend atomically allocates a collision-free NVxxx ID
        const created = await apiFetch<{
          status: string;
          employee_id: string;
          email?: string | null;
          account?: {
            account_created?: boolean;
            status?: string;
            auth_status?: string;
            message?: string;
          };
          invitation?: {
            sent?: boolean;
            status?: string;
            error?: string;
          } | null;
        }>('/employees', {
          method: 'POST',
          body: JSON.stringify({
            full_name: form.full_name.trim(),
            department_id: form.department_id,
            position: form.position.trim(),
            manager_id: form.manager_id.trim() || null,
            start_date: form.start_date,
            annual_leave_balance: Number(form.annual_leave_balance),
            role: form.role,
            email: form.email.trim() || null,
            phone: form.phone.trim() || null,
            create_account_and_invite: form.create_account_and_invite,
          }),
        });
        if (form.create_account_and_invite) {
          if (created.invitation?.sent) {
            showToast(
              `Đã thêm nhân viên ${created.employee_id}, tạo tài khoản và gửi lời mời kích hoạt tới ${created.email || form.email}.`,
              'success'
            );
          } else if (created.account?.status === 'no_email') {
            showToast(
              `Đã thêm nhân viên ${created.employee_id}. Chưa gửi lời mời vì chưa nhập email hợp lệ.`,
              'info'
            );
          } else if (created.invitation && !created.invitation.sent) {
            showToast(
              `Đã lưu hồ sơ nhân viên ${created.employee_id}, nhưng gửi email mời thất bại (${created.invitation.error || 'invite_failed'}). Có thể gửi lại tại Quản lý tài khoản.`,
              'error'
            );
          } else {
            showToast(`Đã thêm nhân viên mới ${created.employee_id}.`, 'success');
          }
        } else {
          showToast(`Đã thêm nhân viên mới ${created.employee_id}.`, 'success');
        }
      }
      setModalOpen(false);
      loadEmployees();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Lưu thông tin nhân viên thất bại.', 'error');
    } finally {
      setSubmitting(false);
    }
  };

  const handleConfirmToggleStatus = async () => {
    if (!toggleTarget) return;
    const nextStatus = toggleTarget.employment_status === 'active' ? 'inactive' : 'active';
    setToggling(true);
    try {
      await apiFetch(`/employees/${toggleTarget.employee_id}`, {
        method: 'PATCH',
        body: JSON.stringify({ employment_status: nextStatus }),
      });
      showToast(
        nextStatus === 'inactive'
          ? `Đã chuyển nhân viên ${toggleTarget.employee_id} sang trạng thái ngừng hoạt động (không xóa dữ liệu lịch sử).`
          : `Đã kích hoạt lại nhân viên ${toggleTarget.employee_id}.`,
        'success'
      );
      setToggleTarget(null);
      loadEmployees();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Không thể thay đổi trạng thái nhân viên.', 'error');
    } finally {
      setToggling(false);
    }
  };

  const columns: ColumnDef<EmployeeRow>[] = [
    {
      key: 'employee',
      header: 'Nhân viên',
      render: (r) => (
        <div className="min-w-[180px]">
          <div className="flex items-center gap-2">
            <span className="font-mono text-[11px] font-semibold text-brand-navy bg-slate-100 px-1.5 py-0.5 rounded">
              {r.employee_id}
            </span>
            <p className="font-semibold text-slate-900 truncate">{r.full_name}</p>
          </div>
          <p className="text-[11px] text-slate-500 mt-0.5 truncate">{r.email || 'Chưa có email'}</p>
        </div>
      ),
    },
    {
      key: 'department_position',
      header: 'Chức danh công việc',
      render: (r) => (
        <div>
          <p className="font-medium text-slate-900">{r.position}</p>
          <p className="text-[11px] text-slate-500 mt-0.5">{r.department_name}</p>
        </div>
      ),
    },
    {
      key: 'role',
      header: 'Nhóm quyền truy cập',
      render: (r) => (
        <StatusBadge
          label={ROLE_METADATA[r.role]?.label || r.role}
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
      key: 'remaining_annual_leave',
      header: 'Phép năm',
      render: (r) => (
        <span className="tabular-nums">
          <strong className="text-brand-blue">{r.remaining_annual_leave}</strong> / {r.annual_leave_balance} ngày
        </span>
      ),
    },
    {
      key: 'employment_status',
      header: 'Trạng thái',
      render: (r) => (
        <StatusBadge
          label={r.employment_status === 'active' ? 'Đang làm việc' : 'Ngừng hoạt động'}
          variant={r.employment_status === 'active' ? 'approved' : 'dismissed'}
        />
      ),
    },
  ];

  if (canEdit) {
    columns.push({
      key: 'actions',
      header: 'Thao tác',
      render: (r) => {
        const isProtectedAccount = (r.role === 'admin' || r.role === 'executive') && !canManageSystemRoles;
        if (isProtectedAccount) {
          return (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-slate-100 text-[11px] text-slate-500 border border-slate-200">
              <Lock className="w-3 h-3" /> Được bảo vệ
            </span>
          );
        }
        return (
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                openEditModal(r);
              }}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-brand-border bg-white text-[11px] font-medium text-slate-700 hover:bg-slate-50"
            >
              <Pencil className="w-3 h-3" /> Sửa
            </button>
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                setToggleTarget(r);
              }}
              className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-md border text-[11px] font-medium ${
                r.employment_status === 'active'
                  ? 'border-red-200 bg-red-50 text-brand-red hover:bg-red-100'
                  : 'border-emerald-200 bg-emerald-50 text-brand-green hover:bg-emerald-100'
              }`}
            >
              <Power className="w-3 h-3" />
              {r.employment_status === 'active' ? 'Ngừng HĐ' : 'Kích hoạt'}
            </button>
          </div>
        );
      },
    });
  }

  const activeRoleMeta = ROLE_METADATA[form.role] || ROLE_METADATA.employee;

  return (
    <div className="space-y-5">
      {/* Header banner */}
      <PageHeader
        title="Quản lý hồ sơ nhân viên"
        subtitle={
          canEdit
            ? 'HR có quyền thêm mới, chỉnh sửa thông tin và ngừng hoạt động nhân sự (bảo toàn lịch sử chấm công, không xóa cứng).'
            : 'Trưởng phòng có quyền tra cứu thông tin và quỹ phép năm của các thành viên trong phòng ban phụ trách.'
        }
        badge={
          !canEdit ? (
            <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-medium bg-slate-100 text-slate-700 border border-brand-border">
              <Eye className="w-3 h-3" /> Chế độ chỉ xem (Phòng ban của bạn)
            </span>
          ) : (
            <StatusBadge label={`${items.length} nhân sự`} variant="info" showDot={false} />
          )
        }
        actions={
          <PermissionGuard permission="employee.manage">
            {canEdit && (
              <Button
                variant="primary"
                size="md"
                onClick={openCreateModal}
                leftIcon={<Plus className="w-4 h-4" />}
              >
                Thêm nhân viên
              </Button>
            )}
          </PermissionGuard>
        }
      />

      {/* Filters */}
      <FilterBar
        searchPlaceholder="Tìm theo mã NV, họ tên hoặc chức danh công việc..."
        searchValue={search}
        onSearchChange={setSearch}
        selectLabel="Trạng thái"
        selectValue={statusFilter}
        onSelectChange={setStatusFilter}
        selectOptions={[
          { value: 'all', label: 'Tất cả trạng thái' },
          { value: 'active', label: 'Đang làm việc' },
          { value: 'inactive', label: 'Ngừng hoạt động' },
        ]}
        actions={
          canFilterAllDepts ? (
            <select
              aria-label="Lọc theo phòng ban"
              value={deptFilter}
              onChange={(e) => setDeptFilter(e.target.value)}
              className="h-9 px-3 text-xs rounded-control border border-brand-border bg-slate-50/70 text-slate-700 font-medium hover:border-slate-300 focus:bg-white focus:outline-none focus:border-brand-blue"
            >
              <option value="">Tất cả phòng ban</option>
              {departments.map((d) => (
                <option key={d.department_id} value={d.department_id}>
                  Phòng {d.name}
                </option>
              ))}
            </select>
          ) : undefined
        }
      />

      {loading && <LoadingSkeleton rows={5} />}
      {!loading && error && <ErrorState message={error} onRetry={loadEmployees} />}
      {!loading && !error && (
        <DataTable
          columns={columns}
          data={items}
          rowKey={(r) => r.employee_id}
          emptyTitle="Không tìm thấy nhân viên phù hợp"
          clientPageSize={20}
        />
      )}

      {/* Create / Edit Modal */}
      {modalOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="employee-modal-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-3 sm:p-4"
        >
          <div className="w-full max-w-2xl rounded-card border border-brand-border bg-white p-5 sm:p-6 shadow-xl max-h-[92vh] overflow-y-auto">
            <div className="flex items-center justify-between pb-3 border-b border-brand-border">
              <div className="flex items-center gap-2">
                <UserPlus className="w-5 h-5 text-brand-blue shrink-0" />
                <h3 id="employee-modal-title" className="text-base font-bold text-slate-900">
                  {editingId ? `Cập nhật nhân viên ${editingId}` : 'Thêm hồ sơ nhân viên mới'}
                </h3>
              </div>
              <button
                type="button"
                aria-label="Đóng cửa sổ"
                onClick={() => setModalOpen(false)}
                className="text-slate-400 hover:text-slate-700 p-1 rounded-lg hover:bg-slate-100"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <form onSubmit={handleSaveEmployee} className="mt-4 space-y-4 text-xs">
              {/* Row 1: Auto-assigned Employee ID & Full Name */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
                <div>
                  <div className="flex items-center justify-between gap-2 mb-1">
                    <label htmlFor="employee-id-input" className="font-medium text-slate-700">
                      Mã nhân viên
                    </label>
                    {!editingId && (
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-blue-50 text-brand-blue border border-blue-200">
                        <Sparkles className="w-2.5 h-2.5" />
                        Tự động cấp
                      </span>
                    )}
                  </div>
                  <input
                    id="employee-id-input"
                    type="text"
                    readOnly
                    value={loadingNextId ? 'Đang tải mã...' : form.employee_id}
                    placeholder="NVxxx"
                    className="w-full px-3 py-2 rounded-lg border border-brand-border bg-slate-50 font-mono font-semibold text-brand-navy cursor-not-allowed focus:outline-none"
                  />
                  {!editingId && (
                    <p className="mt-1 text-[11px] text-slate-500">
                      Hệ thống tự cấp mã duy nhất và chống trùng khi nhiều HR tạo cùng lúc.
                    </p>
                  )}
                </div>

                <div>
                  <label htmlFor="employee-fullname-input" className="block font-medium text-slate-700 mb-1">
                    Họ và tên *
                  </label>
                  <input
                    id="employee-fullname-input"
                    type="text"
                    required
                    value={form.full_name}
                    onChange={(e) => setForm({ ...form, full_name: e.target.value })}
                    placeholder="Nguyễn Văn A"
                    className="w-full px-3 py-2 rounded-lg border border-brand-border focus:outline-none focus:border-brand-blue"
                  />
                </div>
              </div>

              {/* Row 2: Department & Job Title (Chức danh công việc) */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
                <div>
                  <label htmlFor="employee-department-select" className="block font-medium text-slate-700 mb-1">
                    Phòng ban *
                  </label>
                  <select
                    id="employee-department-select"
                    value={form.department_id}
                    onChange={(e) => handleDepartmentChange(e.target.value)}
                    className="w-full px-3 py-2 rounded-lg border border-brand-border bg-white focus:outline-none focus:border-brand-blue"
                  >
                    {departments.map((d) => (
                      <option key={d.department_id} value={d.department_id}>
                        {d.name} ({d.department_id})
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label htmlFor="employee-position-input" className="block font-medium text-slate-700 mb-1">
                    Chức danh công việc *
                  </label>
                  <input
                    id="employee-position-input"
                    type="text"
                    list="position-suggestions-list"
                    required
                    value={form.position}
                    onChange={(e) => setForm({ ...form, position: e.target.value })}
                    placeholder="Chọn gợi ý hoặc nhập chức danh mới..."
                    className="w-full px-3 py-2 rounded-lg border border-brand-border focus:outline-none focus:border-brand-blue"
                  />
                  <datalist id="position-suggestions-list">
                    {departmentPositionSuggestions.map((title) => (
                      <option key={title} value={title} />
                    ))}
                  </datalist>
                  <p className="mt-1 text-[11px] text-slate-500">
                    Có thể chọn từ danh sách gợi ý hoặc gõ chức danh mới (không tự động đổi quyền hệ thống).
                  </p>
                </div>
              </div>

              {/* Row 3: Access Role Group (Nhóm quyền truy cập) — clearly separated from job title */}
              <div className="rounded-xl border border-brand-border bg-slate-50/70 p-3.5 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <label htmlFor="employee-role-select" className="font-semibold text-slate-800 flex items-center gap-1.5">
                    <ShieldCheck className="w-4 h-4 text-brand-blue" />
                    <span>Nhóm quyền truy cập {!editingId && '*'}</span>
                  </label>
                  <span className="text-[11px] font-medium text-slate-500">
                    {activeRoleMeta.shortScope}
                  </span>
                </div>

                {!editingId ? (
                  <>
                    <select
                      id="employee-role-select"
                      value={form.role}
                      onChange={(e) => handleRoleChange(e.target.value as AssignableBusinessRole)}
                      className="w-full px-3 py-2 rounded-lg border border-brand-border bg-white focus:outline-none focus:border-brand-blue"
                    >
                      {HR_ASSIGNABLE_ROLES.map((code) => {
                        const meta = ROLE_METADATA[code];
                        return (
                          <option key={code} value={code}>
                            {meta.label} — {meta.shortScope}
                          </option>
                        );
                      })}
                    </select>
                    <p className="text-[11px] text-slate-600 leading-relaxed">
                      <strong>Phạm vi quyền ({activeRoleMeta.label}):</strong> {activeRoleMeta.description}
                    </p>

                    {/* Explicit Role Suggestion Banner (HR must confirm; never silent override) */}
                    {roleSuggestion.suggestedRole && roleSuggestion.suggestedRole !== form.role && (
                      <div
                        role="status"
                        className="rounded-lg border border-blue-200 bg-blue-50/80 px-3 py-2 flex flex-wrap items-center justify-between gap-2"
                      >
                        <div className="flex items-center gap-1.5 text-[11px] text-brand-navy">
                          <Sparkles className="w-3.5 h-3.5 text-brand-blue shrink-0" />
                          <span>
                            Gợi ý theo chức danh: <strong>{ROLE_METADATA[roleSuggestion.suggestedRole].label}</strong> (
                            {ROLE_METADATA[roleSuggestion.suggestedRole].shortScope})
                          </span>
                        </div>
                        <button
                          type="button"
                          onClick={() => handleRoleChange(roleSuggestion.suggestedRole!)}
                          className="px-2.5 py-1 rounded-md bg-brand-blue text-white text-[11px] font-semibold hover:bg-blue-700"
                        >
                          Áp dụng gợi ý
                        </button>
                      </div>
                    )}

                    {roleSuggestion.restrictedNotice && (
                      <div
                        role="note"
                        className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 flex items-start gap-2 text-[11px] text-amber-900"
                      >
                        <Lock className="w-3.5 h-3.5 text-brand-amber shrink-0 mt-0.5" />
                        <span>{roleSuggestion.restrictedNotice}</span>
                      </div>
                    )}
                  </>
                ) : (
                  <div className="space-y-1.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <StatusBadge label={activeRoleMeta.label} variant="info" />
                      <span className="text-[11px] text-slate-600">{activeRoleMeta.description}</span>
                    </div>
                    <p className="flex items-center gap-1.5 text-[11px] text-slate-500">
                      <Info className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                      <span>
                        Nhóm quyền truy cập không đổi tại form hồ sơ nhân viên. Vui lòng thực hiện tại{' '}
                        <Link to="/admin/accounts" className="text-brand-blue font-semibold hover:underline">
                          Quản lý tài khoản
                        </Link>{' '}
                        (có kiểm soát RBAC và nhật ký kiểm toán).
                      </span>
                    </p>
                  </div>
                )}
              </div>

              {/* Row 4: Direct Manager Dropdown (Quản lý trực tiếp) */}
              <div>
                <div className="flex flex-wrap items-center justify-between gap-2 mb-1">
                  <label htmlFor="employee-manager-select" className="font-medium text-slate-700">
                    Quản lý trực tiếp
                  </label>
                  {recommendedManager && form.manager_id !== recommendedManager.employee_id && (
                    <button
                      type="button"
                      onClick={() => {
                        setForm((prev) => ({ ...prev, manager_id: recommendedManager.employee_id }));
                        setManagerManuallyChanged(false);
                      }}
                      className="text-[11px] font-medium text-brand-blue hover:underline"
                    >
                      Chọn gợi ý: {recommendedManager.full_name} ({recommendedManager.employee_id})
                    </button>
                  )}
                </div>
                <select
                  id="employee-manager-select"
                  aria-label="Quản lý trực tiếp"
                  disabled={loadingManagers}
                  value={form.manager_id}
                  onChange={(e) => {
                    setManagerManuallyChanged(true);
                    setForm({ ...form, manager_id: e.target.value });
                  }}
                  className="w-full px-3 py-2 rounded-lg border border-brand-border bg-white focus:outline-none focus:border-brand-blue disabled:bg-slate-50"
                >
                  <option value="">
                    {loadingManagers ? 'Đang tải danh sách quản lý...' : '— Chưa gán quản lý trực tiếp —'}
                  </option>
                  {recommendedManager && (
                    <optgroup label="Gợi ý theo phòng ban / cấp bậc">
                      <option value={recommendedManager.employee_id}>
                        {formatManagerOptionLabel(recommendedManager)}
                      </option>
                    </optgroup>
                  )}
                  {otherManagers.length > 0 && (
                    <optgroup label={recommendedManager ? 'Quản lý & Lãnh đạo khác' : 'Danh sách quản lý đang hoạt động'}>
                      {otherManagers.map((m) => (
                        <option key={m.employee_id} value={m.employee_id}>
                          {formatManagerOptionLabel(m)}
                        </option>
                      ))}
                    </optgroup>
                  )}
                </select>
                <p className="mt-1 text-[11px] text-slate-500">
                  Chỉ hiển thị quản lý đang hoạt động (tự động loại trừ nhân sự đã nghỉ việc, tài khoản khóa và chính nhân viên này).
                </p>
              </div>

              {/* Row 5: Annual leave balance & Start date */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
                <div>
                  <label htmlFor="employee-leave-input" className="block font-medium text-slate-700 mb-1">
                    Phép năm (ngày)
                  </label>
                  <input
                    id="employee-leave-input"
                    type="number"
                    min={0}
                    max={60}
                    step={0.5}
                    value={form.annual_leave_balance}
                    onChange={(e) => setForm({ ...form, annual_leave_balance: Number(e.target.value) })}
                    className="w-full px-3 py-2 rounded-lg border border-brand-border focus:outline-none focus:border-brand-blue"
                  />
                </div>
                <div>
                  <label htmlFor="employee-startdate-input" className="block font-medium text-slate-700 mb-1">
                    Ngày vào làm *
                  </label>
                  <input
                    id="employee-startdate-input"
                    type="date"
                    required
                    disabled={Boolean(editingId)}
                    value={form.start_date}
                    onChange={(e) => setForm({ ...form, start_date: e.target.value })}
                    className="w-full px-3 py-2 rounded-lg border border-brand-border disabled:bg-slate-100 focus:outline-none focus:border-brand-blue"
                  />
                </div>
              </div>

              {/* Row 6: Email & Phone */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
                <div>
                  <label htmlFor="employee-email-input" className="block font-medium text-slate-700 mb-1">
                    Email {!editingId && form.create_account_and_invite ? '(dùng để gửi lời mời kích hoạt)' : ''}
                  </label>
                  <input
                    id="employee-email-input"
                    type="email"
                    value={form.email}
                    onChange={(e) => setForm({ ...form, email: e.target.value })}
                    placeholder={form.employee_id ? `${form.employee_id.toLowerCase()}@company.vn` : 'nvxxx@company.vn'}
                    className="w-full px-3 py-2 rounded-lg border border-brand-border focus:outline-none focus:border-brand-blue"
                  />
                </div>
                <div>
                  <label htmlFor="employee-phone-input" className="block font-medium text-slate-700 mb-1">
                    Số điện thoại
                  </label>
                  <input
                    id="employee-phone-input"
                    type="text"
                    value={form.phone}
                    onChange={(e) => setForm({ ...form, phone: e.target.value })}
                    placeholder="0901..."
                    className="w-full px-3 py-2 rounded-lg border border-brand-border focus:outline-none focus:border-brand-blue"
                  />
                </div>
              </div>

              {/* Row 7: Supabase Auth Invitation Onboarding Option (Create mode only) */}
              {!editingId && (
                <div className="rounded-xl border border-blue-200 bg-blue-50/50 p-3.5 space-y-1.5">
                  <label className="flex items-start gap-2.5 cursor-pointer">
                    <input
                      id="employee-create-invite-checkbox"
                      type="checkbox"
                      checked={form.create_account_and_invite}
                      onChange={(e) =>
                        setForm({ ...form, create_account_and_invite: e.target.checked })
                      }
                      className="mt-0.5 rounded border-slate-300 text-brand-blue focus:ring-brand-blue"
                    />
                    <div className="space-y-0.5">
                      <span className="block font-semibold text-slate-800">
                        Tạo tài khoản đăng nhập và gửi email kích hoạt cho nhân viên
                      </span>
                      <span className="block text-[11px] text-slate-600 leading-relaxed">
                        Hệ thống sẽ tạo tài khoản liên kết Supabase Auth không lưu mật khẩu sẵn; nhân viên nhận email kích hoạt và tự thiết lập mật khẩu lần đầu. Nếu gửi email thất bại, hồ sơ nhân viên vẫn được lưu an toàn để gửi lại sau.
                      </span>
                    </div>
                  </label>
                  {form.create_account_and_invite && !form.email.trim() && (
                    <p className="text-[11px] text-amber-800 bg-amber-50 border border-amber-200 rounded-lg px-2.5 py-1.5">
                      Chưa nhập email: hồ sơ nhân viên vẫn có thể lưu nhưng hệ thống sẽ chưa gửi email lời mời kích hoạt.
                    </p>
                  )}
                </div>
              )}

              <div className="pt-3 flex items-center justify-end gap-2.5 border-t border-brand-border">
                <button
                  type="button"
                  onClick={() => setModalOpen(false)}
                  className="px-4 py-2 rounded-lg border border-brand-border font-medium text-slate-700 hover:bg-slate-50"
                >
                  Hủy
                </button>
                <button
                  type="submit"
                  disabled={submitting || (!editingId && loadingNextId)}
                  className="px-4 py-2 rounded-lg bg-brand-blue text-white font-semibold hover:bg-blue-700 disabled:opacity-50"
                >
                  {submitting ? 'Đang lưu...' : editingId ? 'Lưu thay đổi' : 'Tạo nhân viên'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Deactivate / Reactivate Confirm Modal */}
      <ConfirmModal
        isOpen={Boolean(toggleTarget)}
        title={
          toggleTarget?.employment_status === 'active'
            ? `Ngừng hoạt động nhân viên ${toggleTarget.employee_id}?`
            : `Kích hoạt lại nhân viên ${toggleTarget?.employee_id}?`
        }
        description={
          toggleTarget?.employment_status === 'active'
            ? `Nhân viên ${toggleTarget.full_name} sẽ được chuyển sang trạng thái ngừng hoạt động (soft-deactivate). Dữ liệu chấm công, đơn nghỉ và báo cáo lịch sử vẫn được bảo toàn.`
            : `Nhân viên ${toggleTarget?.full_name} sẽ được khôi phục trạng thái đang làm việc.`
        }
        confirmLabel={toggleTarget?.employment_status === 'active' ? 'Xác nhận ngừng hoạt động' : 'Kích hoạt lại'}
        isDanger={toggleTarget?.employment_status === 'active'}
        isLoading={toggling}
        onConfirm={handleConfirmToggleStatus}
        onCancel={() => setToggleTarget(null)}
      />
    </div>
  );
};
