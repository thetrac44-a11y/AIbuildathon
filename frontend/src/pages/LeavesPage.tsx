import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Plus, X, Check, Ban, Clock, CalendarDays, CheckCircle2 } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { hasPermission } from '../config/navigation';
import { apiFetch, ApiError } from '../lib/api';
import { KpiCard } from '../components/ui/KpiCard';
import { FilterBar } from '../components/ui/FilterBar';
import { DataTable, ColumnDef } from '../components/ui/DataTable';
import { StatusBadge, BadgeVariant } from '../components/ui/StatusBadge';
import { LoadingSkeleton } from '../components/ui/LoadingSkeleton';
import { ErrorState } from '../components/ui/ErrorState';
import { ConfirmModal } from '../components/ui/ConfirmModal';
import { PageHeader } from '../components/ui/Card';
import { Button } from '../components/ui/Button';
import {
  computeHourlyLeavePreview,
  DEFAULT_SHIFT_POLICY,
  formatLeaveNumber,
  getTodayDateInVietnam,
  ShiftPolicyConfig,
} from '../utils/hourlyLeave';

interface LeaveRow {
  request_id: number;
  employee_id: string;
  full_name: string;
  department_name: string;
  leave_type: string;
  leave_unit?: 'full_day' | 'hourly';
  from_date: string;
  to_date: string;
  start_time?: string | null;
  end_time?: string | null;
  leave_hours?: number | null;
  leave_days: number;
  reason: string;
  status: 'pending' | 'approved' | 'rejected' | 'cancelled';
  requires_executive_approval?: boolean;
  reviewed_by: string | null;
  decision_note: string | null;
  created_at: string;
  can_review: boolean;
  can_cancel: boolean;
}

interface LeavesResponse {
  total: number;
  period?: string;
  kpis: { pending: number; pending_all?: number; approved: number; rejected: number };
  my_balance: {
    annual_leave_balance: number;
    used_annual_leave: number;
    remaining_annual_leave: number;
  };
  shift_policy?: ShiftPolicyConfig;
  items: LeaveRow[];
}

const HOURLY_PRESETS: Array<{ label: string; start: string; end: string }> = [
  { label: '09:00–11:00', start: '09:00', end: '11:00' },
  { label: '14:00–16:00', start: '14:00', end: '16:00' },
  { label: '15:00–17:30', start: '15:00', end: '17:30' },
  { label: 'Sáng (08:30–12:00)', start: '08:30', end: '12:00' },
  { label: 'Chiều (13:00–17:30)', start: '13:00', end: '17:30' },
];

interface LeaveTimelineItem {
  id: number;
  action: string;
  note: string | null;
  created_at: string;
  actor_username: string | null;
  actor_name: string | null;
}

const TIMELINE_ACTION_VN: Record<string, { label: string; variant: BadgeVariant }> = {
  submit: { label: 'Gửi đơn', variant: 'info' },
  approve: { label: 'Phê duyệt', variant: 'approved' },
  override: { label: 'HR duyệt', variant: 'approved' },
  reject: { label: 'Từ chối', variant: 'rejected' },
  cancel: { label: 'Tự hủy đơn', variant: 'dismissed' },
};

const LEAVE_TYPE_VN: Record<string, string> = {
  annual: 'Phép năm',
  sick: 'Nghỉ ốm',
  personal: 'Việc riêng',
  unpaid: 'Không lương',
};

const LEAVE_STATUS_VN: Record<string, { label: string; variant: BadgeVariant }> = {
  pending: { label: 'Chờ duyệt', variant: 'pending' },
  approved: { label: 'Đã duyệt', variant: 'approved' },
  rejected: { label: 'Từ chối', variant: 'rejected' },
  cancelled: { label: 'Đã hủy', variant: 'dismissed' },
};

export const LeavesPage: React.FC = () => {
  const { user, selectedPeriod, showToast } = useAuth();
  const canCreateLeave = hasPermission(user, 'leave.create.self');
  const isExecutiveApprover = hasPermission(user, 'leave.approve.executive');
  const [data, setData] = useState<LeavesResponse | null>(null);
  const [filterAllPeriods, setFilterAllPeriods] = useState(isExecutiveApprover);
  const [onlyExecutiveApproval, setOnlyExecutiveApproval] = useState(isExecutiveApprover);
  const [statusFilter, setStatusFilter] = useState('all');
  const [search, setSearch] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Create form modal (supports both full_day & hourly leave)
  const defaultToday = useMemo(() => getTodayDateInVietnam(), []);
  const [createOpen, setCreateOpen] = useState(false);
  const [leaveUnit, setLeaveUnit] = useState<'full_day' | 'hourly'>('full_day');
  const [leaveType, setLeaveType] = useState('annual');
  const [fromDate, setFromDate] = useState(defaultToday);
  const [toDate, setToDate] = useState(defaultToday);
  const [startTime, setStartTime] = useState('09:00');
  const [endTime, setEndTime] = useState('11:00');
  const [reason, setReason] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const activeShiftPolicy = data?.shift_policy ?? DEFAULT_SHIFT_POLICY;
  const hourlyPreview = useMemo(
    () => computeHourlyLeavePreview(startTime, endTime, activeShiftPolicy),
    [startTime, endTime, activeShiftPolicy]
  );

  // Review / detail modal + approval timeline (BUG-10)
  const [selected, setSelected] = useState<LeaveRow | null>(null);
  const [timeline, setTimeline] = useState<LeaveTimelineItem[]>([]);
  const [loadingTimeline, setLoadingTimeline] = useState(false);
  const [decisionNote, setDecisionNote] = useState('');
  const [cancelTarget, setCancelTarget] = useState<LeaveRow | null>(null);

  const loadLeaves = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams({ status: statusFilter });
      if (!filterAllPeriods) qs.set('period', selectedPeriod);
      if (onlyExecutiveApproval) qs.set('requires_executive_approval', 'true');
      if (search.trim()) qs.set('search', search.trim());
      const res = await apiFetch<LeavesResponse>(`/leaves?${qs.toString()}`);
      setData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Không thể tải danh sách đơn nghỉ phép.');
    } finally {
      setLoading(false);
    }
  }, [statusFilter, filterAllPeriods, onlyExecutiveApproval, selectedPeriod, search]);

  useEffect(() => {
    loadLeaves();
  }, [loadLeaves]);

  useEffect(() => {
    if (!selected) {
      setTimeline([]);
      return;
    }
    let cancelled = false;
    setLoadingTimeline(true);
    apiFetch<{ request: LeaveRow; timeline: LeaveTimelineItem[] }>(`/leaves/${selected.request_id}`)
      .then((res) => {
        if (!cancelled) setTimeline(res.timeline ?? []);
      })
      .catch(() => {
        if (!cancelled) setTimeline([]);
      })
      .finally(() => {
        if (!cancelled) setLoadingTimeline(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selected]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (leaveUnit === 'hourly' && !hourlyPreview.valid) {
      showToast(hourlyPreview.error || 'Khoảng thời gian nghỉ theo giờ không hợp lệ.', 'error');
      return;
    }
    setSubmitting(true);
    try {
      const payload =
        leaveUnit === 'hourly'
          ? {
              leave_type: leaveType,
              leave_unit: 'hourly',
              from_date: fromDate,
              to_date: fromDate,
              start_time: startTime,
              end_time: endTime,
              reason,
            }
          : {
              leave_type: leaveType,
              leave_unit: 'full_day',
              from_date: fromDate,
              to_date: toDate,
              reason,
            };
      await apiFetch('/leaves', {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      showToast(
        leaveUnit === 'hourly'
          ? `Đã gửi đơn xin nghỉ theo giờ (${formatLeaveNumber(hourlyPreview.hours)} giờ) thành công — Chờ duyệt.`
          : 'Đã gửi đơn nghỉ phép thành công (Trạng thái: Chờ duyệt).',
        'success'
      );
      setCreateOpen(false);
      setReason('');
      loadLeaves();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Gửi đơn thất bại.', 'error');
    } finally {
      setSubmitting(false);
    }
  };

  const handleReview = async (decision: 'approved' | 'rejected') => {
    if (!selected) return;
    if (decision === 'rejected' && !decisionNote.trim()) {
      showToast('Vui lòng nhập lý do bắt buộc khi từ chối đơn.', 'error');
      return;
    }
    setSubmitting(true);
    try {
      await apiFetch(`/leaves/${selected.request_id}/review`, {
        method: 'POST',
        body: JSON.stringify({ decision, decision_note: decisionNote }),
      });
      showToast(
        decision === 'approved' ? 'Đã phê duyệt đơn nghỉ phép.' : 'Đã từ chối đơn nghỉ phép.',
        'success'
      );
      setSelected(null);
      setDecisionNote('');
      loadLeaves();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Không thể xử lý đơn.', 'error');
    } finally {
      setSubmitting(false);
    }
  };

  const handleCancel = async () => {
    if (!cancelTarget) return;
    setSubmitting(true);
    try {
      await apiFetch(`/leaves/${cancelTarget.request_id}/cancel`, { method: 'POST' });
      showToast('Đã hủy đơn nghỉ phép chờ duyệt.', 'info');
      setCancelTarget(null);
      loadLeaves();
    } catch (err) {
      showToast(err instanceof ApiError ? err.message : 'Hủy đơn thất bại.', 'error');
    } finally {
      setSubmitting(false);
    }
  };

  const columns: ColumnDef<LeaveRow>[] = [
    { key: 'request_id', header: 'Mã đơn', render: (r) => `#${r.request_id}` },
    { key: 'full_name', header: 'Nhân viên', render: (r) => `${r.employee_id} · ${r.full_name}` },
    { key: 'department_name', header: 'Phòng ban' },
    {
      key: 'leave_type',
      header: 'Loại nghỉ',
      render: (r) => (
        <div className="flex flex-wrap items-center gap-1.5">
          <span>{LEAVE_TYPE_VN[r.leave_type] ?? r.leave_type}</span>
          {r.leave_unit === 'hourly' && <StatusBadge label="Theo giờ" variant="info" />}
        </div>
      ),
    },
    {
      key: 'date_range',
      header: 'Thời gian',
      render: (r) =>
        r.leave_unit === 'hourly' && r.start_time && r.end_time ? (
          <span className="inline-flex items-center gap-1 font-medium text-slate-800">
            <Clock className="w-3.5 h-3.5 text-brand-blue shrink-0" />
            {r.from_date} · {r.start_time}–{r.end_time}
          </span>
        ) : (
          `${r.from_date} → ${r.to_date}`
        ),
    },
    {
      key: 'leave_days',
      header: 'Thời lượng',
      render: (r) =>
        r.leave_unit === 'hourly' && r.leave_hours != null ? (
          <div>
            <span className="font-semibold text-slate-800">{formatLeaveNumber(r.leave_hours)} giờ</span>
            <span className="block text-[11px] text-slate-500">
              ({formatLeaveNumber(r.leave_days)} ngày phép)
            </span>
          </div>
        ) : (
          `${formatLeaveNumber(r.leave_days)} ngày`
        ),
    },
    {
      key: 'status',
      header: 'Trạng thái',
      render: (r) => {
        const info = LEAVE_STATUS_VN[r.status] ?? { label: r.status, variant: 'info' as BadgeVariant };
        return (
          <div className="flex flex-wrap items-center gap-1">
            <StatusBadge label={info.label} variant={info.variant} />
            {r.requires_executive_approval && (
              <StatusBadge label="Cấp BGĐ" variant="high" />
            )}
          </div>
        );
      },
    },
    {
      key: 'actions',
      header: 'Thao tác',
      render: (r) => (
        <div className="flex items-center gap-2" onClick={(e) => e.stopPropagation()}>
          <button
            type="button"
            onClick={() => {
              setSelected(r);
              setDecisionNote('');
            }}
            className="text-brand-blue font-semibold hover:underline"
          >
            {r.can_review ? 'Xem & Duyệt' : 'Chi tiết'}
          </button>
          {r.can_cancel && (
            <button
              type="button"
              onClick={() => setCancelTarget(r)}
              className="text-brand-red font-medium hover:underline"
            >
              Hủy
            </button>
          )}
        </div>
      ),
    },
  ];

  return (
    <div className="space-y-5">
      <PageHeader
        title="Quản lý Đơn nghỉ phép"
        subtitle="Hỗ trợ xin nghỉ nguyên ngày và xin nghỉ theo giờ (bước tối thiểu 30 phút, tự động trừ giờ nghỉ trưa 12:00–13:00). Chỉ trừ phép năm khi đơn được phê duyệt."
        actions={
          canCreateLeave ? (
            <Button
              variant="primary"
              size="md"
              onClick={() => setCreateOpen(true)}
              leftIcon={<Plus className="w-4 h-4" />}
            >
              Tạo đơn nghỉ phép
            </Button>
          ) : undefined
        }
      />

      {data && (
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
          <KpiCard
            title="Đơn chờ duyệt (hiện hành)"
            value={`${data.kpis.pending_all ?? data.kpis.pending} đơn`}
            subtitle={
              filterAllPeriods
                ? 'Đang xem tất cả kỳ'
                : `Trong kỳ ${selectedPeriod}: ${data.kpis.pending} đơn`
            }
            tooltip="Tổng đơn nghỉ phép đang chờ phê duyệt trong phạm vi quyền hạn; nhấp để lọc nhanh"
            tone="amber"
            icon={<Clock className="w-4 h-4" />}
            onClick={() => {
              setFilterAllPeriods(true);
              setStatusFilter('pending');
            }}
          />
          <KpiCard
            title="Đơn đã duyệt"
            value={`${data.kpis.approved} đơn`}
            subtitle={filterAllPeriods ? 'Tất cả kỳ' : `Trong kỳ ${selectedPeriod}`}
            tone="green"
            icon={<CheckCircle2 className="w-4 h-4" />}
          />
          <KpiCard
            title="Đơn từ chối"
            value={`${data.kpis.rejected} đơn`}
            subtitle={filterAllPeriods ? 'Tất cả kỳ' : `Trong kỳ ${selectedPeriod}`}
            tone="red"
            icon={<Ban className="w-4 h-4" />}
          />
          <KpiCard
            title="Phép năm còn lại của tôi"
            value={`${formatLeaveNumber(data.my_balance.remaining_annual_leave)} ngày`}
            subtitle={`Đã duyệt: ${formatLeaveNumber(data.my_balance.used_annual_leave)}/${formatLeaveNumber(data.my_balance.annual_leave_balance)} ngày`}
            tone="blue"
            icon={<CalendarDays className="w-4 h-4" />}
          />
        </div>
      )}

      <FilterBar
        searchPlaceholder="Tìm nhân viên hoặc lý do..."
        searchValue={search}
        onSearchChange={user?.role !== 'employee' ? setSearch : undefined}
        selectLabel="Trạng thái"
        selectValue={statusFilter}
        onSelectChange={setStatusFilter}
        selectOptions={[
          { value: 'all', label: 'Tất cả' },
          { value: 'pending', label: 'Chờ duyệt' },
          { value: 'approved', label: 'Đã duyệt' },
          { value: 'rejected', label: 'Từ chối' },
          { value: 'cancelled', label: 'Đã hủy' },
        ]}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {isExecutiveApprover && (
              <label className="inline-flex items-center gap-1.5 h-9 px-2.5 rounded-control border border-brand-border bg-white text-xs font-medium text-brand-navy cursor-pointer">
                <input
                  type="checkbox"
                  checked={onlyExecutiveApproval}
                  onChange={(e) => setOnlyExecutiveApproval(e.target.checked)}
                />
                Chỉ đơn cần BGĐ duyệt
              </label>
            )}
            <label className="inline-flex items-center gap-1.5 h-9 px-2.5 rounded-control border border-brand-border bg-white text-xs font-medium text-slate-600 cursor-pointer">
              <input
                type="checkbox"
                checked={filterAllPeriods}
                onChange={(e) => setFilterAllPeriods(e.target.checked)}
              />
              Tất cả kỳ
            </label>
          </div>
        }
      />

      {error && <ErrorState message={error} onRetry={loadLeaves} />}
      {loading ? (
        <LoadingSkeleton rows={5} />
      ) : (
        <DataTable
          columns={columns}
          data={data?.items ?? []}
          rowKey={(r) => String(r.request_id)}
          clientPageSize={20}
        />
      )}

      {/* Create Leave Modal */}
      {createOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <form
            onSubmit={handleCreate}
            className="w-full max-w-md rounded-card border border-brand-border bg-white p-6 shadow-xl space-y-4"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-slate-900">Tạo đơn xin nghỉ phép mới</h3>
              <button type="button" onClick={() => setCreateOpen(false)}>
                <X className="w-4 h-4 text-slate-500" />
              </button>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1.5">Hình thức nghỉ</label>
              <div className="grid grid-cols-2 gap-2 p-1 rounded-lg bg-slate-100 border border-brand-border">
                <button
                  type="button"
                  onClick={() => setLeaveUnit('full_day')}
                  className={`px-3 py-1.5 rounded-md text-xs font-semibold transition-colors ${
                    leaveUnit === 'full_day'
                      ? 'bg-white text-brand-navy shadow-sm'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  Nghỉ nguyên ngày
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setLeaveUnit('hourly');
                    setToDate(fromDate);
                  }}
                  className={`inline-flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-semibold transition-colors ${
                    leaveUnit === 'hourly'
                      ? 'bg-white text-brand-blue shadow-sm'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  <Clock className="w-3.5 h-3.5" /> Nghỉ theo giờ
                </button>
              </div>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Loại nghỉ</label>
              <select
                value={leaveType}
                onChange={(e) => setLeaveType(e.target.value)}
                className="w-full px-3 py-2 text-xs rounded-lg border border-brand-border"
              >
                <option value="annual">Phép năm</option>
                <option value="sick">Nghỉ ốm</option>
                <option value="personal">Việc riêng</option>
                <option value="unpaid">Nghỉ không lương</option>
              </select>
            </div>

            {leaveUnit === 'full_day' ? (
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Từ ngày</label>
                  <input
                    type="date"
                    required
                    value={fromDate}
                    onChange={(e) => setFromDate(e.target.value)}
                    className="w-full px-3 py-2 text-xs rounded-lg border border-brand-border"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Đến ngày</label>
                  <input
                    type="date"
                    required
                    value={toDate}
                    onChange={(e) => setToDate(e.target.value)}
                    className="w-full px-3 py-2 text-xs rounded-lg border border-brand-border"
                  />
                </div>
              </div>
            ) : (
              <div className="space-y-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Ngày nghỉ</label>
                  <input
                    type="date"
                    required
                    value={fromDate}
                    onChange={(e) => {
                      setFromDate(e.target.value);
                      setToDate(e.target.value);
                    }}
                    className="w-full px-3 py-2 text-xs rounded-lg border border-brand-border"
                  />
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label htmlFor="hourly-start-time" className="block text-xs font-semibold text-slate-700 mb-1">
                      Từ giờ
                    </label>
                    <input
                      id="hourly-start-time"
                      type="time"
                      required
                      step={1800}
                      value={startTime}
                      onChange={(e) => setStartTime(e.target.value)}
                      className="w-full px-3 py-2 text-xs rounded-lg border border-brand-border"
                    />
                  </div>
                  <div>
                    <label htmlFor="hourly-end-time" className="block text-xs font-semibold text-slate-700 mb-1">
                      Đến giờ
                    </label>
                    <input
                      id="hourly-end-time"
                      type="time"
                      required
                      step={1800}
                      value={endTime}
                      onChange={(e) => setEndTime(e.target.value)}
                      className="w-full px-3 py-2 text-xs rounded-lg border border-brand-border"
                    />
                  </div>
                </div>

                <div className="flex flex-wrap gap-1.5">
                  {HOURLY_PRESETS.map((preset) => (
                    <button
                      key={preset.label}
                      type="button"
                      onClick={() => {
                        setStartTime(preset.start);
                        setEndTime(preset.end);
                      }}
                      className="px-2 py-1 rounded-md border border-brand-border bg-slate-50 text-[11px] font-medium text-slate-700 hover:bg-blue-50 hover:border-blue-300 hover:text-brand-blue"
                    >
                      {preset.label}
                    </button>
                  ))}
                </div>

                {hourlyPreview.valid ? (
                  <div className="rounded-lg border border-blue-200 bg-blue-50/70 px-3 py-2.5 text-xs space-y-1">
                    <div className="flex items-center justify-between">
                      <span className="text-slate-700 font-medium">Tổng thời gian nghỉ</span>
                      <span className="font-bold text-brand-navy">
                        {formatLeaveNumber(hourlyPreview.hours)} giờ ({formatLeaveNumber(hourlyPreview.days)} ngày phép)
                      </span>
                    </div>
                    {hourlyPreview.lunchDeductedMinutes > 0 && (
                      <p className="text-[11px] text-blue-800">
                        Đã tự động trừ {formatLeaveNumber(hourlyPreview.lunchDeductedMinutes / 60)} giờ nghỉ trưa (
                        {activeShiftPolicy.lunch_start}–{activeShiftPolicy.lunch_end}).
                      </p>
                    )}
                    <p className="text-[11px] text-slate-500">
                      Ca làm việc chuẩn: {activeShiftPolicy.work_start}–{activeShiftPolicy.work_end} · Bước tối thiểu 30
                      phút. Chỉ trừ phép khi được duyệt.
                    </p>
                  </div>
                ) : (
                  <div
                    role="alert"
                    className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700 font-medium"
                  >
                    {hourlyPreview.error}
                  </div>
                )}
              </div>
            )}

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Lý do nghỉ</label>
              <textarea
                required
                minLength={3}
                rows={3}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="Nhập lý do xin nghỉ..."
                className="w-full px-3 py-2 text-xs rounded-lg border border-brand-border"
              />
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setCreateOpen(false)}
                className="px-4 py-2 rounded-lg border border-brand-border text-xs font-medium"
              >
                Hủy
              </button>
              <button
                type="submit"
                disabled={submitting || (leaveUnit === 'hourly' && !hourlyPreview.valid)}
                className="px-4 py-2 rounded-lg bg-brand-blue text-white text-xs font-semibold disabled:opacity-50"
              >
                {submitting ? 'Đang gửi...' : 'Gửi đơn'}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Detail & Review Modal */}
      {selected && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="w-full max-w-lg rounded-card border border-brand-border bg-white p-6 shadow-xl space-y-4">
            <div className="flex items-center justify-between border-b border-brand-border pb-3">
              <div>
                <h3 className="text-sm font-bold text-slate-900">
                  Chi tiết đơn nghỉ phép #{selected.request_id}
                </h3>
                <p className="text-xs text-slate-500">
                  {selected.employee_id} · {selected.full_name} ({selected.department_name})
                </p>
              </div>
              <button type="button" onClick={() => setSelected(null)}>
                <X className="w-4 h-4 text-slate-500" />
              </button>
            </div>

            <dl className="grid grid-cols-2 gap-3 text-xs">
              <div>
                <dt className="text-slate-500">Loại nghỉ</dt>
                <dd className="font-semibold flex items-center gap-1.5">
                  <span>{LEAVE_TYPE_VN[selected.leave_type] ?? selected.leave_type}</span>
                  <StatusBadge
                    label={selected.leave_unit === 'hourly' ? 'Nghỉ theo giờ' : 'Nghỉ nguyên ngày'}
                    variant={selected.leave_unit === 'hourly' ? 'info' : 'dismissed'}
                  />
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">
                  {selected.leave_unit === 'hourly' ? 'Tổng số giờ nghỉ' : 'Số ngày (ngày lịch)'}
                </dt>
                <dd className="font-semibold">
                  {selected.leave_unit === 'hourly' && selected.leave_hours != null
                    ? `${formatLeaveNumber(selected.leave_hours)} giờ (${formatLeaveNumber(selected.leave_days)} ngày phép)`
                    : `${formatLeaveNumber(selected.leave_days)} ngày`}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">
                  {selected.leave_unit === 'hourly' ? 'Ngày & Khoảng giờ' : 'Thời gian'}
                </dt>
                <dd className="font-semibold">
                  {selected.leave_unit === 'hourly' && selected.start_time && selected.end_time
                    ? `${selected.from_date} · ${selected.start_time} – ${selected.end_time}`
                    : `${selected.from_date} → ${selected.to_date}`}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Trạng thái</dt>
                <dd>
                  <StatusBadge
                    label={LEAVE_STATUS_VN[selected.status]?.label ?? selected.status}
                    variant={LEAVE_STATUS_VN[selected.status]?.variant ?? 'info'}
                  />
                </dd>
              </div>
              <div className="col-span-2">
                <dt className="text-slate-500">Lý do</dt>
                <dd className="mt-0.5 text-slate-800 bg-brand-bg p-2.5 rounded-lg">{selected.reason}</dd>
              </div>
              {selected.decision_note && (
                <div className="col-span-2">
                  <dt className="text-slate-500">Ghi chú phê duyệt ({selected.reviewed_by})</dt>
                  <dd className="mt-0.5 text-slate-800">{selected.decision_note}</dd>
                </div>
              )}
            </dl>

            {/* BUG-10: Approval History Timeline from leave_approval_logs */}
            <div className="pt-3 border-t border-brand-border space-y-2">
              <h4 className="text-xs font-bold text-slate-800">Lịch sử xử lý &amp; phê duyệt</h4>
              {loadingTimeline ? (
                <p className="text-[11px] text-slate-500">Đang tải lịch sử xử lý...</p>
              ) : timeline.length === 0 ? (
                <p className="text-[11px] text-slate-500">Chưa có bản ghi lịch sử phê duyệt.</p>
              ) : (
                <ol className="space-y-2 max-h-40 overflow-y-auto pr-1">
                  {timeline.map((step) => {
                    const meta = TIMELINE_ACTION_VN[step.action] ?? {
                      label: step.action,
                      variant: 'info' as BadgeVariant,
                    };
                    return (
                      <li
                        key={step.id}
                        className="rounded-lg border border-brand-border bg-brand-bg/50 px-3 py-2 text-[11px]"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <StatusBadge label={meta.label} variant={meta.variant} />
                            <span className="font-semibold text-slate-800">
                              {step.actor_name || step.actor_username || 'Hệ thống'}
                            </span>
                          </div>
                          <span className="text-[10px] font-mono text-slate-500">{step.created_at}</span>
                        </div>
                        {step.note && (
                          <p className="mt-1 text-slate-600 leading-snug">{step.note}</p>
                        )}
                      </li>
                    );
                  })}
                </ol>
              )}
            </div>

            {selected.can_review && (
              <div className="pt-3 border-t border-brand-border space-y-3">
                <label className="block text-xs font-semibold text-slate-700">
                  Ghi chú quyết định (bắt buộc nếu từ chối)
                </label>
                <textarea
                  rows={2}
                  value={decisionNote}
                  onChange={(e) => setDecisionNote(e.target.value)}
                  placeholder="Nhập ghi chú phê duyệt hoặc lý do từ chối..."
                  className="w-full px-3 py-2 text-xs rounded-lg border border-brand-border"
                />
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => handleReview('rejected')}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-brand-red text-white text-xs font-semibold hover:bg-red-800 disabled:opacity-50"
                  >
                    <Ban className="w-3.5 h-3.5" /> Từ chối
                  </button>
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => handleReview('approved')}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-brand-green text-white text-xs font-semibold hover:bg-emerald-800 disabled:opacity-50"
                  >
                    <Check className="w-3.5 h-3.5" /> Phê duyệt
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      <ConfirmModal
        isOpen={Boolean(cancelTarget)}
        title="Xác nhận hủy đơn nghỉ phép"
        description={
          cancelTarget?.leave_unit === 'hourly' && cancelTarget?.start_time && cancelTarget?.end_time
            ? `Bạn chắc chắn muốn hủy đơn #${cancelTarget.request_id} (${cancelTarget.from_date} · ${cancelTarget.start_time}–${cancelTarget.end_time}) đang chờ duyệt?`
            : `Bạn chắc chắn muốn hủy đơn #${cancelTarget?.request_id} (${cancelTarget?.from_date} → ${cancelTarget?.to_date}) đang chờ duyệt?`
        }
        confirmLabel="Xác nhận hủy"
        isDanger
        isLoading={submitting}
        onConfirm={handleCancel}
        onCancel={() => setCancelTarget(null)}
      />
    </div>
  );
};
